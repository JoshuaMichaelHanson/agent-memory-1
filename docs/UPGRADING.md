# Upgrading an existing app to agent-memory 0.5.0

Use this guide when the user points you at the agent-memory GitHub repository and asks you to upgrade an app. Complete the applicable steps, including installation and a real lookup. Keep SQLite, the app's project name, database path and existing access mode. CLI-only apps can stay CLI-only.

**Keep the two repositories separate.** Read the tool's source in a separate checkout. Run memory commands from the application root. The tool's own `AGENTS.md`, database and `docs/agent-memory.snapshot.json` belong to the development project. Never copy them into the app.

## 1. Identify the target and current installation

- Resolve the supplied branch, tag or commit to a full Git SHA. For a bare repository URL use its default branch unless the user specified a release. Read `pyproject.toml` and this guide at that revision. Check the version matches the request. If the requested release is missing, report the mismatch instead of guessing a tag or applying a downgrade.
- Inspect the app's instructions, scripts, dependency pins, lockfiles and MCP client settings. Identify the executable each actually uses. On Windows run `Get-Command agent-memory -All`, on POSIX run `command -v agent-memory`. Check `pipx list` for a shared install or `python -m pip show agent-memory` in the app environment. A global CLI and an app interpreter can run different versions.
- Determine the project from app instructions or the app snapshot's `project`. Check explicit `--db`, then `AGENT_MEMORY_DB`, then the Git root's `.agent-memory/memory.db`. Resolve relative overrides from the actual launch directory. Use the app's executable in place of `agent-memory` and substitute all bracketed values below.

```sh
agent-memory --version
agent-memory status --project "<project>" --json
agent-memory recent --project "<project>" --db "<db>" --limit 3 --json
```

Include the app's explicit `--db` on the first status call if configured. Record the absolute database path, schema, total count and one known project record for comparison. The total can span multiple projects. A missing database, unexpected empty result or mismatched project warrants checking paths before initialization. If the CLI is absent, inspect the app's pins and snapshot and preserve any database before proceeding.

## 2. Make a recovery point

Pause writers and stop affected MCP processes. Save the previous package source, version, environment settings and any files you will change. Check for pending app edits. Keep backups private and outside Git. Verify the app ignores the database, its `-wal` and `-shm` files and migration backups such as `.agent-memory/*.bak`.

For an existing database, make a consistent SQLite backup including committed WAL data. For example, run this Python code with the absolute source path and a **new** backup path in a private directory. A copy of the main file alone can miss recent writes.

```python
from contextlib import closing
from pathlib import Path
import sqlite3

source = Path("<db>").resolve(strict=True)
backup = Path("<backup>").resolve()
backup.touch(exist_ok=False)
with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
    with closing(sqlite3.connect(backup)) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("Backup integrity check failed")
```

If the old CLI supports it, also export the project to a fresh private file for comparison. Preserve the app's original tracked exports.

```sh
agent-memory export-json --project "<project>" --db "<db>" --output "<before.json>" --verify --json
```

If backup fails, resolve it before modifying a live database. If only an app snapshot exists, preserve that file and use the snapshot route in step 4.

## 3. Install the selected code

Use Python 3.11+ and the app's existing installation method. Update all clients of the same database before migrating it. A pipx replacement affects other apps on that machine. If the upgrade is scoped to one app and the shared install must stay compatible with others, use an isolated environment and point that app's launchers to it.

For an existing shared pipx CLI, use the full commit identified in step 1. Preserve the existing authenticated transport for private repositories.

```sh
pipx install --force "git+https://github.com/JoshuaMichaelHanson/agent-memory-1.git@<sha>"
```

For an app-managed Python environment, update the source pin and regenerate the relevant lockfile using its package manager. For a plain pip install, use that environment's Python.

```sh
python -m pip install --upgrade "agent-memory @ git+https://github.com/JoshuaMichaelHanson/agent-memory-1.git@<sha>"
```

For an editable install, preserve local edits and use a persistent checkout at the target commit with `python -m pip install -e .`. For MCP, use [the MCP setup guide](MCP.md) at the same commit. For example, run `pipx install --force ".[mcp]"` from the pinned checkout instead of the base pipx command. Preserve existing extras. Only enable writes when explicitly authorized.

Return to the app root. Recheck the resolved executable, `agent-memory --version` and `status` using the original path. Confirm 0.5.0 and the same database before any write. An up-to-date installation still needs a database check in each app.

## 4. Choose one migration route

The observed schema determines the route. Direct upgrades do not require intermediate package installs.

| Existing state | Action |
| --- | --- |
| 0.2.0 or 0.3.0, schema v2 | Run `init` once. It saves a sibling `.schema-v2-*.bak`, installs the relationships table and rebuilds a legacy search index when FTS5 is available. |
| 0.4.0 or 0.5.0, schema v3 | No schema migration needed. Proceed to verification. If the requested package revision was already installed, skip reinstallation too. |
| Legacy schema v1 | Run `init` once. It backs up v1 and migrates through v2 to v3. Only the highest-ID mirror per project and path survives. Retain the backup for earlier revisions. |
| Missing database with a known app snapshot | Verify the snapshot project and follow the restore commands below. |
| Unknown schema, uninitialized existing file or missing expected data | Stop before writes and investigate. Never replace an unexplained database with an empty one. |

For a schema migration run this against the verified absolute path. A normal write can trigger migration too, so run this before resuming work.

```sh
agent-memory init --db "<db>" --json
```

For a missing database only, preview the **app's** snapshot. Check the project, validation, counts and conflicts before running the second command. Database-only restore preserves the working tree. Use the app's normal restore procedure for intentional file recovery.

```sh
agent-memory import-json "<app-snapshot>" --db "<db>" --no-restore-files --dry-run --json
agent-memory import-json "<app-snapshot>" --db "<db>" --no-restore-files --json
```

Do not reimport a snapshot over a healthy live database as part of a package upgrade. If no database or snapshot can be found, establish whether this is actually a new setup before using the README quick start.

## 5. Verify and resume the app workflow

```sh
agent-memory status --project "<project>" --db "<db>" --json
agent-memory doctor --project "<project>" --db "<db>" --json
agent-memory search "<known term>" --project "<project>" --db "<db>" --no-touch --json
agent-memory export-json --project "<project>" --db "<db>" --output "<after.json>" --verify --json
```

- Confirm schema v3, the original path, expected counts and a familiar record. Compare exported keys, content, mirrors and links with the baseline. For a restored snapshot compare project records by key and content because local IDs may change. Investigate doctor failures or unexpected differences before resuming writes.
- Refresh existing managed blocks with `agent-memory install-instructions --project "<project>" --output AGENTS.md --json` or the app's actual instruction file. Review the diff and preserve custom guidance, paths and launchers. For handwritten instructions, adjust only obsolete commands. Follow the app's mirroring and export policy. [Snapshot v2](MEMORY_SYNC.md#snapshot-rules) includes links and needs 0.4.0 or newer. Link-free exports remain v1.
- Restart affected clients. For MCP verify the configured project and database with `memory_doctor`, then retrieve the known record. Use the upgraded CLI or MCP tools for ongoing work. Report old and new versions, commit, schema, backup location, validation, changed files and any unresolved warnings. Avoid printing private memory contents.

**Rollback.** If verification fails, keep writers stopped. Retain the failed database and its WAL/SHM files together for diagnosis. Restore the verified backup at a clean path with no stale sidecars, restore the previous package and app configuration, and repeat the original status and lookup checks. If writes resumed, reconcile newer data before any replacement. An older CLI alone cannot undo a schema migration.
