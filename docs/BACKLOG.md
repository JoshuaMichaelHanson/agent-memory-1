# Backlog

Use this file to track release work. SQLite remains the authoritative memory store.

## Phase 0: Bootstrap Project Control

- [x] Initialize Git repository.
- [x] Add generic `.gitignore`.
- [x] Add `.agent-memory` database ignores.
- [x] Add `AGENTS.md` bootstrap instructions.
- [x] Add implementation planning docs.
- [x] Add temporary `WORKING_MEMORY.md`.

## Phase 1: Packaging and CLI Skeleton

- [x] Create `pyproject.toml` with Python 3.11+ metadata and `agent-memory` console script.
- [x] Create `src/agent_memory/__init__.py`.
- [x] Create `src/agent_memory/__main__.py`.
- [x] Create initial `src/agent_memory/cli.py` using `argparse`.
- [x] Add a top-level `README.md` skeleton.
- [x] Add a minimal CLI smoke test.
- [x] Verify `python -m agent_memory --help`.
- [x] Add venv-based development setup documentation and scripts.

## Phase 2: Configuration and Database Initialization

- [x] Implement `src/agent_memory/config.py`.
- [x] Resolve DB path in this order: `--db`, `AGENT_MEMORY_DB`, project-local default.
- [x] Detect Git root with `git rev-parse --show-toplevel`, falling back to current directory.
- [x] Implement `src/agent_memory/database.py`.
- [x] Add `src/agent_memory/schema.sql`.
- [x] Apply WAL, busy timeout, foreign keys, and synchronous NORMAL on writable connections.
- [x] Detect FTS5 availability without failing initialization if unavailable.
- [x] Implement `init`.
- [x] Implement `status`.
- [x] Add database initialization and status tests.

## Phase 3: Models, Validation, and Put

- [x] Implement `Memory` dataclass.
- [x] Implement `MemoryInput` dataclass.
- [x] Add dictionary serialization helpers.
- [x] Implement tag normalization and serialization.
- [x] Implement content normalization for hashing.
- [x] Implement service exceptions and stable error codes.
- [x] Implement `MemoryService.put`.
- [x] Implement `put` CLI command.
- [x] Validate exactly one content source: `--content`, `--content-file`, or `--stdin`.
- [x] Add keyed insert, keyed update, unchanged, unkeyed insert, tag, hash, and validation tests.

## Phase 4: Get and Recent

- [x] Implement `MemoryService.get_by_id`.
- [x] Implement `MemoryService.get_by_key`.
- [x] Implement touch behavior for retrieval.
- [x] Implement `MemoryService.recent`.
- [x] Implement `get` CLI command.
- [x] Implement `recent` CLI command.
- [x] Add retrieval, touch, no-touch, missing, and recent ordering tests.

## Phase 5: Search

- [x] Create FTS5 virtual table and triggers when FTS5 is available.
- [x] Implement FTS search with `MATCH` and deterministic ordering.
- [x] Implement safe retry for malformed FTS queries.
- [x] Implement parameterized `LIKE` fallback.
- [x] Implement project, scope, kind, tag, minimum importance, and limit filters.
- [x] Implement `search` CLI command.
- [x] Add search tests for content, tags, filters, ordering, fallback, malformed syntax, and Unicode.

## Phase 6: Delete, Mirror, and Export

- [x] Implement delete by ID.
- [x] Implement delete by compound key.
- [x] Implement interactive confirmation and `--yes`.
- [x] Implement `mirror_file`.
- [x] Implement `export_markdown`.
- [x] Write Markdown output atomically.
- [x] Implement `delete`, `mirror-file`, and `export-md` CLI commands.
- [x] Add delete, mirror, and export tests.

## Phase 7: Documentation and Final Readiness

- [x] Expand README with installation, quick start, command reference, JSON examples, path resolution, FTS fallback, security cautions, and MCP migration design.
- [x] Add `examples/AGENTS-memory-section.md`.
- [x] Add `examples/CLAUDE-memory-section.md`.
- [x] Run full `pytest`.
- [x] Run acceptance commands from the implementation spec.
- [x] Write final implementation report.

## Phase 8: Self-Hosting Memory Cutover

- [x] Initialize `.agent-memory/memory.db`.
- [x] Insert project state memory with key `project-state`.
- [x] Insert architecture decision with key `sqlite-canonical-store`.
- [x] Insert workflow memory with key `bootstrap-docs-before-db`.
- [x] Insert command memory with key `run-tests`.
- [x] Search inserted memories to verify retrieval.
- [x] Update `AGENTS.md` to prefer `agent-memory search` before reading `WORKING_MEMORY.md`.
- [x] Keep `WORKING_MEMORY.md` only as a legacy bootstrap note or generated export companion.
- [x] Document JSON snapshot export before checkin and restore on another computer.
## Phase 9: Secret Guardrails

- [x] Detect obvious secrets in `put`, `mirror-file`, and `import-json`.
- [x] Block sensitive content by default with a clear validation error.
- [x] Add an explicit override such as `--allow-sensitive`.
- [x] Add service and CLI tests for secret guardrails.
- [x] Update security documentation.

## Phase 10: Doctor Command

- [x] Add `agent-memory doctor --json`.
- [x] Check database path, existence, schema version, WAL, FTS, read/write health, ignored live DB files, and tracked export presence.
- [x] Report warnings separately from failures.
- [x] Add healthy and unhealthy doctor tests.

## Phase 11: Complete Snapshot Coverage

- [x] Include `mirrored_files` in `export-json`.
- [x] Restore mirrored files in `import-json`.
- [x] Keep mirrored-file import idempotent by `project + path`.
- [x] Update snapshot documentation and tests.

