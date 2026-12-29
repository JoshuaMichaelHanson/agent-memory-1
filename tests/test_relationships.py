import json
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

import pytest

from agent_memory.cli import main
from agent_memory.database import initialize_database, inspect_database
from agent_memory.errors import MemoryNotFoundError, ValidationError
from agent_memory.models import MemoryInput
from agent_memory.relationships import TYPES
from agent_memory.service import MemoryService


@pytest.fixture
def service():
    root = Path(__file__).resolve().parents[1] / "tmp" / "tests" / f"relationships-{uuid.uuid4().hex}"
    root.mkdir(parents=True)
    return MemoryService(root / "memory.db")


def put(service, key, content=None, **options):
    defaults = dict(project="demo", kind="decision", memory_key=key, content=content or key or "unkeyed")
    return service.put(MemoryInput(**(defaults | options))).memory.id


def connect(service, source, target, link_type="supersedes", **options):
    return service.link(from_id=source, to_id=target, link_type=link_type, **options)


def ids(result):
    return [r["memory"]["id"] for r in result["results"]]


def test_schema_v2_upgrade_preserves_data_and_makes_one_backup(service):
    path = service.database_path
    original = put(service, "legacy")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE memory_links")
        db.execute("UPDATE schema_metadata SET value = '2' WHERE key = 'schema_version'")
    assert inspect_database(path, "demo").schema_version == "2"
    assert service.related(memory_id=original)["count"] == 0
    assert ids(service.history(memory_id=original)) == [original]
    assert service.search(project="demo", query="legacy", current_only=True, touch=False)
    assert not list(path.parent.glob("*.bak"))
    assert initialize_database(path).schema_version == "3"
    connect(service, put(service, "new"), original)
    backups = list(path.parent.glob("*.schema-v2-*.bak"))
    assert len(backups) == 1
    assert inspect_database(backups[0], "demo").schema_version == "2"
    assert MemoryService(backups[0]).get_by_id(original, touch=False).memory_key == "legacy"
    with closing(sqlite3.connect(path)) as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert service.search(project="demo", query="legacy", touch=False)[0]["memory"]["id"] == original


@pytest.mark.parametrize("name", TYPES)
def test_types_direction_idempotence_and_deletion(service, name):
    a, b = put(service, "a"), put(service, "b")
    assert connect(service, b, a, name.lower())["operation"] == "inserted"
    assert connect(service, b, a, name)["operation"] == "unchanged"
    assert ids(service.related(memory_id=b, direction="out", link_type=name)) == [a]
    assert ids(service.related(memory_id=a, direction="in")) == [b]
    if name in ("RELATED_TO", "CONTRADICTS"):
        assert connect(service, a, b, name)["operation"] == "unchanged"
        assert ids(service.related(memory_id=a, direction="out")) == [b]
    else:
        assert not ids(service.related(memory_id=a, direction="out"))
    service.delete_by_key(project="demo", scope="project", kind="decision", memory_key="a")
    assert not ids(service.related(memory_id=b))
    a = put(service, "a")
    connect(service, b, a, name)
    service.delete_by_id(b)
    assert not ids(service.related(memory_id=a))


@pytest.mark.parametrize("name", ["SUPERSEDES", "DEPENDS_ON", "DERIVED_FROM"])
def test_cycle_prevention(service, name):
    a, b, c = (put(service, k) for k in "abc")
    connect(service, a, b, name)
    connect(service, b, c, name)
    with pytest.raises(ValidationError, match="cycle"):
        connect(service, c, a, name)
    if name == "SUPERSEDES":
        with pytest.raises(ValidationError, match="replacement"):
            connect(service, a, c, name)


