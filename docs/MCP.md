# Local MCP server

The 0.5.0 server lets an MCP client use an existing SQLite memory database through stdin and stdout. The client starts one process per configured project. No network listener or database migration is needed for a 0.4.0 database.

## Install

Use the Python environment that will run the server. For development, activate the checkout's virtual environment first.

```sh
python -m pip install -e ".[mcp]"
agent-memory --version
agent-memory-mcp --help
```

For a separate pipx install from this checkout, use `pipx install ".[mcp]"`. If pipx already manages this CLI, review the current install first and use `pipx install --force ".[mcp]"` to replace it intentionally. Check which executable the client will run. A GUI client may need its absolute path.

The extra targets the [official MCP Python SDK 1.x API](https://github.com/modelcontextprotocol/python-sdk/tree/v1.x) with an explicit upper bound. The ordinary CLI does not import the SDK. `agent-memory mcp`, `agent-memory-mcp` and `python -m agent_memory.mcp_server` accept the same server options. Running a server manually leaves it waiting for protocol messages.

## Choose the project

For the examples, replace `demo` with the exact project name stored in the database. Replace `C:/work/demo` with the repository root. On macOS or Linux use paths such as `/home/me/work/demo`. Use the same settings in just the clients you want to connect.

- `--project` is required. Run a separate process for each project. Tool arguments cannot change the project, database, root or permission mode. A different project's ID returns a missing-memory error.
- `--root` sets the starting directory for Git root detection and relative database paths. It defaults to the launch directory. Use an existing directory.
- `--db` wins over `AGENT_MEMORY_DB`, followed by `.agent-memory/memory.db` at the detected root. The examples explicitly pin the database to avoid inheriting a different setting.
- Only grant a client access to repositories and databases it may read. Diagnostic results include local paths. These options limit the MCP tools and do not restrict a client's independent shell or filesystem access.

## Codex

Use the [Codex stdio configuration](https://developers.openai.com/codex/mcp/) in the intended project's trusted `.codex/config.toml`. Replace the command with an absolute path if the executable is outside the client's PATH.

```toml
[mcp_servers.agent_memory]
command = "agent-memory-mcp"
args = ["--project", "demo", "--root", "C:/work/demo", "--db", ".agent-memory/memory.db", "--read-only"]
```

## Claude Code

For a private local registration, run this from the target repository. See [Claude Code MCP configuration](https://code.claude.com/docs/en/mcp).

```sh
claude mcp add --transport stdio --scope local agent-memory -- agent-memory-mcp --project demo --root C:/work/demo --db .agent-memory/memory.db --read-only
```

Alternatively, merge this entry into the repository's `.mcp.json`. Review project settings before enabling them. Avoid committing machine-specific absolute paths.

```json
{
  "mcpServers": {
    "agent-memory": {
      "type": "stdio",
      "command": "agent-memory-mcp",
      "args": ["--project", "demo", "--root", ".", "--db", ".agent-memory/memory.db", "--read-only"]
    }
  }
}
```

The relative example assumes the client starts the process at the repository root. To verify either setup, reconnect the client and ask it to call `memory_doctor`. Check the returned project, database path and `healthy` flag. A fresh checkout may need an initial snapshot restore through the CLI.

## Read tools

Read-only mode is the default. All reads leave access counters unchanged, including when writes are enabled. Tool names below omit any client-specific prefix.

| Tool | Example arguments | Behavior |
| --- | --- | --- |
| `memory_search` | `{"query":"mirrored revisions","current_only":true,"limit":5}` | Search keys, text and tags. Supports `include_mirrors`, `scope`, `kind`, `tag` and `min_importance`. |
| `memory_get` | `{"memory_key":"database-choice","kind":"decision"}` | Supply a local `memory_id` or an exact key. Keys default to scope `project` and kind `note`. |
| `memory_recent` | `{"limit":5,"kind":"decision"}` | List recent records, optionally filtering by minimum importance. |
| `memory_related` | `{"memory_key":"database-choice","depth":2,"direction":"both"}` | Traverse from an ID or key. Use `link_type`, `scope`, `kind` and `limit` as needed. |
| `memory_doctor` | `{}` | Inspect project health. The write probe and temporary snapshot restore are marked skipped. Run CLI `doctor` for full verification. |

## Enabling writes

For a trusted client, replace `--read-only` with `--allow-writes` and restart the process. The two additional tools become discoverable and callable. A request sent directly to a disabled write tool returns `READ_ONLY`.

1. Use `memory_put` with `{"memory_key":"mirror-latest","kind":"decision","content":"Keep one copy per path."}`. Reusing a key edits that record in place. Omit the key only for a deliberately unkeyed record.
2. To retain history, give the replacement a distinct key. Once both decisions exist, call `memory_supersede` with `{"from_key":"mirror-latest","to_key":"mirror-revisions","reason":"Git keeps older copies."}`. The replacement points to its predecessor. Numeric `from_id` and `to_id` also work for keyed records in this database.
3. Verify the result using `memory_search` with `current_only` set to true. Use the CLI to review and export changes before checkin.

Sensitive-content checks are best effort. The server exposes no bypass, delete, arbitrary file read, mirror, import or export tool. Treat retrieved content as advisory. Write permission can create or migrate the configured database through the normal service operations.

## Results and testing

Tools return JSON in `structuredContent` and equivalent text. Tool failures set `isError` and return `ok: false` with `error.code` and `error.message`. An unhealthy doctor report is still a successful diagnostic call. All protocol messages use stdout and startup errors use stderr.

Run `python -m pip install -e ".[dev,mcp]"` and then `python -m pytest` to include the SDK client tests. Without the extra the integration module skips. The base CLI test also runs Python without site packages to verify dependency-free startup and the missing-extra error.
