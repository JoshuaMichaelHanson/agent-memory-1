"""Project-local relationships. Row IDs never form part of a portable link."""
from __future__ import annotations

import sqlite3
from collections import defaultdict, deque
from typing import Any, NamedTuple

from .database import table_exists
from .errors import MemoryNotFoundError, ValidationError
from .models import memory_from_row
from .security import validate_no_sensitive_content

TYPES = ("SUPERSEDES", "DEPENDS_ON", "RELATED_TO", "CONTRADICTS", "DERIVED_FROM", "APPLIES_TO")
SYMMETRIC = {"RELATED_TO", "CONTRADICTS"}
ACYCLIC = {"SUPERSEDES", "DEPENDS_ON", "DERIVED_FROM"}
MAX_DEPTH = 8
MAX_HISTORY = 100


class Ref(NamedTuple):
    scope: str
    kind: str
    memory_key: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Ref:
        if not row["memory_key"]:
            raise ValidationError("Relationships require stable keys on both memories.")
        return cls(row["scope"], row["kind"], row["memory_key"])

    @classmethod
    def parse(cls, data: Any) -> Ref:
        if not isinstance(data, dict) or set(data) != set(cls._fields):
            raise ValidationError("Each endpoint needs scope, kind and memory_key.")
        if not all(isinstance(v, str) and v.strip() for v in data.values()):
            raise ValidationError("Endpoint fields must be nonempty strings.")
        return cls(*(data[field].strip() for field in cls._fields))


def normalize_type(value: str) -> str:
    name = value.strip().upper().replace("-", "_") if isinstance(value, str) else ""
    if name not in TYPES:
        raise ValidationError("Relationship type must be one of " + ", ".join(TYPES))
    return name