def test_scope_keys_and_guardrails(service):
    a = put(service, "ambiguous")
    b = put(service, "ambiguous", scope="user")
    other = put(service, "foreign", project="other")
    for invalid in (a, other, put(service, None)):
        with pytest.raises(ValidationError):
            connect(service, a, invalid)
    with pytest.raises(ValidationError, match="type"):
        connect(service, a, b, "unknown")
    with pytest.raises(ValidationError, match="Sensitive"):
        connect(service, a, b, reason="password=exampleplaceholder")
    with pytest.raises(MemoryNotFoundError):
        connect(service, a, 999)
    with pytest.raises(MemoryNotFoundError):
        service.related(memory_id=a, project="other")
    with pytest.raises(ValidationError, match="Ambiguous"):
        service.history(project="demo", memory_key="ambiguous")
    service.link(project="demo", from_key="ambiguous", from_scope="user", to_id=a, link_type="supersedes")
    assert ids(service.history(project="demo", memory_key="ambiguous", scope="project")) == [b, a]


def test_breadth_first_depth_diamond_and_cycle(service):
    a, b, c, d, e = (put(service, k) for k in "abcde")
    for src, dst in [(a, b), (a, c), (b, d), (c, d), (d, e), (e, b)]:
        connect(service, src, dst, "applies_to")
    connect(service, a, b, "related_to")
    assert ids(service.related(memory_id=a)) == [b, c]
    rows = service.related(memory_id=a, direction="out", depth=8)
    assert ids(rows) == [b, c, d, e]
    assert [hit["depth"] for hit in rows["results"]] == [1, 1, 2, 3]
    assert len(rows["results"][0]["links"]) == 2
    assert service.related(memory_id=a, depth=2, limit=2)["truncated"]
    assert ids(service.related(memory_id=a, depth=2, direction="out")) == [b, c, d]
    for depth in (0, 9):
        with pytest.raises(ValidationError):
            service.related(memory_id=a, depth=depth)


@pytest.mark.parametrize("like", [False, True])
def test_legacy_terms_follow_replacements_and_keep_history(service, monkeypatch, like):
    if like:
        monkeypatch.setattr("agent_memory.service.has_memories_fts", lambda db: False)
    first = put(service, "mirror-v1", "Keep mirrored revisions.", importance=5, tags=("old",))
    middle = put(service, "mirror-v2", "Keep two mirrored revisions.", importance=4)
    current = put(service, "mirror-latest", "Keep one current file per path.")
    extra = put(service, "git", "Git retains mirrored revisions.", importance=1)
    connect(service, middle, first, reason="Limit disk use")
    connect(service, current, middle, reason="Git retains history")
    args = dict(project="demo", query="mirrored revisions", limit=2)
    assert [r["memory"]["id"] for r in service.search(**args, touch=False)] == [first, middle]
    hits = service.search(**args, current_only=True)
    assert [r["memory"]["id"] for r in hits] == [current, extra]
    assert hits[0]["matched_from"]["id"] == first
    assert not service.search(**args, current_only=True, tag="old")
    assert not service.search(**args, current_only=True, min_importance=4)
    assert service.search(project="demo", query="mirror-v1", current_only=True, touch=False)[0]["memory"]["id"] == current
    history = service.history(memory_id=first)
    assert ids(history) == [current, middle, first]
    assert [r["memory"]["access_count"] for r in history["results"]] == [1, 0, 0]
    assert history["results"][1]["links"][0]["reason"] == "Git retains history"
    assert history["results"][2]["memory"]["content"] == "Keep mirrored revisions."
    assert service.history(memory_id=current, limit=2)["truncated"]


def test_snapshot_round_trip_with_different_ids_and_filtered_export(service):
    a = put(service, "old", importance=2)
    b = put(service, "new", importance=5)
    connect(service, b, a, reason="Simplify maintenance")
    target = MemoryService(service.database_path.with_name("restored.db"))
    put(target, "unrelated", project="elsewhere")
    put(target, "different", project="elsewhere")
    path = service.database_path.with_suffix(".json")
    result = service.export_json_snapshot(project="demo", output_path=path, verify=True)
    assert result["verification"]["links_inserted"] == 1
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["format"] == "agent-memory.snapshot.v2"
    assert payload["links"][0]["source"] == {"memory_key": "new", "scope": "project", "kind": "decision"}
    assert target.import_json_snapshot(input_path=path, dry_run=True)["links_inserted"] == 1
    assert target.import_json_snapshot(input_path=path)["links_inserted"] == 1
    assert target.import_json_snapshot(input_path=path)["links_unchanged"] == 1
    history = target.history(project="demo", memory_key="old")
    assert min(ids(history)) > b
    assert [h["memory"]["memory_key"] for h in history["results"]] == ["new", "old"]
    md = path.with_suffix(".md")
    target.export_markdown(project="demo", output_path=md)
    assert "SUPERSEDES" in md.read_text(encoding="utf-8")
    assert "Simplify maintenance" in md.read_text(encoding="utf-8")
    limited = target.export_json_snapshot(project="demo", output_path=path, min_importance=4, verify=True)
    assert limited["link_count"] == 0 and limited["memory_count"] == 1


