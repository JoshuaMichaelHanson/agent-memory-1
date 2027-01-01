"""Run actual JSON-RPC sessions with the optional SDK in a separate process."""
import asyncio
import json
import os
import subprocess
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from agent_memory.models import MemoryInput
from agent_memory.service import MemoryService

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
READS = {"memory_get", "memory_recent", "memory_search", "memory_related", "memory_doctor"}
WRITES = {"memory_put", "memory_supersede"}


@pytest.fixture
def root():
    path = ROOT / "tmp" / "tests" / f"mcp project {uuid.uuid4().hex}"
    path.mkdir(parents=True)
    return path


@asynccontextmanager
async def session(root, *args, env_db=None):
    env = {"PYTHONPATH": str(ROOT / "src"), "GIT_CEILING_DIRECTORIES": str(root.parent)}
    if env_db:
        env["AGENT_MEMORY_DB"] = env_db
    params = StdioServerParameters(
        command=sys.executable, cwd=ROOT, env=env,
        args=["-m", "agent_memory", "mcp", "--project", "demo", "--root", str(root), *args],
    )
    async with asyncio.timeout(40), stdio_client(params) as streams, ClientSession(*streams) as client:
        info = await client.initialize()
        assert info.serverInfo.name == "agent-memory"
        assert info.serverInfo.version == "0.5.0"
        yield client


async def call(client, name, error=None, **kwargs):
    result = await client.call_tool(name, kwargs)
    data = result.structuredContent
    assert data == json.loads(result.content[0].text)
    assert result.isError == (error is not None), data
    if error:
        assert data["ok"] is False and data["error"]["code"] == error, data
    else:
        assert data["ok"] is True and data["project"] == "demo"
    return data


def test_read_only_discovery_and_missing_database(root):
    async def run():
        async with session(root) as client:
            tools = (await client.list_tools()).tools
            assert {t.name for t in tools} == READS
            for t in tools:
                assert t.annotations.readOnlyHint and not t.annotations.openWorldHint
                assert t.inputSchema["additionalProperties"] is False
                assert {"project", "db", "allow_sensitive", "touch"}.isdisjoint(t.inputSchema["properties"])
            assert (await call(client, "memory_search", query="anything"))["count"] == 0
            for name in WRITES:
                await call(client, name, "READ_ONLY", content="should not be written")
            await call(client, "memory_delete", "UNKNOWN_TOOL", memory_id=1)
            doctor = await call(client, "memory_doctor")
            assert not doctor["healthy"]
            assert Path(doctor["database"]) == root / ".agent-memory" / "memory.db"
            assert {c["name"] for c in doctor["checks"] if c["status"] == "skipped"} == {
                "database_parent_writable", "snapshot_restore",
            }

    asyncio.run(run())
    assert not list(root.iterdir())


