# Agent Instructions

**Upgrading agent-memory in another application?** Follow [docs/UPGRADING.md](docs/UPGRADING.md) at the requested GitHub revision. Run the app checks in the target repository using its project name, database and instructions. The workflow below applies only to development of agent-memory itself. Never import this repository's project snapshot into a consuming application.

This project dogfoods the Python CLI named `agent-memory`.

Persistent project memory is stored in the local SQLite database:

- `.agent-memory/memory.db`

The live database is ignored by Git. Portable memory handoff uses tracked exports:

- `docs/agent-memory.snapshot.json` for machine restore
- `docs/MEMORY.generated.md` for human review
- `docs/MEMORY_SYNC.md` for export and restore commands

For this checkout, use the project interpreter for the commands below. Replace `python` with `.\.venv\Scripts\python.exe` in PowerShell or `./.venv/bin/python` on POSIX when the venv is inactive. If the venv is missing, see `docs/DEVELOPMENT_ENVIRONMENT.md`. A pipx installation exposes `agent-memory` as a separate command and may run a different version.

Before starting work:

1. Run `python -m agent_memory status --project agent-memory-1 --json`.
2. If the database is missing and `docs/agent-memory.snapshot.json` exists, run `python -m agent_memory import-json .\docs\agent-memory.snapshot.json --db .\.agent-memory\memory.db --json`.
3. Search memory for the current task with `python -m agent_memory search "<task topic>" --project agent-memory-1 --limit 8 --json`.
4. Read `docs/BACKLOG.md` for the next incomplete task.
5. Use `codex-sqlite-agent-memory-implementation-spec.md` as the source of truth for product behavior.
6. Use `WORKING_MEMORY.md` only as legacy bootstrap context when the database or snapshot is unavailable.

After meaningful work:

1. Store durable facts with stable keys using `python -m agent_memory put --project agent-memory-1 ... --json`.
2. Update `docs/BACKLOG.md` task statuses.
3. Export memory before checkin:
   - `python -m agent_memory export-json --project agent-memory-1 --output .\docs\agent-memory.snapshot.json --verify --json`
   - `python -m agent_memory export-md --project agent-memory-1 --output .\docs\MEMORY.generated.md --json`
4. Review tracked exports before committing.

Current user instructions and current repository files override stored memory. Do not store secrets, credentials, tokens, private keys, or protected personal data in docs or memory.