def test_invalid_import_and_conflicts_are_safe(service):
    a, b = put(service, "a"), put(service, "b")
    connect(service, b, a)
    path = service.database_path.with_suffix(".json")
    service.export_json_snapshot(project="demo", output_path=path)
    data = json.loads(path.read_text(encoding="utf-8"))
    target = MemoryService(service.database_path.with_name("new.db"))
    bad = data["links"][0]
    for patch in ({"target": dict(bad["target"], memory_key="unknown")}, {"type": "bad"}, {"project": "other"},
                  {"reason": "password=exampleplaceholder"}, {"source": bad["target"]}):
        path.write_text(json.dumps(dict(data, links=[bad | patch])), encoding="utf-8")
        with pytest.raises(ValidationError):
            target.import_json_snapshot(input_path=path)
        assert not target.database_path.exists()
    inverse = dict(bad, source=bad["target"], target=bad["source"])
    for patch in ({"links": [bad, inverse]}, {"memories": data["memories"] * 2},
                  {"memories": data["memories"] + [dict(data["memories"][0], project="other")]}):
        path.write_text(json.dumps(data | patch), encoding="utf-8")
        with pytest.raises(ValidationError):
            target.import_json_snapshot(input_path=path)
        assert not target.database_path.exists()
    for m in data["memories"]:
        m["updated_at"] = "2001-01-01"
    path.write_text(json.dumps(data), encoding="utf-8")
    put(target, "a", "newer local information")
    for preview in [True, False]:
        result = target.import_json_snapshot(input_path=path, dry_run=preview)
        assert result["links_skipped_conflict"] == 1
    assert target.import_json_snapshot(input_path=path, overwrite_newer=True)["links_inserted"] == 1


def test_import_cycle_rolls_back_other_changes(service):
    a, b = put(service, "a"), put(service, "b")
    connect(service, b, a)
    path = service.database_path.with_suffix(".json")
    service.export_json_snapshot(project="demo", output_path=path)
    target = MemoryService(service.database_path.with_name("target.db"))
    connect(target, put(target, "a"), put(target, "b"))
    data = json.loads(path.read_text(encoding="utf-8"))
    data["memories"].append({"project": "demo", "memory_key": "extra", "content": "extra"})
    path.write_text(json.dumps(data), encoding="utf-8")
    for preview in (True, False):
        with pytest.raises(ValidationError, match="cycle"):
            target.import_json_snapshot(input_path=path, dry_run=preview)
        assert not target.search(project="demo", query="extra")


def test_cli_relationships(service, capsys):
    old = put(service, "legacy")
    new = put(service, "latest")

    def run(*args):
        assert main([*args, "--db", str(service.database_path), "--json"]) == 0
        return json.loads(capsys.readouterr().out)

    assert run("link", "--from", str(new), "--to", str(old), "--type", "supersedes",
               "--reason", "Updated")["operation"] == "inserted"
    assert ids(run("related", "--id", str(old), "--depth", "2")) == [new]
    assert ids(run("history", "--project", "demo", "--key", "legacy")) == [new, old]
    assert run("search", "legacy", "--project", "demo", "--current-only")["results"][0]["memory"]["id"] == new
    assert main(["history", "--id", str(old), "--db", str(service.database_path)]) == 0
    output = capsys.readouterr().out
    assert all(s in output for s in ("legacy", "latest", "Updated", "SUPERSEDES"))
