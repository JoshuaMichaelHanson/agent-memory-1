import json
import sqlite3
import uuid
from pathlib import Path
from contextlib import closing

import pytest

from agent_memory.database import initialize_database
from agent_memory.doctor import run_doctor
from agent_memory.models import MemoryInput
from agent_memory.service import MemoryService


@pytest.fixture
def project_dir():
    root = Path(__file__).resolve().parents[1] / "tmp" / "tests" / f"retrieval-{uuid.uuid4().hex}"
    root.mkdir(parents=True)
    return root


@pytest.mark.parametrize("fallback", [False, True])
def test_key_ranking_questions_filters_and_touch(project_dir, monkeypatch, fallback):
    service = MemoryService(project_dir / "memory.db")
    target = service.put(MemoryInput(project="p", kind="command", memory_key="run-tests",
                                     content="Use pytest.", importance=1, tags=("test_cli",))).memory
    other = service.put(MemoryInput(project="p", content="Run tests nightly", importance=5)).memory
    service.put(MemoryInput(project="other", memory_key="run-tests", content="Unrelated"))
    if fallback:
        monkeypatch.setattr("agent_memory.service.has_memories_fts", lambda db: False)
    for query in ("run-tests", "Run-Tests", "run tests", "How do I run the tests?",
                  "How do I run tests in this project?", "tests"):
        hits = service.search(project="p", kind="command", query=query, touch=False)
        assert [hit["memory"]["id"] for hit in hits] == [target.id]
    assert service.search(project="p", query="run-tests", tag="testXcli") == []
    for options in ({"min_importance": 4}, {"kind": "note"}):
        hits = service.search(project="p", query="run-tests", touch=False, **options)
        assert [hit["memory"]["id"] for hit in hits] == [other.id]
    hits = service.search(project="p", query="run-tests", limit=1)
    assert [hit["memory"]["id"] for hit in hits] == [target.id]
    assert hits[0]["memory"]["access_count"] == 1
    assert service.get_by_id(other.id, touch=False).access_count == 0


