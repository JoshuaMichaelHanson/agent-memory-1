from __future__ import annotations

import gc
import json
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable

from .database import connect_read_only, connect_writable, has_memories_fts, initialize_database, table_exists
from .errors import DatabaseError, FileOperationError, MemoryNotFoundError, ValidationError
from .markdown import render_memory_export
from .models import Memory, MemoryInput, PutResult, content_sha256, memory_from_row, normalize_content, serialize_tags
from .relationships import MAX_DEPTH, MAX_HISTORY, Graph, Link, Ref, lookup, normalize_type, read_links, snapshot_links
from .search import search_records
from .security import validate_no_sensitive_content

MAX_LIMIT = 100
PROJECT_LOCAL_DATABASE_LABEL = ".agent-memory/memory.db"


def export_source_database_label(database_path: Path) -> str:
    if database_path.name == "memory.db" and database_path.parent.name == ".agent-memory":
        return PROJECT_LOCAL_DATABASE_LABEL
    return str(database_path)


class MemoryService:
    def __init__(self, database_path: Path):
        self.database_path = database_path

    def put(self, memory: MemoryInput, *, allow_sensitive: bool = False) -> PutResult:
        memory = validate_memory_input(memory)
        validate_no_sensitive_content(memory.content, location="memory content", allow_sensitive=allow_sensitive)

        try:
            initialize_database(self.database_path)
            with connect_writable(self.database_path) as connection:
                with connection:
                    if memory.memory_key is None:
                        memory_id = insert_memory(connection, memory)
                        return PutResult("inserted", fetch_memory_by_id(connection, memory_id))

                    existing = connection.execute(
                        """
                        SELECT * FROM memories
                        WHERE project = ? AND scope = ? AND kind = ? AND memory_key = ?
                        """,
                        (memory.project, memory.scope, memory.kind, memory.memory_key),
                    ).fetchone()

                    if existing is None:
                        memory_id = insert_memory(connection, memory)
                        return PutResult("inserted", fetch_memory_by_id(connection, memory_id))

                    if memory_matches_existing(existing, memory):
                        return PutResult("unchanged", memory_from_row(existing))

                    connection.execute(
                        """
                        UPDATE memories
                        SET content = ?,
                            tags = ?,
                            source_agent = ?,
                            source_path = ?,
                            importance = ?,
                            content_sha256 = ?,
                            updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                        WHERE id = ?
                        """,
                        (
                            memory.content,
                            serialize_tags(memory.tags),
                            memory.source_agent,
                            memory.source_path,
                            memory.importance,
                            content_sha256(memory.content),
                            int(existing["id"]),
                        ),
                    )
                    return PutResult("updated", fetch_memory_by_id(connection, int(existing["id"])))
        except ValidationError:
            raise
        except Exception as exc:
            raise DatabaseError(f"Could not write memory to database: {self.database_path}") from exc

    def get_by_id(self, memory_id: int, *, touch: bool = True, project: str | None = None) -> Memory | None:
        if memory_id < 1:
            raise ValidationError("Memory ID must be a positive integer.")
        if project is not None:
            project = validate_project(project)
        if not self.database_path.exists():
            return None

        sql = "SELECT * FROM memories WHERE id = ? AND (? IS NULL OR project = ?)"
        params = (memory_id, project, project)
        try:
            if touch:
                with connect_writable(self.database_path) as connection:
                    with connection:
                        row = connection.execute(sql, params).fetchone()
                        if row is None:
                            return None
                        touch_memory(connection, memory_id)
                        return fetch_memory_by_id(connection, memory_id)

            with connect_read_only(self.database_path) as connection:
                row = connection.execute(sql, params).fetchone()
                return memory_from_row(row) if row is not None else None
        except ValidationError:
            raise
        except Exception as exc:
            raise DatabaseError(f"Could not read memory from database: {self.database_path}") from exc

    def get_by_key(
        self,
        *,
        project: str,
        scope: str,
        kind: str,
        memory_key: str,
        touch: bool = True,
    ) -> Memory | None:
        project = project.strip()
        scope = scope.strip() or "project"
        kind = kind.strip() or "note"
        memory_key = memory_key.strip()
        if not project:
            raise ValidationError("Project is required for keyed lookup.")
        if not memory_key:
            raise ValidationError("Key is required for keyed lookup.")
        if not self.database_path.exists():
            return None

        try:
            if touch:
                with connect_writable(self.database_path) as connection:
                    with connection:
                        row = fetch_memory_key_row(connection, project, scope, kind, memory_key)
                        if row is None:
                            return None
                        memory_id = int(row["id"])
                        touch_memory(connection, memory_id)
                        return fetch_memory_by_id(connection, memory_id)

            with connect_read_only(self.database_path) as connection:
                row = fetch_memory_key_row(connection, project, scope, kind, memory_key)
                return memory_from_row(row) if row is not None else None
        except ValidationError:
            raise
        except Exception as exc:
            raise DatabaseError(f"Could not read memory from database: {self.database_path}") from exc

    def link(
        self, *, link_type: str, project: str | None = None, reason: str = "",
        from_id: int | None = None, to_id: int | None = None,
        from_key: str | None = None, to_key: str | None = None,
        from_scope: str | None = None, to_scope: str | None = None,
        from_kind: str | None = None, to_kind: str | None = None,
        allow_sensitive: bool = False,
    ) -> dict[str, Any]:
        name = normalize_type(link_type)
        if not self.database_path.exists():
            raise MemoryNotFoundError("No memories to link.")
        try:
            initialize_database(self.database_path)
            with closing(connect_writable(self.database_path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                source = lookup(db, project=project, memory_id=from_id, key=from_key, kind=from_kind, scope=from_scope)
                target = lookup(db, project=project, memory_id=to_id, key=to_key, kind=to_kind, scope=to_scope)
                if source["project"] != target["project"]:
                    raise ValidationError("Both memories must belong to the same project.")
                project = source["project"]
                link = Link.create(Ref.from_row(source), Ref.from_row(target), name, reason, allow_sensitive=allow_sensitive)
                graph = Graph(read_links(db, project, name))
                inserted = graph.add(link)
                if inserted:
                    link.insert(db, project)
                return {"project": project, "operation": "inserted" if inserted else "unchanged", "link": link.to_dict()}
        except sqlite3.Error as exc:
            raise DatabaseError("Could not store relationship.") from exc

    def related(
        self, *, memory_id: int | None = None, project: str | None = None, memory_key: str | None = None,
        scope: str | None = None, kind: str | None = None, depth: int = 1, limit: int = 20,
        link_type: str | None = None, direction: str = "both",
    ) -> dict[str, Any]:
        if not 1 <= depth <= MAX_DEPTH:
            raise ValidationError(f"Depth must be between 1 and {MAX_DEPTH}.")
        if direction not in ("in", "out", "both"):
            raise ValidationError("Direction must be in, out or both.")
        return self._traverse(memory_id, project, memory_key, scope, kind, depth, limit, direction,
                              normalize_type(link_type) if link_type is not None else None, history=False)

    def history(
        self, *, memory_id: int | None = None, project: str | None = None, memory_key: str | None = None,
        scope: str | None = None, kind: str | None = None, limit: int = MAX_HISTORY,
    ) -> dict[str, Any]:
        return self._traverse(memory_id, project, memory_key, scope, kind, MAX_HISTORY, limit, "out",
                              "SUPERSEDES", history=True)

    def _traverse(
        self, memory_id: int | None, project: str | None, memory_key: str | None, scope: str | None,
        kind: str | None, depth: int, limit: int, direction: str, link_type: str | None, *, history: bool,
    ) -> dict[str, Any]:
        validate_limit(limit)
        if not self.database_path.exists():
            raise MemoryNotFoundError("No memories to traverse.")
        try:
            with closing(connect_read_only(self.database_path)) as db, db:
                db.execute("BEGIN")
                root = lookup(db, project=project, memory_id=memory_id, key=memory_key, scope=scope, kind=kind)
                graph = Graph(read_links(db, root["project"], link_type))
                return graph.traverse(db, root, history=history, depth=depth, limit=limit, direction=direction)
        except sqlite3.Error as exc:
            raise DatabaseError("Could not read relationships.") from exc

    def search(
        self,
        *,
        project: str,
        query: str,
        include_mirrors: bool = False,
        current_only: bool = False,
        limit: int = 10,
        scope: str | None = None,
        kind: str | None = None,
        tag: str | None = None,
        min_importance: int | None = None,
        touch: bool = True,
    ) -> list[dict[str, Any]]:
        project = validate_project(project)
        query = query.strip()
        if not query:
            raise ValidationError("Search query is required.")
        validate_limit(limit)
        validate_min_importance(min_importance)
        if not self.database_path.exists():
            return []

        try:
            connection_factory = connect_writable if touch else connect_read_only
            with connection_factory(self.database_path) as connection:
                with connection:
                    if current_only:
                        connection.execute("BEGIN IMMEDIATE" if touch else "BEGIN")
                    results = search_records(
                        connection, project=project, query=query, limit=limit,
                        scope=scope, kind=kind, tag=tag, min_importance=min_importance,
                        use_fts=has_memories_fts(connection), include_mirrors=include_mirrors, current_only=current_only,
                    )
                    if touch:
                        touch_search_results(connection, [hit for hit in results if "memory" in hit])
                    return results
        except ValidationError:
            raise
        except Exception as exc:
            raise DatabaseError(f"Could not search memories in database: {self.database_path}") from exc

    def recent(
        self,
        *,
        project: str,
        limit: int = 10,
        kind: str | None = None,
        min_importance: int | None = None,
    ) -> list[Memory]:
        project = validate_project(project)
        validate_limit(limit)
        validate_min_importance(min_importance)
        if not self.database_path.exists():
            return []

        clauses = ["project = ?"]
        parameters: list[object] = [project]
        if kind:
            clauses.append("kind = ?")
            parameters.append(kind.strip())
        if min_importance is not None:
            clauses.append("importance >= ?")
            parameters.append(min_importance)
        parameters.append(limit)

        try:
            with connect_read_only(self.database_path) as connection:
                rows = connection.execute(
                    f"""
                    SELECT * FROM memories
                    WHERE {' AND '.join(clauses)}
                    ORDER BY updated_at DESC, id DESC
                    LIMIT ?
                    """,
                    tuple(parameters),
                ).fetchall()
                return [memory_from_row(row) for row in rows]
        except Exception as exc:
            raise DatabaseError(f"Could not list recent memories from database: {self.database_path}") from exc

    def copy_memory(
        self,
        *,
        target_project: str,
        source_id: int | None = None,
        source_project: str | None = None,
        source_scope: str = "project",
        source_kind: str = "note",
        source_key: str | None = None,
        target_scope: str | None = None,
        target_kind: str | None = None,
        target_key: str | None = None,
        source_agent: str = "unknown",
        allow_sensitive: bool = False,
    ) -> dict[str, Any]:
        if source_id is not None and (source_project or source_key):
            raise ValidationError("Use either --id or keyed source lookup options, not both.")
        if source_id is None and (not source_project or not source_key):
            raise ValidationError("Copy requires --id or --from-project and --from-key.")

        if source_id is not None:
            source = self.get_by_id(source_id, touch=False)
        else:
            assert source_project is not None
            assert source_key is not None
            source = self.get_by_key(
                project=source_project,
                scope=source_scope,
                kind=source_kind,
                memory_key=source_key,
                touch=False,
            )
        if source is None:
            raise MemoryNotFoundError("No memory matched the supplied copy source.")

        target_project = validate_project(target_project)
        target_scope = (target_scope if target_scope is not None else source.scope).strip() or source.scope
        target_kind = (target_kind if target_kind is not None else source.kind).strip() or source.kind
        copied_key = target_key.strip() if target_key is not None else source.memory_key
        if copied_key is not None and not copied_key:
            copied_key = None
        if copied_key is None:
            raise ValidationError("Copying an unkeyed memory requires --to-key.")

        result = self.put(
            MemoryInput(
                project=target_project,
                scope=target_scope,
                kind=target_kind,
                memory_key=copied_key,
                content=source.content,
                tags=source.tags,
                source_agent=source_agent,
                source_path=source.source_path,
                importance=source.importance,
            ),
            allow_sensitive=allow_sensitive,
        )
        return {
            "operation": result.operation,
            "source_memory": source.to_dict(),
            "memory": result.memory.to_dict(),
        }

    def delete_by_id(self, memory_id: int) -> bool:
        if memory_id < 1:
            raise ValidationError("Memory ID must be a positive integer.")
        if not self.database_path.exists():
            return False

        try:
            with connect_writable(self.database_path) as connection:
                with connection:
                    cursor = connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
                    return cursor.rowcount > 0
        except Exception as exc:
            raise DatabaseError(f"Could not delete memory from database: {self.database_path}") from exc

    def delete_by_key(self, *, project: str, scope: str, kind: str, memory_key: str) -> bool:
        project = validate_project(project)
        scope = scope.strip() or "project"
        kind = kind.strip() or "note"
        memory_key = memory_key.strip()
        if not memory_key:
            raise ValidationError("Key is required for keyed deletion.")
        if not self.database_path.exists():
            return False

        try:
            with connect_writable(self.database_path) as connection:
                with connection:
                    cursor = connection.execute(
                        """
                        DELETE FROM memories
                        WHERE project = ? AND scope = ? AND kind = ? AND memory_key = ?
                        """,
                        (project, scope, kind, memory_key),
                    )
                    return cursor.rowcount > 0
        except Exception as exc:
            raise DatabaseError(f"Could not delete memory from database: {self.database_path}") from exc

    def mirror_file(
        self,
        *,
        project: str,
        path: Path,
        source_agent: str = "unknown",
        project_root: Path | None = None,
        allow_sensitive: bool = False,
    ) -> dict[str, Any]:
        project = validate_project(project)
        source_agent = source_agent.strip() or "unknown"
        try:
            content = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise FileOperationError(f"Could not read file to mirror: {path}") from exc
        except UnicodeError as exc:
            raise FileOperationError(f"File is not valid UTF-8: {path}") from exc

        normalized_content = normalize_content(content)
        validate_no_sensitive_content(normalized_content, location=f"mirrored file {path}", allow_sensitive=allow_sensitive)
        digest = content_sha256(normalized_content)
        stored_path = display_path(path, project_root)

        try:
            initialize_database(self.database_path)
            with connect_writable(self.database_path) as connection:
                with connection:
                    existing = connection.execute(
                        """
                        SELECT id, content_sha256 FROM mirrored_files
                        WHERE project = ? AND path = ?
                        """,
                        (project, stored_path),
                    ).fetchone()
                    if existing is not None and existing["content_sha256"] == digest:
                        return {
                            "operation": "unchanged",
                            "project": project,
                            "path": stored_path,
                            "content_sha256": digest,
                            "revision_id": int(existing["id"]),
                        }
                    if existing is not None:
                        connection.execute(
                            """UPDATE mirrored_files
                               SET content = ?, content_sha256 = ?, source_agent = ?,
                                   updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                               WHERE id = ?""",
                            (normalized_content, digest, source_agent, existing["id"]),
                        )
                        return {
                            "operation": "updated",
                            "project": project,
                            "path": stored_path,
                            "content_sha256": digest,
                            "revision_id": int(existing["id"]),
                        }
                    cursor = connection.execute(
                        """
                        INSERT INTO mirrored_files(project, path, content, content_sha256, source_agent, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                        """,
                        (project, stored_path, normalized_content, digest, source_agent),
                    )
                    return {
                        "operation": "inserted",
                        "project": project,
                        "path": stored_path,
                        "content_sha256": digest,
                        "revision_id": int(cursor.lastrowid),
                    }
        except FileOperationError:
            raise
        except Exception as exc:
            raise DatabaseError(f"Could not mirror file into database: {self.database_path}") from exc

    def export_markdown(
        self,
        *,
        project: str,
        output_path: Path,
        limit: int | None = None,
        min_importance: int | None = None,
    ) -> dict[str, Any]:
        project = validate_project(project)
        if limit is not None:
            validate_limit(limit)
        validate_min_importance(min_importance)
        memories, links, _ = select_export(
            self.database_path, project=project, limit=limit, min_importance=min_importance, mirrors=False,
        )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        markdown = render_memory_export(project=project, source_database=export_source_database_label(self.database_path),
                                        memories=memories, links=links)
        tmp_path = output_path.with_name(f"{output_path.name}.{os.getpid()}.tmp")
        try:
            tmp_path.write_text(markdown, encoding="utf-8")
            os.replace(tmp_path, output_path)
        except OSError as exc:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise FileOperationError(f"Could not write Markdown export: {output_path}") from exc
        return {
            "project": project,
            "output": str(output_path),
            "count": len(memories),
            "link_count": len(links),
        }

    def export_json_snapshot(
        self,
        *,
        project: str,
        output_path: Path,
        limit: int | None = None,
        min_importance: int | None = None,
        verify: bool = False,
    ) -> dict[str, Any]:
        project = validate_project(project)
        if limit is not None:
            validate_limit(limit)
        validate_min_importance(min_importance)
        memories, links, mirrored_files = select_export(
            self.database_path,
            project=project,
            limit=limit,
            min_importance=min_importance,
        )
        snapshot = {
            "format": "agent-memory.snapshot.v2" if links else "agent-memory.snapshot.v1",
            "project": project,
            "source_database": export_source_database_label(self.database_path),
            "exported_at": current_utc_timestamp(),
            "memories": [memory.to_dict() for memory in memories],
            "mirrored_files": mirrored_files,
        }
        if links:
            snapshot["links"] = [link.to_dict() for link in links]

        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = output_path.with_name(f"{output_path.name}.{os.getpid()}.tmp")
        try:
            tmp_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp_path, output_path)
        except OSError as exc:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise FileOperationError(f"Could not write JSON snapshot: {output_path}") from exc

        result = {
            "project": project,
            "output": str(output_path),
            "format": snapshot["format"],
            "count": len(memories),
            "memory_count": len(memories),
            "mirrored_file_count": len(mirrored_files),
            "link_count": len(links),
        }
        if verify:
            result["verification"] = verify_json_snapshot_restore(output_path)
        return result

    def import_json_snapshot(
        self,
        *,
        input_path: Path,
        allow_sensitive: bool = False,
        dry_run: bool = False,
        restore_files_root: Path | None = None,
        confirm_file_overwrite: Callable[[Path], bool] | None = None,
        overwrite_files: bool = False,
        overwrite_newer: bool = False,
    ) -> dict[str, Any]:
        validation = validate_json_snapshot(input_path=input_path, allow_sensitive=allow_sensitive)
        if validation["error_count"]:
            raise ValidationError(format_snapshot_validation_errors(validation["errors"]))

        snapshot = validation["snapshot"]
        memories_payload = snapshot["memories"]
        mirrored_files_payload = latest_mirrored_files_from_snapshot(snapshot["mirrored_files"])
        try:
            if dry_run:
                db = connect_read_only(self.database_path) if self.database_path.exists() else sqlite3.connect(":memory:")
            else:
                initialize_database(self.database_path)
                db = connect_writable(self.database_path)
            with closing(db), db:
                # Hold the write reservation from conflict detection through commit.
                db.execute("BEGIN" if dry_run else "BEGIN IMMEDIATE")
                counts, conflicts, accepted_mirrors = import_snapshot_rows(
                    db, memories_payload, mirrored_files_payload, dry_run=dry_run, overwrite_newer=overwrite_newer,
                )
                counts.update(import_links(db, snapshot.get("project"), validation["links"], conflicts,
                                           dry_run=dry_run, overwrite_newer=overwrite_newer))
        except ValidationError:
            raise
        except sqlite3.Error as exc:
            raise DatabaseError(f"Could not import JSON snapshot into database: {self.database_path}") from exc

        # Never restore files from skipped database rows or prompt under a write lock.
        file_actions, file_restore = plan_mirrored_file_restore(
            accepted_mirrors,
            root=restore_files_root,
            dry_run=dry_run,
            confirm_overwrite=confirm_file_overwrite,
            overwrite_files=overwrite_files,
        )
        if not dry_run:
            apply_mirrored_file_restore(file_actions, file_restore)

        return {
            "format": snapshot["format"],
            "project": snapshot.get("project"),
            "input": str(input_path),
            "dry_run": dry_run,
            "count": len(memories_payload),
            "memory_count": len(memories_payload),
            "mirrored_file_count": len(mirrored_files_payload),
            "validation": snapshot_validation_public_payload(validation),
            "file_restore": file_restore,
            **counts,
            "conflicts": conflicts,
            "conflict_count": len(conflicts),
        }

def validate_json_snapshot(*, input_path: Path, allow_sensitive: bool = False) -> dict[str, Any]:
    try:
        raw_snapshot = json.loads(input_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise FileOperationError(f"Could not read JSON snapshot: {input_path}") from exc
    except UnicodeError as exc:
        raise FileOperationError(f"Snapshot is not valid UTF-8: {input_path}") from exc
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Snapshot is not valid JSON: {input_path}") from exc

    errors: list[str] = []
    warnings: list[str] = []
    memories_payload: list[Any] = []
    mirrored_files_payload: list[Any] = []
    unkeyed_memory_count = 0

    if not isinstance(raw_snapshot, dict):
        errors.append("Snapshot root must be an object.")
        snapshot: dict[str, Any] = {"format": None, "project": None, "memories": [], "mirrored_files": []}
    else:
        snapshot = dict(raw_snapshot)
        if snapshot.get("format") not in ("agent-memory.snapshot.v1", "agent-memory.snapshot.v2"):
            errors.append("Unsupported snapshot format. Expected agent-memory.snapshot.v1 or agent-memory.snapshot.v2.")
        if snapshot.get("format") == "agent-memory.snapshot.v2" and "links" not in snapshot:
            errors.append("Version 2 snapshots require a links array.")

        raw_memories = snapshot.get("memories")
        if isinstance(raw_memories, list):
            memories_payload = raw_memories
        else:
            errors.append("Snapshot must contain a memories array.")

        raw_mirrored_files = snapshot.get("mirrored_files", [])
        if isinstance(raw_mirrored_files, list):
            mirrored_files_payload = raw_mirrored_files
        else:
            errors.append("Snapshot mirrored_files must be an array when supplied.")

    keys: set[Ref] = set()
    for index, item in enumerate(memories_payload):
        try:
            memory, _, _, _, _ = memory_input_from_snapshot(item)
        except ValidationError as exc:
            errors.append(f"memories[{index}]: {exc}")
            continue
        try:
            validate_no_sensitive_content(memory.content, location=f"JSON snapshot memories[{index}] content", allow_sensitive=allow_sensitive)
        except ValidationError as exc:
            errors.append(f"memories[{index}]: {exc}")
        if snapshot.get("links") and memory.project != snapshot.get("project"):
            errors.append(f"memories[{index}]: Linked snapshots must contain only the declared project.")
        if memory.memory_key is None:
            unkeyed_memory_count += 1
        elif memory.project == snapshot.get("project"):
            ref = Ref(memory.scope, memory.kind, memory.memory_key)
            if snapshot.get("links") and ref in keys:
                errors.append(f"memories[{index}]: Duplicate key in linked snapshot.")
            keys.add(ref)

    links = []
    try:
        links = snapshot_links(snapshot.get("links", []), snapshot.get("project"), keys, allow_sensitive=allow_sensitive)
    except ValidationError as exc:
        errors.append(str(exc))

    for index, item in enumerate(mirrored_files_payload):
        try:
            mirrored_file = mirrored_file_from_snapshot(item)
        except ValidationError as exc:
            errors.append(f"mirrored_files[{index}]: {exc}")
            continue
        if snapshot.get("links") and mirrored_file["project"] != snapshot.get("project"):
            errors.append(f"mirrored_files[{index}]: Linked snapshots must contain only the declared project.")
        try:
            validate_no_sensitive_content(
                mirrored_file["content"],
                location=f"JSON snapshot mirrored_files[{index}] content",
                allow_sensitive=allow_sensitive,
            )
        except ValidationError as exc:
            errors.append(f"mirrored_files[{index}]: {exc}")

    if unkeyed_memory_count:
        noun = "memory" if unkeyed_memory_count == 1 else "memories"
        warnings.append(
            f"Snapshot contains {unkeyed_memory_count} unkeyed {noun}; repeated real imports create new rows. Use stable keys for shared durable memory."
        )

    snapshot["memories"] = memories_payload
    snapshot["mirrored_files"] = mirrored_files_payload
    return {
        "snapshot": snapshot,
        "links": links,
        "errors": errors,
        "warnings": warnings,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "memory_count": len(memories_payload),
        "mirrored_file_count": len(mirrored_files_payload),
        "unkeyed_memory_count": unkeyed_memory_count,
    }


def snapshot_validation_public_payload(validation: dict[str, Any]) -> dict[str, Any]:
    return {
        "ok": validation["error_count"] == 0,
        "link_count": len(validation["links"]),
        "error_count": validation["error_count"],
        "warning_count": validation["warning_count"],
        "errors": validation["errors"],
        "warnings": validation["warnings"],
        "memory_count": validation["memory_count"],
        "mirrored_file_count": validation["mirrored_file_count"],
        "unkeyed_memory_count": validation["unkeyed_memory_count"],
    }


def format_snapshot_validation_errors(errors: list[str]) -> str:
    return f"Snapshot validation failed with {len(errors)} error(s): " + " | ".join(errors)


def parse_snapshot_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def import_snapshot_rows(
    db: sqlite3.Connection, memories: list[Any], mirrors: list[Any], *, dry_run: bool, overwrite_newer: bool,
) -> tuple[dict[str, int], list[dict[str, Any]], list[Any]]:
    counts = {
        "inserted": 0, "updated": 0, "unchanged": 0, "unkeyed_inserted": 0, "skipped_conflict": 0,
        "mirrored_files_inserted": 0, "mirrored_files_updated": 0, "mirrored_files_unchanged": 0,
        "mirrored_files_skipped_conflict": 0,
    }
    conflicts = []
    accepted_mirrors = []

    def skip_conflict(existing: sqlite3.Row, item: dict[str, Any], **identity: str) -> bool:
        # Legacy mirrors have only created_at. Never infer freshness from import time.
        local = existing["updated_at"] if "updated_at" in existing.keys() else existing["created_at"]
        incoming = item.get("updated_at") or item.get("created_at")
        before, after = parse_snapshot_time(local), parse_snapshot_time(incoming)
        if before is not None and after is not None and after > before:
            return False
        conflicts.append({
            **identity, "local_updated_at": local, "incoming_updated_at": incoming,
            "action": "overwrite" if overwrite_newer else "skip",
        })
        return not overwrite_newer

    has_memories = table_exists(db, "memories")
    for item in memories:
        memory, created, updated, accessed, visits = memory_input_from_snapshot(item)
        existing = None
        if memory.memory_key and has_memories:
            existing = fetch_memory_key_row(db, memory.project, memory.scope, memory.kind, memory.memory_key)
        if existing is None:
            counts["inserted" if memory.memory_key else "unkeyed_inserted"] += 1
            if not dry_run:
                insert_memory_snapshot(db, memory, created, updated, accessed, visits)
        elif memory_matches_existing(existing, memory):
            counts["unchanged"] += 1
        elif skip_conflict(existing, item, project=memory.project, scope=memory.scope, kind=memory.kind, memory_key=memory.memory_key):
            counts["skipped_conflict"] += 1
        else:
            counts["updated"] += 1
            if not dry_run:
                update_memory_snapshot(db, existing["id"], memory, updated, accessed, visits)

    has_mirrors = table_exists(db, "mirrored_files")
    for item in mirrors:
        mirror = mirrored_file_from_snapshot(item)
        existing = None
        if has_mirrors:
            existing = db.execute(
                "SELECT * FROM mirrored_files WHERE project = ? AND path = ? ORDER BY id DESC LIMIT 1",
                (mirror["project"], mirror["path"]),
            ).fetchone()
        if existing is not None and existing["content_sha256"] == mirror["content_sha256"]:
            counts["mirrored_files_unchanged"] += 1
        elif existing is not None and skip_conflict(existing, item, project=mirror["project"], path=mirror["path"]):
            counts["mirrored_files_skipped_conflict"] += 1
            continue
        else:
            counts["mirrored_files_inserted" if existing is None else "mirrored_files_updated"] += 1
            if not dry_run:
                db.execute(
                    """INSERT INTO mirrored_files(project, path, content, content_sha256, source_agent, created_at, updated_at)
                       VALUES (:project, :path, :content, :content_sha256, :source_agent, :created_at, :updated_at)
                       ON CONFLICT(project, path) DO UPDATE SET
                       content = excluded.content, content_sha256 = excluded.content_sha256,
                       source_agent = excluded.source_agent, updated_at = excluded.updated_at""",
                    mirror,
                )
        accepted_mirrors.append(item)
    return counts, conflicts, accepted_mirrors


def import_links(
    db: sqlite3.Connection, project: str, links: list[Link], conflicts: list[dict[str, Any]],
    *, dry_run: bool, overwrite_newer: bool,
) -> dict[str, int]:
    counts = {"link_count": len(links), "links_inserted": 0, "links_unchanged": 0, "links_skipped_conflict": 0}
    if not links:
        return counts
    skipped = {
        Ref(c["scope"], c["kind"], c["memory_key"]) for c in conflicts
        if not overwrite_newer and "memory_key" in c and c["project"] == project
    }
    graph = Graph(read_links(db, project))
    for link in links:
        if link.source in skipped or link.target in skipped:
            counts["links_skipped_conflict"] += 1
        elif graph.add(link):
            counts["links_inserted"] += 1
            if not dry_run:
                link.insert(db, project)
        else:
            counts["links_unchanged"] += 1
    return counts


def verify_json_snapshot_restore(snapshot_path: Path) -> dict[str, Any]:
    temp_db = snapshot_path.with_name(f"{snapshot_path.name}.{os.getpid()}.verify.db")
    cleanup_sqlite_database(temp_db)
    try:
        result = MemoryService(temp_db).import_json_snapshot(input_path=snapshot_path)
    finally:
        cleanup_sqlite_database(temp_db)
    return {
        "ok": True,
        "memory_count": result["memory_count"],
        "link_count": result["link_count"],
        "links_inserted": result["links_inserted"],
        "mirrored_file_count": result["mirrored_file_count"],
        "inserted": result["inserted"],
        "updated": result["updated"],
        "unchanged": result["unchanged"],
        "unkeyed_inserted": result["unkeyed_inserted"],
        "mirrored_files_inserted": result["mirrored_files_inserted"],
        "mirrored_files_updated": result["mirrored_files_updated"],
        "mirrored_files_unchanged": result["mirrored_files_unchanged"],
    }


def cleanup_sqlite_database(database_path: Path) -> None:
    gc.collect()
    for suffix in ("", "-shm", "-wal"):
        try:
            database_path.with_name(database_path.name + suffix).unlink(missing_ok=True)
        except OSError:
            pass

def validate_memory_input(memory: MemoryInput) -> MemoryInput:
    normalized = memory.normalized()
    if not normalized.project:
        raise ValidationError("Project is required.")
    if not normalized.scope:
        raise ValidationError("Scope is required.")
    if not normalized.kind:
        raise ValidationError("Kind is required.")
    if not normalized.content.strip():
        raise ValidationError("Content is required.")
    if normalized.importance < 1 or normalized.importance > 5:
        raise ValidationError("Importance must be between 1 and 5.")
    return normalized


def validate_project(project: str) -> str:
    project = project.strip()
    if not project:
        raise ValidationError("Project is required.")
    return project


def validate_limit(limit: int) -> None:
    if limit < 1 or limit > MAX_LIMIT:
        raise ValidationError(f"Limit must be between 1 and {MAX_LIMIT}.")


def validate_min_importance(min_importance: int | None) -> None:
    if min_importance is not None and (min_importance < 1 or min_importance > 5):
        raise ValidationError("Minimum importance must be between 1 and 5.")


def insert_memory(connection, memory: MemoryInput) -> int:
    cursor = connection.execute(
        """
        INSERT INTO memories(
            project,
            scope,
            kind,
            memory_key,
            content,
            tags,
            source_agent,
            source_path,
            importance,
            content_sha256
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            memory.project,
            memory.scope,
            memory.kind,
            memory.memory_key,
            memory.content,
            serialize_tags(memory.tags),
            memory.source_agent,
            memory.source_path,
            memory.importance,
            content_sha256(memory.content),
        ),
    )
    return int(cursor.lastrowid)


def fetch_memory_by_id(connection, memory_id: int) -> Memory:
    row = connection.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
    if row is None:
        raise MemoryNotFoundError(f"Memory not found: {memory_id}")
    return memory_from_row(row)


def fetch_memory_key_row(connection, project: str, scope: str, kind: str, memory_key: str):
    return connection.execute(
        """
        SELECT * FROM memories
        WHERE project = ? AND scope = ? AND kind = ? AND memory_key = ?
        """,
        (project, scope, kind, memory_key),
    ).fetchone()


def touch_search_results(connection, results: list[dict[str, Any]]) -> None:
    ids = [int(result["memory"]["id"]) for result in results]
    for memory_id in ids:
        touch_memory(connection, memory_id)
    for result in results:
        memory = fetch_memory_by_id(connection, int(result["memory"]["id"]))
        result["memory"] = memory.to_dict()


def touch_memory(connection, memory_id: int) -> None:
    connection.execute(
        """
        UPDATE memories
        SET last_accessed_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
            access_count = access_count + 1
        WHERE id = ?
        """,
        (memory_id,),
    )


def display_path(path: Path, project_root: Path | None) -> str:
    resolved = path.resolve()
    if project_root is not None:
        try:
            return str(resolved.relative_to(project_root.resolve()))
        except ValueError:
            pass
    return str(path)


def select_export(
    database_path: Path, *, project: str, limit: int | None, min_importance: int | None, mirrors: bool = True,
) -> tuple[list[Memory], list[Link], list[dict[str, Any]]]:
    if not database_path.exists():
        return [], [], []
    # Read the selected records and their links from the same SQLite snapshot.
    try:
        with closing(connect_read_only(database_path)) as db, db:
            db.execute("BEGIN")
            rows = db.execute(
                """SELECT * FROM memories WHERE project = ? AND importance >= ?
                   ORDER BY kind ASC, importance DESC, updated_at DESC, COALESCE(memory_key, printf('%012d', id)) ASC
                   LIMIT ?""",
                (project, min_importance or 1, limit or -1),
            ).fetchall()
            keys = {Ref.from_row(row) for row in rows if row["memory_key"]}
            links = [link for link in read_links(db, project) if link.source in keys and link.target in keys]
            files = select_mirrored_files_for_export(db, project=project) if mirrors else []
            return [memory_from_row(row) for row in rows], links, files
    except sqlite3.Error as exc:
        raise DatabaseError(f"Could not export memories from database: {database_path}") from exc


def select_mirrored_files_for_export(connection: sqlite3.Connection, *, project: str) -> list[dict[str, Any]]:
    has_updated_at = any(row["name"] == "updated_at" for row in connection.execute("PRAGMA table_info(mirrored_files)"))
    updated_at_expression = "updated_at" if has_updated_at else "created_at AS updated_at"
    latest_only = "" if has_updated_at else "AND id IN (SELECT MAX(id) FROM mirrored_files GROUP BY project, path)"
    rows = connection.execute(
        f"""
        SELECT id, project, path, content, content_sha256, source_agent, created_at, {updated_at_expression}
        FROM mirrored_files
        WHERE project = ? {latest_only}
        ORDER BY path ASC, created_at ASC, id ASC
        """,
        (project,),
    ).fetchall()
    return [mirrored_file_row_to_dict(row) for row in rows]


def mirrored_file_row_to_dict(row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "project": str(row["project"]),
        "path": str(row["path"]),
        "content": str(row["content"]),
        "content_sha256": str(row["content_sha256"]),
        "source_agent": str(row["source_agent"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def mirrored_file_from_snapshot(item: Any) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValidationError("Each snapshot mirrored file must be an object.")
    project = str(item.get("project", "")).strip()
    path = str(item.get("path", "")).strip()
    content = normalize_content(str(item.get("content", "")))
    source_agent = str(item.get("source_agent", "unknown")).strip() or "unknown"
    created_at = str(item.get("created_at") or current_utc_timestamp())
    updated_at = str(item.get("updated_at") or created_at)
    if not project:
        raise ValidationError("Snapshot mirrored file project is required.")
    if not path:
        raise ValidationError("Snapshot mirrored file path is required.")
    expected_hash = item.get("content_sha256")
    digest = content_sha256(content)
    if expected_hash is not None and str(expected_hash) != digest:
        raise ValidationError(f"Snapshot mirrored file hash mismatch for {path}.")
    return {
        "project": project,
        "path": path,
        "content": content,
        "content_sha256": digest,
        "source_agent": source_agent,
        "created_at": created_at,
        "updated_at": updated_at,
    }


def latest_mirrored_files_from_snapshot(items: list[Any]) -> list[Any]:
    """Collapse legacy revision-filled snapshots to one mirror per project and path."""
    latest: dict[tuple[str, str], tuple[tuple[int, str, int], Any]] = {}
    for position, item in enumerate(items):
        key = (str(item["project"]).strip(), str(item["path"]).strip())
        timestamp = str(item.get("updated_at") or item.get("created_at") or "")
        try:
            old_id = int(item.get("id") or 0)
        except (TypeError, ValueError):
            old_id = 0
        order = (old_id, timestamp, position)
        if key not in latest or order > latest[key][0]:
            latest[key] = (order, item)
    return [entry[1] for _, entry in sorted(latest.items())]


def safe_mirrored_markdown_target(root: Path, stored_path: str) -> Path | None:
    portable_path = stored_path.replace("\\", "/")
    relative = PurePosixPath(portable_path)
    if (
        not portable_path
        or "\x00" in portable_path
        or relative.is_absolute()
        or PureWindowsPath(stored_path).drive
        or any(part.casefold() in {"..", ".git", ".agent-memory"} or ":" in part for part in relative.parts)
        or relative.suffix.lower() != ".md"
    ):
        return None
    try:
        resolved_root = root.resolve()
        target = resolved_root.joinpath(*relative.parts)
        resolved_target = target.resolve()
        if target.is_symlink() or not resolved_target.is_relative_to(resolved_root):
            return None
        if any(part.casefold() in {".git", ".agent-memory"} for part in resolved_target.relative_to(resolved_root).parts):
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    return target


def read_mirrored_file_content(path: Path) -> str | None:
    try:
        return normalize_content(path.read_text(encoding="utf-8"))
    except UnicodeError:
        return None


def plan_mirrored_file_restore(
    items: list[Any],
    *,
    root: Path | None,
    dry_run: bool,
    confirm_overwrite: Callable[[Path], bool] | None,
    overwrite_files: bool,
) -> tuple[list[tuple[Path, str, bool, str | None]], dict[str, Any]]:
    result: dict[str, Any] = {
        "enabled": root is not None,
        "created": 0,
        "overwritten": 0,
        "unchanged": 0,
        "skipped_conflict": 0,
        "skipped_unsafe": 0,
        "failed": 0,
        "would_create": 0,
        "would_prompt": 0,
        "conflicts": [],
        "unsafe_paths": [],
        "errors": [],
    }
    actions: list[tuple[Path, str, bool, str | None]] = []
    if root is None:
        return actions, result
    for item in items:
        stored_path = str(item["path"])
        target = safe_mirrored_markdown_target(root, stored_path)
        if target is None:
            result["skipped_unsafe"] += 1
            result["unsafe_paths"].append(stored_path)
            continue
        content = mirrored_file_from_snapshot(item)["content"]
        try:
            exists = target.exists()
            if exists and not target.is_file():
                raise IsADirectoryError(f"Not a regular file: {target}")
            existing_content = read_mirrored_file_content(target) if exists else None
        except OSError as exc:
            result["failed"] += 1
            result["errors"].append(f"{stored_path}: {exc}")
            continue
        if not exists:
            if dry_run:
                result["would_create"] += 1
            else:
                actions.append((target, content, False, None))
        elif existing_content == content:
            result["unchanged"] += 1
        elif dry_run:
            result["would_prompt"] += 1
        elif overwrite_files or (confirm_overwrite is not None and confirm_overwrite(target)):
            actions.append((target, content, True, existing_content))
        else:
            result["skipped_conflict"] += 1
            result["conflicts"].append(stored_path)
    return actions, result


def apply_mirrored_file_restore(actions: list[tuple[Path, str, bool, str | None]], result: dict[str, Any]) -> None:
    for target, content, overwrite, previous_content in actions:
        temporary: Path | None = None
        created_new = False
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if overwrite:
                if target.is_symlink() or not target.is_file() or read_mirrored_file_content(target) != previous_content:
                    result["skipped_conflict"] += 1
                    result["conflicts"].append(str(target))
                    continue
                temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
                with temporary.open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(content)
                os.replace(temporary, target)
                result["overwritten"] += 1
            else:
                with target.open("x", encoding="utf-8", newline="\n") as stream:
                    created_new = True
                    stream.write(content)
                result["created"] += 1
        except FileExistsError:
            result["skipped_conflict"] += 1
            result["conflicts"].append(str(target))
        except OSError as exc:
            if created_new:
                target.unlink(missing_ok=True)
            result["failed"] += 1
            result["errors"].append(f"{target}: {exc}")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def update_memory_snapshot(
    connection: sqlite3.Connection, memory_id: int, memory: MemoryInput,
    updated_at: str, last_accessed_at: str | None, access_count: int,
) -> None:
    connection.execute(
        """
        UPDATE memories
        SET content = ?,
            tags = ?,
            source_agent = ?,
            source_path = ?,
            importance = ?,
            content_sha256 = ?,
            updated_at = ?,
            last_accessed_at = ?,
            access_count = ?
        WHERE id = ?
        """,
        (
            memory.content,
            serialize_tags(memory.tags),
            memory.source_agent,
            memory.source_path,
            memory.importance,
            content_sha256(memory.content),
            updated_at,
            last_accessed_at,
            access_count,
            memory_id,
        ),
    )


def memory_input_from_snapshot(item: Any) -> tuple[MemoryInput, str, str, str | None, int]:
    if not isinstance(item, dict):
        raise ValidationError("Each snapshot memory must be an object.")
    tags = item.get("tags", [])
    if not isinstance(tags, list):
        raise ValidationError("Snapshot memory tags must be an array.")
    try:
        importance = int(item.get("importance", 3))
        access_count = int(item.get("access_count", 0) or 0)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Snapshot memory importance and access_count must be integers.") from exc

    memory = validate_memory_input(
        MemoryInput(
            project=str(item.get("project", "")),
            scope=str(item.get("scope", "project")),
            kind=str(item.get("kind", "note")),
            memory_key=item.get("memory_key"),
            content=str(item.get("content", "")),
            tags=tuple(str(tag) for tag in tags),
            source_agent=str(item.get("source_agent", "unknown")),
            source_path=item.get("source_path"),
            importance=importance,
        )
    )
    expected_hash = item.get("content_sha256")
    if expected_hash is not None and str(expected_hash) != content_sha256(memory.content):
        raise ValidationError(f"Snapshot memory hash mismatch for {memory.kind}/{memory.memory_key or 'unkeyed'}.")

    now = current_utc_timestamp()
    created_at = str(item.get("created_at") or now)
    updated_at = str(item.get("updated_at") or created_at)
    last_accessed_raw = item.get("last_accessed_at")
    last_accessed_at = str(last_accessed_raw) if last_accessed_raw else None
    return memory, created_at, updated_at, last_accessed_at, max(access_count, 0)


def insert_memory_snapshot(
    connection,
    memory: MemoryInput,
    created_at: str,
    updated_at: str,
    last_accessed_at: str | None,
    access_count: int,
) -> int:
    cursor = connection.execute(
        """
        INSERT INTO memories(
            project,
            scope,
            kind,
            memory_key,
            content,
            tags,
            source_agent,
            source_path,
            importance,
            content_sha256,
            created_at,
            updated_at,
            last_accessed_at,
            access_count
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            memory.project,
            memory.scope,
            memory.kind,
            memory.memory_key,
            memory.content,
            serialize_tags(memory.tags),
            memory.source_agent,
            memory.source_path,
            memory.importance,
            content_sha256(memory.content),
            created_at,
            updated_at,
            last_accessed_at,
            access_count,
        ),
    )
    return int(cursor.lastrowid)


def current_utc_timestamp() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")

def memory_matches_existing(row, memory: MemoryInput) -> bool:
    return (
        str(row["content"]) == memory.content
        and str(row["tags"]) == serialize_tags(memory.tags)
        and str(row["source_agent"]) == memory.source_agent
        and row["source_path"] == memory.source_path
        and int(row["importance"]) == memory.importance
        and str(row["content_sha256"]) == content_sha256(memory.content)
    )