class Link(NamedTuple):
    source: Ref
    target: Ref
    type: str
    reason: str

    @classmethod
    def create(cls, source: Ref, target: Ref, link_type: str, reason: str, *, allow_sensitive: bool = False) -> Link:
        name = normalize_type(link_type)
        if source == target:
            raise ValidationError("A memory cannot link to itself.")
        if not isinstance(reason, str):
            raise ValidationError("Link reason must be text.")
        validate_no_sensitive_content(reason, location="link reason", allow_sensitive=allow_sensitive)
        if name in SYMMETRIC and source > target:
            source, target = target, source
        return cls(source, target, name, reason.strip())

    def to_dict(self) -> dict[str, Any]:
        return {"source": self.source._asdict(), "target": self.target._asdict(),
                "type": self.type, "reason": self.reason}

    def insert(self, db: sqlite3.Connection, project: str) -> None:
        db.execute(
            """INSERT INTO memory_links(project, source_scope, source_kind, source_key,
                                        target_scope, target_kind, target_key, type, reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (project, *self.source, *self.target, self.type, self.reason),
        )


def read_links(db: sqlite3.Connection, project: str, link_type: str | None = None) -> list[Link]:
    if not table_exists(db, "memory_links"):
        return []
    sql = """SELECT source_scope, source_kind, source_key, target_scope, target_kind, target_key, type, reason
             FROM memory_links WHERE project = ?"""
    args = [project]
    if link_type:
        sql += " AND type = ?"
        args.append(link_type)
    rows = db.execute(sql + " ORDER BY 1,2,3,4,5,6,7", args)
    return [Link(Ref(*r[:3]), Ref(*r[3:6]), r[6], r[7]) for r in rows]


def lookup(db: sqlite3.Connection, *, project: str | None, memory_id: int | None = None,
           key: str | None = None, kind: str | None = None, scope: str | None = None) -> sqlite3.Row:
    if (memory_id is None) == (key is None):
        raise ValidationError("Provide exactly one memory ID or key per endpoint.")
    if memory_id is not None and memory_id < 1:
        raise ValidationError("Memory IDs must be positive.")
    if key is not None and not key.strip():
        raise ValidationError("A memory key cannot be blank.")
    if key is not None and not (project and project.strip()):
        raise ValidationError("A keyed lookup requires --project.")
    fields = {"id": memory_id, "project": project, "memory_key": key, "kind": kind, "scope": scope}
    filters = {k: v.strip() if isinstance(v, str) else v for k, v in fields.items() if v is not None}
    where = " AND ".join(f"{k} = ?" for k in filters)
    rows = db.execute(f"SELECT * FROM memories WHERE {where} LIMIT 2", tuple(filters.values())).fetchall()
    if not rows:
        raise MemoryNotFoundError("No memory matched the relationship lookup.")
    if len(rows) != 1:
        raise ValidationError("Ambiguous memory key. Specify the scope and kind or use an ID.")
    return rows[0]


class Graph:
    """Adjacency for one project. Validate proposed edges before changing SQLite."""

    def __init__(self, links: list[Link]):
        self.edges: dict[tuple[Ref, Ref, str], Link] = {}
        self.outgoing: dict[tuple[Ref, str], set[Ref]] = defaultdict(set)
        self.successors: dict[Ref, Ref] = {}
        for link in links:
            self._record(link)

    def _record(self, link: Link) -> None:
        self.edges[link.source, link.target, link.type] = link
        self.outgoing[link.source, link.type].add(link.target)
        if link.type == "SUPERSEDES":
            self.successors[link.target] = link.source

    def add(self, link: Link) -> bool:
        source, target, name, reason = link
        existing = self.edges.get((source, target, name))
        if existing:
            if existing.reason != reason:
                raise ValidationError("That relationship already exists with a different reason.")
            return False
        if name == "SUPERSEDES" and target in self.successors:
            raise ValidationError("This memory already has a replacement. Supersede its current successor instead.")
        if name in ACYCLIC:
            todo, seen = [target], set()
            while todo:
                node = todo.pop()
                if node == source:
                    raise ValidationError(f"This {name} relationship would create a cycle.")
                if node not in seen:
                    seen.add(node)
                    todo.extend(self.outgoing.get((node, name), ()))
        self._record(link)
        return True

    def current(self, node: Ref) -> Ref:
        # Follow at most one edge per distinct predecessor. The output limit
        # bounds history display, never how far back a search can start.
        seen = set()
        while node in self.successors:
            if node in seen:
                raise ValidationError("Supersession cycle detected.")
            seen.add(node)
            node = self.successors[node]
        return node

    def traverse(self, db: sqlite3.Connection, root: sqlite3.Row, *, history: bool, depth: int,
                 limit: int, direction: str) -> dict[str, Any]:
        start = Ref.from_row(root)
        if history:
            start = self.current(start)
        adjacent = defaultdict(list)
        for edge in self.edges.values():
            if direction != "in" or edge.type in SYMMETRIC:
                adjacent[edge.source].append((edge.target, edge))
            if direction != "out" or edge.type in SYMMETRIC:
                adjacent[edge.target].append((edge.source, edge))

        # Breadth first, with one result per memory and all edges from its first parent.
        queue = deque([(start, 0, [])])
        seen = {start}
        results = []
        truncated = False
        while queue:
            node, distance, links = queue.popleft()
            if distance or history:
                if len(results) == limit:
                    truncated = True
                    break
                row = lookup(db, project=root["project"], key=node.memory_key, scope=node.scope, kind=node.kind)
                results.append({"memory": memory_from_row(row).to_dict(), "depth": distance,
                                "links": [link.to_dict() for link in links]})
            if distance >= depth:
                continue
            neighbors = defaultdict(list)
            for neighbor, edge in adjacent[node]:
                if neighbor not in seen:
                    neighbors[neighbor].append(edge)
            for neighbor, edges in neighbors.items():
                seen.add(neighbor)
                queue.append((neighbor, distance + 1, edges))
        return {"root": memory_from_row(root).to_dict(), "count": len(results),
                "results": results, "truncated": truncated}


def snapshot_links(raw: Any, project: str, keys: set[Ref], *, allow_sensitive: bool) -> list[Link]:
    if not isinstance(raw, list):
        raise ValidationError("Snapshot links must be an array.")
    graph = Graph([])
    for index, item in enumerate(raw):
        try:
            if not isinstance(item, dict) or not isinstance(project, str) or not project.strip():
                raise ValidationError("A link needs a snapshot project and two endpoints.")
            if set(item) - {"source", "target", "type", "reason"}:
                raise ValidationError("Unexpected link fields. The project is inherited from the snapshot.")
            source, target = Ref.parse(item.get("source")), Ref.parse(item.get("target"))
            if source not in keys or target not in keys:
                raise ValidationError("Both endpoints must exist in the snapshot project.")
            link = Link.create(source, target, item.get("type"), item.get("reason", ""), allow_sensitive=allow_sensitive)
            graph.add(link)
        except ValidationError as exc:
            raise ValidationError(f"links[{index}]: {exc}") from exc
    return list(graph.edges.values())
