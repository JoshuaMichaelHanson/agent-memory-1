"""Project-scoped retrieval over memories and optional Markdown excerpts."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from .models import memory_from_row, normalize_tags
from .relationships import Graph, Ref, read_links


QUESTION = re.compile(r"^(how|what|where|when|why|which|can|could|should|do|does|is|are)\s", re.I)
FILLER = frozenset(
    "how what where when why which can could should do does did is are was i we you a an the to for our my please".split()
)
PROJECT_CONTEXT = re.compile(r"\s+(?:in|for|on) (?:this|the|our) (?:repo|repository|project)\??$", re.I)
FTS_SYNTAX = re.compile(r'\b(?:AND|OR|NOT|NEAR)\b|["*:^()]')


def query_terms(query: str) -> tuple[str, list[str]]:
    """Keep explicit FTS expressions intact. Simplify plain English questions."""
    if (QUESTION.match(query) or query.endswith("?")) and not FTS_SYNTAX.search(query):
        terms = re.findall(r"[^\W_]+", PROJECT_CONTEXT.sub("", query))
        terms = [word for word in terms if word.lower() not in FILLER] or terms
        query = " ".join(f'"{word}"' for word in terms)
        return query, terms
    return query, re.findall(r"[^\W_]+", query)


def like_terms(terms: list[str], columns: tuple[str, ...]) -> tuple[str, list[str]]:
    # Terms consist only of letters and digits, so no LIKE wildcards survive.
    clause = "(" + " OR ".join(f"{column} LIKE ?" for column in columns) + ")"
    return " AND ".join([clause] * len(terms)), [f"%{term}%" for term in terms for _ in columns]


def search_records(
    connection: sqlite3.Connection, *, project: str, query: str, limit: int,
    scope: str | None, kind: str | None, tag: str | None, min_importance: int | None,
    use_fts: bool, include_mirrors: bool, current_only: bool = False,
) -> list[dict[str, Any]]:
    clauses = ["m.project = ?"]
    params: list[object] = [project]
    if scope:
        clauses.append("m.scope = ?")
        params.append(scope.strip())
    if kind:
        clauses.append("m.kind = ?")
        params.append(kind.strip())
    if tag and (tags := normalize_tags((tag,))):
        clauses.append("instr(',' || m.tags || ',', ',' || ? || ',') > 0")
        params.append(tags[0])
    if min_importance is not None:
        clauses.append("m.importance >= ?")
        params.append(min_importance)
    where = " AND ".join(clauses)
    expression, terms = query_terms(query)
    backend = "fts5" if use_fts else "like"

    graph = Graph(read_links(connection, project, "SUPERSEDES")) if current_only else None
    # Several ranked hits can lead to one replacement. Stop only after resolving
    # and deduplicating enough results, without fetching the whole candidate list.
    candidate_limit = -1 if graph and graph.successors else limit
    hits: dict[int, dict[str, Any]] = {}

    def collect(rows: sqlite3.Cursor) -> None:
        for row in rows:
            match = row
            if graph and row["memory_key"]:
                source = Ref.from_row(row)
                current = graph.current(source)
                if current != source:
                    match = connection.execute(
                        f"""SELECT m.* FROM memories m WHERE {where}
                            AND m.scope = ? AND m.kind = ? AND m.memory_key = ?""",
                        (*params, *current),
                    ).fetchone()
                    if match is None:
                        continue
            if match["id"] in hits:
                continue
            result = {"memory": memory_from_row(match).to_dict(), "score": row["score"], "search_backend": backend}
            if match is not row:
                result["matched_from"] = {"id": row["id"], **source._asdict()}
            hits[match["id"]] = result
            if len(hits) == limit:
                break

    # Treat a literal key as a lookup even if it contains operators or punctuation.
    collect(connection.execute(
        f"""SELECT m.*, NULL AS score FROM memories m
            WHERE {where} AND m.memory_key = ? COLLATE NOCASE
            ORDER BY m.importance DESC, m.updated_at DESC, m.id DESC LIMIT ?""",
        (*params, query, candidate_limit),
    ))
    if terms and len(hits) < limit:
        if use_fts:
            sql = f"""SELECT m.*, bm25(memories_fts, 1, 1, 3) AS score
                      FROM memories_fts JOIN memories m ON m.id = memories_fts.rowid
                      WHERE {where} AND memories_fts MATCH ?
                      ORDER BY m.importance DESC, score, m.updated_at DESC, m.id DESC LIMIT ?"""
            try:
                rows = connection.execute(sql, (*params, expression, candidate_limit))
            except sqlite3.OperationalError:
                literal = " ".join(f'"{term}"' for term in terms)
                rows = connection.execute(sql, (*params, literal, candidate_limit))
        else:
            match, patterns = like_terms(terms, ("m.content", "m.tags", "m.memory_key"))
            rows = connection.execute(
                f"""SELECT m.*, NULL AS score FROM memories m WHERE {where} AND {match}
                    ORDER BY m.importance DESC, m.updated_at DESC, m.id DESC LIMIT ?""",
                (*params, *patterns, candidate_limit),
            )
        collect(rows)
        rows.close()

    results = list(hits.values())
    # Mirrors have no kind, scope, tags or importance and cannot satisfy those filters.
    if include_mirrors and len(clauses) == 1 and terms and len(results) < limit:
        results.extend(search_mirrors(connection, project, terms, limit - len(results)))
    return results


def search_mirrors(connection: sqlite3.Connection, project: str, terms: list[str], limit: int) -> list[dict[str, Any]]:
    match, patterns = like_terms(terms, ("path", "content"))
    # v1 may have multiple revisions and lacks updated_at.
    current = any(row[1] == "updated_at" for row in connection.execute("PRAGMA table_info(mirrored_files)"))
    timestamp = "updated_at" if current else "created_at"
    latest = "" if current else "AND id IN (SELECT MAX(id) FROM mirrored_files GROUP BY project, path)"
    rows = connection.execute(
        f"""SELECT project, path, {timestamp} AS updated_at,
                   substr(content, max(1, instr(lower(content), lower(?)) - 80), 320) AS snippet
            FROM mirrored_files WHERE project = ? AND lower(path) LIKE '%.md' {latest} AND {match}
            ORDER BY updated_at DESC, path LIMIT ?""",
        (terms[0], project, *patterns, limit),
    )
    return [{"mirrored_file": dict(row), "score": None, "search_backend": "like"} for row in rows]
