# agent-memory

`agent-memory` is a small Python 3.11+ command-line tool for durable AI-agent memory backed by SQLite.

It lets coding agents and humans store project facts, decisions, commands, constraints, and workflow notes in a local SQLite database with full-text search when available. The CLI and [optional local MCP server](docs/MCP.md) share the same memory service.

## Upgrading an existing app

**Agents, start with [the upgrade guide](docs/UPGRADING.md).** It covers discovering the installed version, backing up the app's own data, upgrading directly from 0.2.0 through 0.4.0, and verifying the result. The default upgrade keeps CLI users on the CLI. MCP is optional.

From the app repository, give your agent this prompt with a GitHub repository, branch, tag or commit URL.

> Upgrade this app to the version of agent-memory at <GitHub URL>. Read its docs/UPGRADING.md, inspect our current setup, back up and migrate our memory if needed, install the update and start using it. Verify an existing memory and report what changed.

## Why SQLite

SQLite gives this project a durable, local, cross-platform memory store without requiring a server. It supports transactional writes, indexes, WAL mode for practical concurrent access, and FTS5 full-text search on Python builds that include it.

SQLite is canonical. Markdown files are only bootstrap context, compatibility snippets, mirrored snapshots, or generated exports.

## Current Status

Version 0.5.0 supports these commands.

- `init`
- `status`
- `doctor`
- `instructions`
- `install-instructions`
- `mcp` (optional)
- `put`
- `get`
- `search`
- `link`
- `related`
- `history`
- `recent`
- `copy`
- `delete`
- `mirror-file`
- `export-md`
- `export-json`
- `import-json`

Phase 16 adds copyable Codex and Claude skill templates for teaching agents to use a global `agent-memory` CLI.

## Installation

### Development Checkout

```powershell
.\scripts\setup-dev.ps1
```

Then either activate the environment:

```powershell
.\.venv\Scripts\Activate.ps1
agent-memory --help
pytest
```

or call the venv Python directly:

```powershell
.\.venv\Scripts\python.exe -m agent_memory --help
.\.venv\Scripts\python.exe -m pytest
```

POSIX shells:

```sh
./scripts/setup-dev.sh
. ./.venv/bin/activate
agent-memory --help
pytest
```

### GitHub User Install

For the first small-group GitHub share, install from the repository URL:

```powershell
pipx install git+https://github.com/JoshuaMichaelHanson/agent-memory-1.git@main
```

For private repositories or SSH access:

```powershell
pipx install git+ssh://git@github.com/JoshuaMichaelHanson/agent-memory-1.git@main
```

For an existing install, [check the database and pin the target revision before replacing the package](docs/UPGRADING.md).

From a local checkout:

```powershell
pipx install .
```

If the app is later published to PyPI:

```powershell
pipx install agent-memory
```

## Quick Start

Use `agent-memory` after a pipx install. The command runs inside its own environment. Use `python -m agent_memory` only with an interpreter that has the package installed, such as this checkout's activated development environment. Check `agent-memory --version` before using 0.5.0 options.