def test_legacy_index_read_only_then_rebuild_and_sync(project_dir):
    path = project_dir / "memory.db"
    if not initialize_database(path).fts5_available:
        pytest.skip("SQLite build lacks FTS5")
    service = MemoryService(path)
    record = service.put(MemoryInput(project="p", memory_key="mirror-latest-only", content="obsolete")).memory
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            DROP TRIGGER memories_after_insert;
            DROP TRIGGER memories_after_update;
            DROP TRIGGER memories_after_delete;
            DROP TABLE memories_fts;
            CREATE VIRTUAL TABLE memories_fts USING fts5(content, tags, content='memories', content_rowid='id');
            INSERT INTO memories_fts(memories_fts) VALUES ('rebuild');
            CREATE TRIGGER memories_after_update AFTER UPDATE ON memories BEGIN SELECT 1; END;
        """)
    assert service.search(project="p", query="latest", touch=False)[0]["search_backend"] == "like"
    assert not list(project_dir.glob("*.bak"))
    assert initialize_database(path).search_backend == "fts5"
    assert service.search(project="p", query="latest", touch=False)[0]["search_backend"] == "fts5"
    service.put(MemoryInput(project="p", memory_key=record.memory_key, content="replacement"))
    assert not service.search(project="p", query="obsolete")
    assert len(service.search(project="p", query="latest OR missing")) == 1
    assert len(service.search(project="p", query='memory_key:latest')) == 1
    assert len(list(project_dir.glob("*.bak"))) == 1
    service.delete_by_id(record.id)
    assert not service.search(project="p", query="latest")
    with closing(sqlite3.connect(path)) as db:
        db.execute("INSERT INTO memories_fts(memories_fts, rank) VALUES ('integrity-check', 1)")


def test_search_mirrors_is_opt_in_scoped_bounded_and_uses_stored_text(project_dir):
    service = MemoryService(project_dir / "memory.db")
    for project, name in [("p", "Build.md"), ("p", "other.txt"), ("other", "Other.md")]:
        doc = project_dir / name
        doc.write_text("prefix " * 120 + "deploy safely " + "suffix " * 120, encoding="utf-8")
        service.mirror_file(project=project, path=doc, project_root=project_dir)
        doc.unlink()
    args = dict(project="p", query="How do we deploy safely?")
    assert not service.search(**args)
    hits = service.search(**args, include_mirrors=True)
    assert len(hits) == 1
    mirror = hits[0]["mirrored_file"]
    assert mirror["path"] == "Build.md"
    assert "deploy safely" in mirror["snippet"]
    assert len(mirror["snippet"]) <= 320
    assert not service.search(**args, include_mirrors=True, kind="note")
    assert service.search(project="p", query="build", include_mirrors=True)
    service.put(MemoryInput(project="p", content="Deploy safely"))
    combined = service.search(**args, include_mirrors=True)
    assert len(combined) == 2 and combined[0]["memory"]["access_count"] == 1
    assert len(service.search(**args, limit=1, include_mirrors=True)) == 1


def test_doctor_checks_only_safe_project_mirrors_without_writing(project_dir):
    db = project_dir / "memory.db"
    service = MemoryService(db)
    for name in ["ok.md", "changed.md", "gone.md", "invalid.md", "unrelated.md"]:
        path = project_dir / name
        path.write_bytes(b"original\n")
        service.mirror_file(project="other" if name == "unrelated.md" else "p", path=path, project_root=project_dir)
    (project_dir / "ok.md").write_bytes(b"original\r\n")
    (project_dir / "changed.md").write_text("changed", encoding="utf-8")
    (project_dir / "gone.md").unlink()
    (project_dir / "invalid.md").write_bytes(b"\xff")
    (project_dir / "unrelated.md").unlink()
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO mirrored_files(project,path,content,content_sha256) VALUES ('p','../outside.md','','')")
    result = run_doctor(database_path=db, project_root=project_dir, project="p")
    check = next(check for check in result.warnings if check.name == "mirror_freshness")
    assert check.details == {"total": 5, "stale": ["changed.md"], "missing": ["gone.md"],
                             "unreadable": ["invalid.md"], "skipped_unsafe": ["../outside.md"]}
    assert (project_dir / "changed.md").read_text() == "changed"
    assert not (project_dir / "gone.md").exists()


@pytest.mark.parametrize("incoming", ["2000-01-01T00:00:00Z", "2025-01-01T01:00:00+01:00", None, "invalid"])
def test_conflicting_import_protects_rows_and_disk_in_preview_and_real_run(project_dir, incoming):
    db = project_dir / "memory.db"
    service = MemoryService(db)
    doc = project_dir / "Guide.md"
    doc.write_text("working copy", encoding="utf-8")
    memory = service.put(MemoryInput(project="p", memory_key="guide", content="local")).memory
    service.mirror_file(project="p", path=doc, project_root=project_dir)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE memories SET updated_at = '2025-01-01T00:00:00Z'")
        conn.execute("UPDATE mirrored_files SET updated_at = '2025-01-01T00:00:00Z'")
    snapshot = project_dir / "in.json"
    snapshot.write_text(json.dumps({
        "format": "agent-memory.snapshot.v1",
        "memories": [
            {"project": "p", "memory_key": "guide", "content": "incoming", "updated_at": incoming},
            {"project": "p", "memory_key": "additional", "content": "accepted"},
        ],
        "mirrored_files": [{"project": "p", "path": "Guide.md", "content": "incoming", "updated_at": incoming}],
    }), encoding="utf-8")
    args = dict(input_path=snapshot, restore_files_root=project_dir)
    for preview in (True, False):
        result = service.import_json_snapshot(**args, dry_run=preview, overwrite_files=True)
        assert result["conflict_count"] == 2
        assert result["skipped_conflict"] == result["mirrored_files_skipped_conflict"] == 1
        assert result["updated"] == result["mirrored_files_updated"] == 0
        assert result["inserted"] == 1
        assert result["conflicts"][0]["memory_key"] == "guide"
        assert result["conflicts"][1]["path"] == "Guide.md"
        assert result["file_restore"]["would_prompt"] == 0
        assert doc.read_text() == "working copy"
        assert service.get_by_id(memory.id, touch=False).content == "local"
        with closing(sqlite3.connect(db)) as conn:
            assert conn.execute("SELECT content FROM mirrored_files").fetchone()[0] == "working copy"
    forced = service.import_json_snapshot(**args, overwrite_newer=True)
    assert forced["updated"] == forced["mirrored_files_updated"] == 1
    assert forced["file_restore"]["skipped_conflict"] == 1
    assert doc.read_text() == "working copy"
    assert service.get_by_id(memory.id, touch=False).content == "incoming"
    repeated = service.import_json_snapshot(**args)
    assert repeated["conflict_count"] == 0
    assert repeated["unchanged"] == 2


def test_import_accepts_newer_timestamp_with_offset(project_dir):
    db = project_dir / "memory.db"
    service = MemoryService(db)
    original = service.put(MemoryInput(project="p", memory_key="guide", content="local")).memory
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE memories SET updated_at = '2025-01-01T00:00:00.999Z'")
    snapshot = project_dir / "in.json"
    snapshot.write_text(json.dumps({
        "format": "agent-memory.snapshot.v1",
        "memories": [{"project": "p", "memory_key": "guide", "content": "incoming",
                      "updated_at": "2024-12-31T21:01:00-03:00"}],
    }), encoding="utf-8")
    assert service.import_json_snapshot(input_path=snapshot)["updated"] == 1
    assert service.get_by_id(original.id, touch=False).content == "incoming"
