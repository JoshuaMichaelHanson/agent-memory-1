<!-- GENERATED FILE. DO NOT EDIT DIRECTLY. -->
<!-- Source: .agent-memory/memory.db -->

# Agent Memory: agent-memory-1

Generated: 2026-12-29T22:22:13Z

## Architecture

### mcp-stdio-server

- ID: 23
- Importance: 5
- Scope: project
- Updated: 2026-12-29T00:55:31.132Z
- Tags: mcp, sqlite, stdio

Version 0.5.0 adds the mcp extra. Launch agent-memory-mcp or agent-memory mcp with a fixed --project and optional --root and --db. Default tools are memory_search, memory_get, memory_recent, memory_related and memory_doctor. Reads preserve access counters and skip diagnostic write probes. Only --allow-writes enables memory_put and memory_supersede. See docs/MCP.md for client setup and SDK integration tests.

### agent-onboarding-instructions

- ID: 13
- Importance: 5
- Scope: project
- Updated: 2026-12-29T00:55:30.921Z
- Tags: agents, cli, onboarding, phase-13

Use agent-memory instructions or its JSON form for onboarding. Use install-instructions for an idempotent managed section in AGENTS.md or another instruction file. The section points agents and users to CLI help and describes MCP retrieval when configured. Keep the CLI for full diagnostics and exports.

### cli-service-separation

- ID: 3
- Importance: 5
- Scope: project
- Updated: 2026-12-29T00:55:30.524Z
- Tags: cli, mcp, service

The CLI and optional MCP stdio adapter share MemoryService, validation, configuration and doctor checks. Keep SQL and memory behavior in the service layer. Import optional SDK dependencies only when starting MCP.

### memory-relationships

- ID: 22
- Importance: 5
- Scope: project
- Updated: 2026-12-26T21:33:00.123Z
- Tags: relationships, snapshot

Version 0.4.0 adds project-scoped links to SQLite schema v3 using compound keys. Preserve a decision by creating a distinct keyed replacement and linking new SUPERSEDES old with a reason. Use history to inspect predecessors, related for bounded traversal and search --current-only to resolve older terms to the latest record. Snapshots with links use v2 and require 0.4.0 or newer. Link-free exports retain snapshot v1.

### snapshot-mirrored-files

- ID: 11
- Importance: 5
- Scope: project
- Updated: 2026-12-26T03:03:59.087Z
- Tags: mirror-file, snapshot

Snapshots include memories and current mirrored files. Schema v2 keeps one row per project and path. Import collapses legacy mirrored revisions to the highest ID per path. Version 0.3.0 skips conflicting rows unless the incoming timestamp is newer or --overwrite-newer is specified. Skipped rows cannot restore files. --overwrite-files controls separate file consent.

### backup-restore-polish

- ID: 12
- Importance: 5
- Scope: project
- Updated: 2026-08-05T05:24:30.839Z
- Tags: phase-12, restore, snapshot

Phase 12 is complete. import-json supports --dry-run, snapshot validation reports all detected item-level problems before mutation, export-json supports --verify by restoring the written snapshot into a temporary SQLite database, and import validation warns when unkeyed memories are present because repeated real imports create new rows.

### search-retrieval

- ID: 20
- Importance: 4
- Scope: project
- Updated: 2026-12-26T03:03:59.444Z
- Tags: fts5, mirror, search

Version 0.3.0 searches keys, content and tags, prioritizes exact keys and simplifies common English questions. Init backs up legacy FTS indexes and rebuilds from stored rows without changing schema v2. Older indexes use LIKE until upgrade. Search --include-mirrors appends stored Markdown excerpts within the limit when there are no memory-specific filters. Doctor reports stale, missing, unreadable and unsafe Markdown mirrors.

## Command

### run-tests

- ID: 5
- Importance: 5
- Scope: project
- Updated: 2026-08-06T20:04:41.729Z
- Tags: pytest, venv, windows

Run the full test suite with .\.venv\Scripts\python.exe -m pytest from the repository root. The current Windows checkout reports a non-failing pytest cache warning.

## Constraint

### local-db-gitignore

- ID: 6
- Importance: 4
- Scope: project
- Updated: 2026-08-04T23:04:18.768Z
- Tags: gitignore, privacy, sqlite