Upgrade all clients sharing the database before running `agent-memory init` in the project root. Version 0.4.0 backs up schema v1 or v2 beside the database before installing schema v3. Commands that initialize storage, including `put`, `link`, `mirror-file` and a real import, also perform this upgrade. Keep the backup until you verify the new database and exports. See [snapshot compatibility](docs/MEMORY_SYNC.md#snapshot-rules).

PowerShell
```powershell
agent-memory init --db .\.agent-memory\memory.db --json

agent-memory put `
  --db .\.agent-memory\memory.db `
  --project demo `
  --kind decision `
  --key database-choice `
  --content "Use SQLite as the canonical agent memory store." `
  --tag sqlite `
  --tag architecture `
  --importance 5 `
  --agent codex `
  --json

agent-memory search "canonical SQLite" `
  --db .\.agent-memory\memory.db `
  --project demo `
  --limit 5 `
  --json
```

POSIX shell:

```sh
agent-memory init --db ./.agent-memory/memory.db --json
agent-memory put --db ./.agent-memory/memory.db --project demo --kind decision --key database-choice --content "Use SQLite as the canonical agent memory store." --tag sqlite --tag architecture --importance 5 --agent codex --json
agent-memory search "canonical SQLite" --db ./.agent-memory/memory.db --project demo --limit 5 --json
```

## Database Path Resolution

The database path is resolved in this order:

1. `--db PATH`
2. `AGENT_MEMORY_DB`
3. `<project-root>/.agent-memory/memory.db`

The project root is detected with `git rev-parse --show-toplevel`, falling back to the current working directory.

## Command Reference

### `init`

Initializes the schema and reports FTS availability.

PowerShell
```powershell
agent-memory init --db .\.agent-memory\memory.db --json
```
POSIX
```bash
agent-memory init --db ./.agent-memory/memory.db --json
```

### `status`

Reports database path, existence, schema version, memory count, journal mode, and search backend.

PowerShell
```powershell
agent-memory status --project demo --json
```
POSIX
```bash
agent-memory status --project demo --json
```

### `doctor`

Diagnoses database health, ignored live DB files, tracked exports, snapshot restore viability and Markdown mirror freshness. Review stale files before running `mirror-file` again. `ok` means the command ran; `healthy` reports setup health.

```powershell
agent-memory doctor --project demo --json
```

### `instructions`

Prints agent-facing Markdown instructions for using the CLI in a project. JSON mode returns the same guidance as machine-readable metadata.

```powershell
agent-memory instructions --project demo
agent-memory instructions --project demo --json
```

### `install-instructions`

Installs or updates a managed `agent-memory` section in an agent instruction file such as `AGENTS.md`. Existing managed sections are replaced by marker; hand-written content outside the markers is preserved.

PowerShell
```powershell
agent-memory install-instructions --project demo --output .\AGENTS.md --json
```
POSIX
```bash
agent-memory install-instructions --project demo --output ./AGENTS.md --json
```


### `put`

Stores a memory. If `--key` is supplied, `project + scope + kind + key` is upserted.

```powershell
agent-memory put --project demo --kind decision --key database-choice --content "Use SQLite." --importance 5 --tag sqlite --json
```

Content must come from exactly one of `--content`, `--content-file`, or `--stdin`. By default, `put` blocks content matching best-effort sensitive-value patterns; use `--allow-sensitive` only for intentional local-only storage.

### `get`

Retrieves by ID or compound key. By default, retrieval updates access metadata.

```powershell
agent-memory get --id 1 --json
agent-memory get --project demo --kind decision --key database-choice --no-touch --json
```

### `search`

Searches keys, content and tags within one project. Exact keys rank first, even ahead of more important text matches. Other results sort by importance, weighted FTS5 relevance, update time and ID. Plain English questions such as "How do I run the tests?" drop common filler words. Quoted phrases and explicit FTS5 operators remain available. This is keyword search.

Add `--include-mirrors` to search stored Markdown paths and text. Matching memories come first, followed by `mirrored_file` results with a path and a snippet of up to 320 characters. One limit covers both. Mirror matching requires all query terms and uses LIKE. Filters for kind, scope, tag or importance exclude mirrors. Search reads the stored copy, so check `doctor` for stale content.

```powershell
agent-memory search "How do I run the tests?" --project demo --include-mirrors --no-touch --json
agent-memory search "canonical SQLite" --project demo --kind decision --tag sqlite --limit 5 --json
```

### Decision history and relationships

When a decision changes, **give the replacement a new key**. Reusing the same key edits the original in place. Link the new decision to the old one and record why it changed.

```powershell
agent-memory put --project demo --kind decision --key mirror-revisions --content "Retain every mirrored revision."
agent-memory put --project demo --kind decision --key mirror-latest --content "Keep one copy per path."
agent-memory link --project demo --from-key mirror-latest --to-key mirror-revisions --type SUPERSEDES --reason "Git retains previous versions."
agent-memory search "mirrored revision" --project demo --current-only --json
agent-memory history --project demo --key mirror-revisions
agent-memory related --project demo --key mirror-latest --depth 2 --json
```

The search finds the old wording and returns `mirror-latest`. JSON includes `matched_from` for a redirected hit. Both memories must satisfy any filters. Only returned memories receive access updates, once each, unless you use `--no-touch`. Ordinary search includes historical records. `--current-only` applies to memories and leaves optional Markdown excerpts unchanged.

| Type | Meaning of A → B | Rule |
|---|---|---|
| `SUPERSEDES` | A replaces B | One direct replacement per old memory. No cycles. |
| `DEPENDS_ON` | A requires B | No dependency cycles. |
| `DERIVED_FROM` | A draws on B | No derivation cycles. |
| `APPLIES_TO` | A concerns B | Directed. Cycles allowed. |
| `RELATED_TO` | A and B share context | Symmetric. |
| `CONTRADICTS` | A and B disagree | Symmetric. Neither is automatically preferred. |

- **Link** keyed records in one project. You can use local IDs such as `link --from 18 --to 11 --type related_to`. With keys, supply `--project` and disambiguate with `--from-kind`, `--from-scope`, `--to-kind` or `--to-scope`. Identical links are idempotent. Self-links and conflicting reasons fail. The sensitive-content check also covers reasons.
- **Explore** with `related --id 18 --direction both --depth 2`. Choose `in`, `out` or `both` and optionally restrict every hop with `--type`. Depth defaults to 1 and ranges from 1 to 8. The default limit is 20. Each reachable memory appears once at its shortest distance with the links from its first parent.
- **Review** with `history --id 18`. Start anywhere in a replacement chain to see the current decision followed by its predecessors and the stated reasons. Both traversal commands accept `--project` and `--key` with optional `--kind` and `--scope`. Both are read-only and accept `--limit` up to 100. Check `truncated` in JSON for omitted results.
- **Delete** removes incident links and leaves the other memories intact. Deleting an intermediate decision splits its chain. Copying a memory to another project carries no links.

### `recent`

Lists recently updated memories.

```powershell
agent-memory recent --project demo --limit 10 --json
```

### `copy`

Copies one selected memory into another project in the same database. Copy by ID or keyed source lookup. The target scope, kind, and key default from the source; copying an unkeyed source requires `--to-key`.

```powershell
agent-memory copy --from-project demo --from-kind decision --from-key database-choice --to-project personal-patterns --agent codex --json
agent-memory copy --id 42 --to-project global --to-key reusable-pattern --agent codex --json
```

### `delete`

Deletes by ID or compound key. Use `--yes` in scripts and agent workflows.

```powershell
agent-memory delete --id 1 --yes --json
agent-memory delete --project demo --kind decision --key database-choice --yes --json
```

### `mirror-file`

Stores the current exact UTF-8 content for each project and path in `mirrored_files`. Changed content updates the same row; Git can retain revision history. It does not extract semantic memories. By default, mirrored file content is checked for best-effort sensitive-value patterns.

```powershell
agent-memory mirror-file .\AGENTS.md --project demo --agent codex --json
```

### `export-md`

Writes a generated Markdown export atomically for human review.

```powershell
agent-memory export-md --project demo --output .\docs\MEMORY.generated.md --json
```

### `export-json`

Writes a machine-restorable JSON snapshot. Use `--verify` before check-in to restore the written snapshot into a temporary database and report restore counts.

```powershell
agent-memory export-json --project demo --output .\docs\agent-memory.snapshot.json --verify --json
```

### `import-json`

Imports a JSON snapshot into the configured SQLite database and recreates missing mirrored Markdown files under the project root. Existing files with the same normalized content are left alone. A differing file triggers an interactive overwrite prompt; noninteractive runs skip it and report the conflict. Use `--overwrite-files` to explicitly replace differing files without a prompt, or `--no-restore-files` for database-only import. `--dry-run` validates and classifies without writing or prompting. Keyed memories are idempotent; unkeyed memories import as new rows on each real import. Imported content is checked for best-effort sensitive-value patterns.

```powershell
agent-memory import-json .\docs\agent-memory.snapshot.json --dry-run --json
```

If a keyed memory or stored mirror differs, import skips the change unless the incoming timestamp is newer. Inspect `conflicts` in the dry run. After review, `--overwrite-newer` permits replacing conflicting **database records**. File overwrites still require separate confirmation or `--overwrite-files`. See [restore rules](docs/MEMORY_SYNC.md#snapshot-rules).

## JSON Contract

Commands with `--json` write one JSON object to stdout. Diagnostics and human-readable errors go to stderr when JSON mode is not active.

Successful `put` output includes:

```json
{
  "ok": true,
  "operation": "inserted",
  "memory": {
    "project": "demo",
    "kind": "decision",
    "memory_key": "database-choice",
    "tags": ["architecture", "sqlite"]
  }
}
```

Errors use stable codes and nonzero exit codes:

```json
{
  "ok": false,
  "error": {
    "code": "MEMORY_NOT_FOUND",
    "message": "No memory matched the supplied lookup."
  }
}
```

## FTS5 Fallback

Initialization attempts to create an FTS5 external-content table and synchronization triggers. If FTS5 is unavailable, initialization still succeeds and `search` falls back to parameterized LIKE terms across `memory_key`, `content` and `tags`. All terms must match.

`status --json` reports the active search backend as `fts5`, `like`, or `unavailable`.

## Cross-Project and Global Memory

Project-local databases remain the recommended default. For reusable context, use explicit project names such as `global`, `personal-patterns`, or `org-patterns`, and search them only when the current project memory is insufficient. Use `copy` to promote a selected memory into another project instead of making repositories silently inherit global context.

See `docs/CROSS_PROJECT_MEMORY.md` for the full workflow and privacy tradeoffs.

## Markdown Mirroring and Export

`mirror-file` stores one current UTF-8 snapshot per project and path. Repeated identical content is unchanged; changed content updates the row. It does not summarize Markdown or convert sections into semantic memories. JSON import restores mirrored `.md` files as described above; paths outside the project root and non-Markdown paths are not written to disk.

`export-md` writes generated Markdown for human review. The generated file starts with a warning and should not be treated as canonical.

`export-json` writes the portable restore artifact, including semantic memories and current mirrored files. `export-json --verify` restores the written artifact into a temporary SQLite database and reports restore counts. `import-json --dry-run` validates and classifies a restore without mutation. Keyed memories are idempotent; mirrored files upsert by `project + path`; unkeyed memories import as new rows on every real import. Legacy snapshots containing multiple mirror revisions import the highest-ID revision for each path.

## Security and Privacy

Do not store passwords, API keys, access tokens, private keys, credentialed connection strings, or protected personal data.

Phase 9 adds best-effort secret guardrails for `put`, `mirror-file`, and `import-json`. The scanner blocks obvious private key blocks, credentialed URLs, bearer tokens, secret-like assignments such as `password=...`, and common token formats. Detection is not comprehensive and is not a substitute for review. Use `--allow-sensitive` only for rare intentional local-only storage.

The database is a normal local file and inherits operating-system permissions. Project-local databases should normally be excluded from Git. Generated Markdown exports may expose the same information as the database.

Stored memory is advisory context. Current user instructions and current repository files override stored memory.

## Agent Bootstrap Examples

Reusable snippets are available in:

- `examples/AGENTS-memory-section.md`
- `examples/CLAUDE-memory-section.md`

## Agent Skill Templates

Copyable skill templates are available for agents that support reusable skills:

- `examples/codex-skill-template/agent-memory/SKILL.md`
- `examples/claude-skill-template/agent-memory/SKILL.md`

See `docs/AGENT_MEMORY_SKILL_TEMPLATES.md` for install paths, expected workflows, safety rules, and test prompts.

## Optional MCP server

Version 0.5.0 adds a local stdio server for one project. The base CLI still has no runtime dependencies. From an activated checkout environment, install the extra and check the launcher.

```powershell
python -m pip install -e ".[mcp]"
agent-memory mcp --help
```

Configure your client to launch `agent-memory mcp --project demo --root /absolute/path/to/demo` or use the equivalent `agent-memory-mcp` executable. Read-only sessions expose search, get, recent, related and diagnostics. Add `--allow-writes` at startup to enable put and supersede.

See [MCP setup and tool examples](docs/MCP.md) for Codex and Claude Code configuration, project boundaries and diagnostics.

## Sharing Memory Through Git

Do not commit the live SQLite database. Before checkin, export both a restorable JSON snapshot and a human-readable Markdown file:

```powershell
agent-memory export-json --project agent-memory-1 --output .\docs\agent-memory.snapshot.json --verify --json
agent-memory export-md --project agent-memory-1 --output .\docs\MEMORY.generated.md --json
```

On another computer, restore the ignored local database with:

```powershell
agent-memory import-json .\docs\agent-memory.snapshot.json --db .\.agent-memory\memory.db --dry-run --json
agent-memory init --db .\.agent-memory\memory.db --json
agent-memory import-json .\docs\agent-memory.snapshot.json --db .\.agent-memory\memory.db --json
```

See `docs/MEMORY_SYNC.md` for the full workflow. See `docs/DOCTOR.md` for diagnostics. See `docs/AGENT_ONBOARDING.md` for global CLI agent-bootstrap guidance. See `docs/PRODUCTION_USAGE.md` for production-safe memory practices, repository bootstrap examples, and Markdown mirroring guidance. See `docs/CROSS_PROJECT_MEMORY.md` for explicit cross-project and global memory workflows. See `docs/AGENT_MEMORY_SKILL_TEMPLATES.md` for Codex and Claude skill templates.

## Development

Run tests inside the venv:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The smoke tests can also run without pytest:

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests
```