## Phase 12: Backup and Restore Polish

- [x] Add `import-json --dry-run`.
- [x] Add snapshot validation that reports detected problems before mutation.
- [x] Add export verification through temporary restore.
- [x] Warn or document repeated imports of unkeyed memories.

## Phase 13: Agent Onboarding Instructions

- [x] Add `agent-memory instructions` for concise agent-facing CLI workflow guidance.
- [x] Add `agent-memory instructions --json` for machine-readable instruction metadata.
- [x] Add an idempotent command to install or update an agent-memory section in `AGENTS.md` or another output file.
- [x] Document how global CLI installs bootstrap local project agents that do not already know about `agent-memory`.
- [x] Add CLI and instruction tests for instruction output and idempotent section updates.

## Phase 14: Production Usage Guide

- [x] Document production-safe memory practices.
- [x] Document what to store and what not to store.
- [x] Document memory as advisory context, not executable authority.
- [x] Provide production repository bootstrap examples.
- [x] Document explicit `.md` mirroring workflow and when SQLite should replace generated memory Markdown.

## Phase 15: Cross-Project and Global Memory Sharing

- [x] Document project-local DB as the default and global DB as an explicit advanced mode.
- [x] Define conventions for reusable memory projects such as `global`, `personal-patterns`, or `org-patterns`.
- [x] Add or scope search guidance for checking both project-local and reusable memory contexts.
- [x] Add `copy` workflow for moving useful decisions across projects; defer filtered export/import until real use shows it is needed.
- [x] Document privacy and context-bleed risks for global memory.

## Phase 16: Codex and Claude Skill Templates

- [x] Create a Codex skill template that teaches agents to use the global `agent-memory` CLI.
- [x] Create a Claude skill/template equivalent for the same CLI workflow.
- [x] Include install, discovery, search-before-work, write-memory, mirror-file, and export-before-checkin guidance.
- [x] Include safety rules for secrets, advisory-only memory, and user/repo instruction precedence.
- [x] Add examples showing how a developer can reuse the templates across projects.

## Phase 17: Schema Migration Framework

- [x] Use real mirror-file usage to justify schema version `2`.
- [x] Add a version 1 to 2 migration before changing the schema.
- [x] Add backup-before-migrate guidance.
- [x] Add fresh-init and old-schema upgrade tests.

## Phase 18: CI and Release Validation

- [ ] Add CI when the project is closer to being shared or hosted on GitHub.
- [ ] Validate Windows, Linux, macOS, and supported Python versions.
- [x] Build wheel/sdist and smoke-test the installed console script for 0.3.0 on Windows with Python 3.14.
- [ ] Add publishing/package checks if distribution becomes a goal.

## Version 0.2.0: Mirrored Markdown Restore

- [x] Bump package and CLI version to `0.2.0`.
- [x] Create missing mirrored Markdown files during CLI JSON import.
- [x] Prompt before overwriting differing files; skip conflicts in noninteractive runs.
- [x] Add explicit unattended overwrite and database-only options.
- [x] Keep dry-run and snapshot verification free of file writes.
- [x] Reject unsafe restore paths and test restore behavior.

## Version 0.2.0 retrieval review

- [x] Compare SQLite project memory with Relate and test retrieval of current decisions. See `retrieval-baseline-v020` in the memory export.

## Version 0.3.0 — Retrieval and freshness

- [x] Search stable keys with FTS5 and LIKE, prioritizing exact keys within the requested filters.
- [x] Rebuild the legacy index from existing rows on initialization and preserve read-only access before upgrade.
- [x] Handle common English questions and add optional Markdown excerpts with `search --include-mirrors`.
- [x] Warn about stale, missing, unreadable and unsafe Markdown mirrors in `doctor`.
- [x] Detect conflicting snapshot imports in preview and real runs. Preserve newer local data by default.
- [x] Clarify pipx and checkout commands and cover the retrieval review examples with regression tests.

## Version 0.4.0 — Memory relationships

- [x] Add a project-scoped SQLite links table with a backed-up migration, stable portable identities and snapshot round-trip tests.
- [x] Support `SUPERSEDES`, `DEPENDS_ON`, `RELATED_TO`, `CONTRADICTS`, `DERIVED_FROM` and `APPLIES_TO`. Define direction, deletion and cycle handling.
- [x] Expose `link`, `related --depth`, `history` and `search --current-only` through MemoryService and the CLI. Bound recursive traversal and deduplicate results.
- [x] Preserve prior decisions. Test that old terminology can lead to the current decision while history still shows what changed and why.

## Version 0.5.0 — Optional MCP server

- [x] Add an optional MCP dependency and a local stdio entry point. Keep the base CLI dependency-free.
- [x] Wrap MemoryService for search, get, put, recent, related, supersede and doctor. Reuse database resolution, validation, sensitive-content checks and structured errors.
- [x] Document Codex and Claude configuration, project boundaries, read-only operation and explicit write access.
- [x] Test tool discovery, CLI parity, access restrictions and operation without the MCP extra installed.
- [x] Document agent-led upgrades from a GitHub revision and rehearse direct upgrades from 0.2.0, 0.3.0 and 0.4.0. See [the upgrade guide](UPGRADING.md).

## Version 0.6.0 — Optional Relate evaluation

- [ ] Select representative dependency and impact questions. Measure SQLite retrieval quality, latency and setup cost first.
- [ ] Prototype an optional Relate extra with `graph build` for a disposable, project-scoped graph derived from SQLite. Keep writes in MemoryService.
- [ ] Evaluate `graph related` and `graph impact` against the same questions. Include only explicitly selected code and project data.
- [ ] Test rebuilds, stale graph detection and operation without Relate. Document results before deciding whether to ship the integration.