Do not commit the live .agent-memory SQLite database files. Git ignores memory.db, memory.db-shm, memory.db-wal, and .agent-memory/*.tmp; share memory through tracked JSON and Markdown exports instead.

## Decision

### sqlite-canonical-store

- ID: 2
- Importance: 5
- Scope: project
- Updated: 2026-12-29T00:55:30.719Z
- Tags: architecture, relate, sqlite

Keep SQLite as the canonical store. Version 0.4.0 added relationships and 0.5.0 exposes the same database over optional MCP with no schema change. For 0.6.0 evaluate Relate only as a rebuildable optional graph with SQLite as the source of truth.

### mirror-latest-only

- ID: 18
- Importance: 5
- Scope: project
- Updated: 2026-09-14T21:24:32.960Z
- Tags: mirror

Since schema v2, mirror-file stores one current row per project and path and updates it on content changes. Migration backs up v1 then keeps the highest-ID row per path; legacy snapshots collapse to the highest-ID mirror. Since CLI version 0.2.0, import-json also recreates missing mirrored Markdown under the project root, prompts before overwriting differing files in interactive terminals, and skips conflicts in noninteractive runs unless --overwrite-files is supplied. Database-only import is available with --no-restore-files.

### mirror-revision-identity-v1

- ID: 21
- Importance: 2
- Scope: project
- Updated: 2026-12-26T21:32:59.880Z
- Tags: historical, mirror

Historical policy from schema v1, replaced in commit 4cc6166. Store multiple mirrored revisions using project, path and content hash for revision identity. Returning to earlier content could not reliably identify the latest version.

## Diagnostic

### doctor-command

- ID: 10
- Importance: 5
- Scope: project
- Updated: 2026-08-05T03:53:17.137Z
- Tags: diagnostics, doctor, phase-10

Phase 10 is complete. The CLI includes agent-memory doctor, which reports ok for command execution separately from healthy setup status. Doctor checks path resolution, parent write access, database existence, schema version, WAL mode, search backend, read-only inspection, live database ignore policy, tracked JSON and Markdown exports, and JSON snapshot restore into an ignored temporary database under tmp.

## Environment

### project-state

- ID: 1
- Importance: 4
- Scope: project
- Updated: 2026-08-06T20:04:41.740Z
- Tags: bootstrap, intellij, repo

Git is initialized for this checkout. IntelliJ MCP was used for early local development, and future agents should prefer current repository files plus SQLite memory over stale bootstrap notes.

## Note

### retrieval-baseline-v020

- ID: 19
- Importance: 3
- Scope: project
- Updated: 2026-12-26T02:48:04.124Z
- Tags: relate, retrieval

At d0eb781, get by compound key found all 18 records. FTS5 search using each literal key with limit 8 returned the intended record for 9 of 18 because the index covers content and tags. A query for mirrored revisions returned only the obsolete Phase 11 entry. In a temporary SQLite copy, following an explicit supersession link from that entry to the schema v2 decision resolved the query to the current rule. The Relate comparison was an evaluation only. No backend change was approved.

## Security

### secret-guardrails

- ID: 9
- Importance: 5
- Scope: project
- Updated: 2026-08-05T02:44:35.926Z
- Tags: phase-9, production-readiness, security

Phase 9 is complete. The service layer enforces best-effort secret guardrails for put, mirror-file, and import-json before database mutation. The CLI exposes an explicit allow-sensitive override for intentional local-only storage. Detection covers obvious private key blocks, credentialed URLs, bearer token headers, secret-like assignments, AWS access key IDs, and GitHub token shapes, but remains best-effort and does not replace review.

## Workflow

### app-upgrade-guide

- ID: 24
- Importance: 5
- Scope: project
- Updated: 2026-12-29T22:22:12.299Z
- Tags: cli, sqlite, upgrade

For an app upgrade from a GitHub URL use docs/UPGRADING.md at the selected commit. Detect each app's executable, project, schema and database. Back up SQLite with WAL data, preserve tracked exports, upgrade the correct environment, migrate existing schemas v1 or v2 with init, then verify existing records and refresh managed instructions. Keep CLI-only apps on CLI unless MCP is requested. Rehearsed direct upgrades from 0.2.0, 0.3.0 and 0.4.0 to 0.5.0 on sample data.

### github-first-checkin-cleanup

- ID: 17
- Importance: 5
- Scope: project
- Updated: 2026-08-06T20:04:41.734Z
- Tags: cleanup, github, release

Before the first GitHub share, keep dist artifacts out of Git, document GitHub-first pipx installs, remove machine-specific paths from tracked docs and memory exports, run pytest, run agent-memory doctor, and verify JSON snapshot restore.

### phase-16-agent-skill-templates

- ID: 16
- Importance: 5
- Scope: project
- Updated: 2026-08-05T19:20:17.305Z
- Tags: agents, phase-16, skills

Phase 16 added reusable Codex and Claude skill templates for agent-memory. Codex template lives at examples/codex-skill-template/agent-memory/SKILL.md with agents/openai.yaml metadata. Claude template lives at examples/claude-skill-template/agent-memory/SKILL.md. docs/AGENT_MEMORY_SKILL_TEMPLATES.md documents install paths, expected workflow, safety rules, and test prompts. Templates teach command discovery, status/restore/search, keyed memory writes, mirror-file, copy, doctor, export-json --verify, and export-md.

### phase-15-cross-project-memory

- ID: 15
- Importance: 5
- Scope: project
- Updated: 2026-08-05T13:41:26.224Z
- Tags: cross-project, global-memory, phase-15

Phase 15 added explicit cross-project/global memory sharing. The CLI now has agent-memory copy for copying one selected memory by ID or keyed source lookup into another project in the same database, requiring --to-key for unkeyed sources. docs/CROSS_PROJECT_MEMORY.md documents project-local DB default, reusable project names, global DB advanced mode, explicit search workflow, copy promotion, snapshot sharing, and privacy/context-bleed risks.

### phase-14-production-usage-guide

- ID: 14
- Importance: 5
- Scope: project
- Updated: 2026-08-05T09:41:53.330Z
- Tags: documentation, phase-14, production-usage

Phase 14 completed production usage guidance in docs/PRODUCTION_USAGE.md. The guide recommends global CLI plus project-local database, advisory-only memory, reviewed tracked exports, explicit Markdown mirroring, production-safe examples, review-before-checkin workflow, and a temporary Developer Only Testing section for local pipx wheel installs, Windows-to-macOS testing, Python version selection, and FTS5 verification.

### memory-sync-before-checkin

- ID: 7
- Importance: 5
- Scope: project
- Updated: 2026-08-04T23:04:18.926Z
- Tags: export, git, snapshot

Before checkin after memory changes, run export-json to docs/agent-memory.snapshot.json and export-md to docs/MEMORY.generated.md. The JSON snapshot recreates local SQLite memory on another computer; the Markdown export is for human review.

### production-readiness-roadmap

- ID: 8
- Importance: 4
- Scope: project
- Updated: 2026-12-26T03:03:59.624Z
- Tags: release, roadmap

Follow docs/BACKLOG.md for the release roadmap. As of 0.3.0 the wheel and source distribution were built and the installed console script was tested on Windows with Python 3.14. CI and cross-platform release validation remain open.

### bootstrap-docs-before-db

- ID: 4
- Importance: 4
- Scope: project
- Updated: 2026-08-04T23:04:18.453Z
- Tags: bootstrap, docs

Before the SQLite database is available, use WORKING_MEMORY.md and docs/BACKLOG.md as temporary durable context. After Phase 8 cutover, write durable memory to SQLite first and keep WORKING_MEMORY.md as legacy fallback only.

## Memory relationships

- `project/architecture/memory-relationships` RELATED_TO `project/architecture/search-retrieval` — Current-only search follows replacement links before limiting results.
- `project/architecture/memory-relationships` DEPENDS_ON `project/decision/sqlite-canonical-store` — SQLite foreign keys enforce project boundaries and remove links when a memory is deleted.
- `project/decision/mirror-latest-only` SUPERSEDES `project/decision/mirror-revision-identity-v1` — Git retains earlier versions. Keeping one row per path avoids ambiguity when a file returns to previous content.