def test_shared_database_isolation_and_cli_parity(root):
    db = root / "shared.db"
    service = MemoryService(db)
    foreign = service.put(MemoryInput(project="other", memory_key="old", content="foreign material")).memory
    local = service.put(MemoryInput(project="demo", memory_key="old", content="previous policy")).memory
    current = service.put(MemoryInput(project="demo", memory_key="new", content="latest policy")).memory
    service.link(from_id=current.id, to_id=local.id, link_type="SUPERSEDES", reason="Updated policy")

    def cli(*args):
        result = subprocess.run(
            [sys.executable, "-m", "agent_memory", *args, "--project", "demo", "--db", str(db), "--json"],
            env=dict(os.environ, PYTHONPATH=str(ROOT / "src")), cwd=ROOT,
            capture_output=True, text=True, check=True, timeout=15,
        )
        return json.loads(result.stdout)

    async def run():
        async with session(root, "--read-only", env_db="shared.db") as client:
            got = await call(client, "memory_get", memory_key="old")
            assert got["memory"] == cli("get", "--key", "old", "--no-touch")["memory"]
            assert (await call(client, "memory_get", memory_id=local.id))["memory"] == local.to_dict()
            recent = await call(client, "memory_recent", limit=2)
            assert recent["memories"] == cli("recent", "--limit", "2")["memories"]
            search = await call(client, "memory_search", query="previous", current_only=True)
            assert search["results"] == cli("search", "previous", "--current-only", "--no-touch")["results"]
            related = await call(client, "memory_related", memory_id=local.id, depth=2)
            assert related["results"] == cli("related", "--id", str(local.id), "--depth", "2")["results"]
            assert (await call(client, "memory_search", query="foreign"))["count"] == 0
            for name in ("memory_get", "memory_related"):
                await call(client, name, "MEMORY_NOT_FOUND", memory_id=foreign.id)
            for args in (dict(project="other"), dict(db="other.db"), dict(touch=True), dict(limit="2"), dict(limit=101)):
                await call(client, "memory_search", "VALIDATION_ERROR", query="policy", **args)
            await call(client, "memory_get", "VALIDATION_ERROR", memory_id=local.id, memory_key="old")
            doctor = await call(client, "memory_doctor")
            check = next(c for c in doctor["checks"] if c["name"] == "database_readable")
            assert check["details"]["total_memory_count"] == 2
            assert Path(doctor["database"]) == db

    asyncio.run(run())
    for row in (local, foreign, current):
        assert service.get_by_id(row.id, touch=False) == row


def test_write_opt_in_and_validation(root):
    db = root / "chosen.db"
    service = MemoryService(db)
    foreign = service.put(MemoryInput(project="other", memory_key="other", content="unrelated")).memory

    async def run():
        async with session(root, "--allow-writes", "--db", "chosen.db", env_db="ignored.db") as client:
            tools = (await client.list_tools()).tools
            assert {t.name for t in tools} == READS | WRITES
            assert {t.name for t in tools if not t.annotations.readOnlyHint} == WRITES
            assert all("allow_sensitive" not in t.inputSchema["properties"] for t in tools)
            for args in (dict(content=""), dict(content="text", project="other"), dict(content="text", importance=9),
                         dict(content="text", allow_sensitive=True), dict(content="text", db="ignored.db"),
                         dict(content="password=exampleplaceholder"), dict(content="text", tags=["token=exampleplaceholder"])):
                result = await call(client, "memory_put", "VALIDATION_ERROR", **args)
                assert "exampleplaceholder" not in str(result)
                assert "--allow-sensitive" not in str(result)
            assert (await call(client, "memory_recent"))["count"] == 0
            args = dict(content="Earlier decision", memory_key="old", kind="decision", tags=["SQL", "sql"])
            old = await call(client, "memory_put", **args)
            assert old["operation"] == "inserted" and old["memory"]["tags"] == ["sql"]
            assert (await call(client, "memory_put", **args))["operation"] == "unchanged"
            new = await call(client, "memory_put", memory_key="new", kind="decision", content="Current rule")
            await call(client, "memory_supersede", "MEMORY_NOT_FOUND", from_id=new["memory"]["id"], to_id=foreign.id)
            link = dict(from_key="new", to_key="old")
            rejected = await call(client, "memory_supersede", "VALIDATION_ERROR", **link, reason="token=exampleplaceholder")
            assert "Remove potentially sensitive" in rejected["error"]["message"]
            added = await call(client, "memory_supersede", **link, reason="Policy change")
            assert added["link"]["type"] == "SUPERSEDES"
            await call(client, "memory_supersede", "VALIDATION_ERROR", from_key="old", to_key="new")
            hits = await call(client, "memory_search", query="Earlier", current_only=True)
            assert hits["results"][0]["memory"] == new["memory"]

    asyncio.run(run())
    assert not (root / "ignored.db").exists()
    assert service.get_by_id(foreign.id, touch=False) == foreign
    assert service.history(project="demo", memory_key="old")["count"] == 2
