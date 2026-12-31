# `scripts/` layout

The repository root is the only stable import namespace. Scripts live in one of these buckets:

| Path | What belongs here | How it is invoked |
|---|---|---|
| `scripts/` (root) | Live entry points and modules imported by tests, workers, or other scripts (`search_knowledge.py`, `mcp_server.py`, `lesson_gate.py`, build/sync/publish commands, shared helpers) | `python3 scripts/<name>.py`, workflows, tests |
| `scripts/ci/` | Standalone CI, audit, and verification gates | workflows / `pytest` |
| `scripts/benchmarks/` | Measurement, benchmark, and report-generation tools | manual runs / benchmark tests |
| `scripts/migrations/` | One-off or periodic data migrations and maintenance jobs | manual runs / cron where wired |

Rules for adding or moving a script:

1. If CI or a workflow calls it directly, put it under `scripts/ci/` unless it is a core runtime
   module. Update every workflow, test, and doc path in the same commit.
2. Scripts nested one level under `scripts/<bucket>/` resolve the repository root with
   `Path(__file__).resolve().parent.parent.parent` (or `parents[2]`), and put `scripts/` on
   `sys.path` when importing root-level sibling helpers.
3. Do not leave a script with zero references in tests, workflows, or data. Delete it; git history
   is the archive (no `scripts/archive/` tombstone directory).
4. Prefer updating existing tests to the new path over keeping duplicate shims.
