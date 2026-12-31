# LessonReuseBench harness implementation (2027-01-01, #2221)

## What changed

- `scripts/lesson_reuse_bench.py` is no longer a stub:
  - no `from agents import YourAgent`; the integration point is `--agent-cmd '<command>'`;
  - reads the real 10 files in `tasks/reuse/`, groups them by `pair` into 5 A/B pairs
    (`anti-crawl`, `db-lock`, `dco`, `fanuc-payload`, `secret-scan`), and validates required fields;
  - runs Task A and Task B in fresh temp workspaces per arm, passing the task prompt on stdin and
    `LESSON_REUSE_*` environment variables;
  - scores exactly the documented five dimensions at 40/20/15/15/10:
    - `task_b_pass` from `validation.command` exit code (argv list or shell string);
    - `correct_lesson_retrieved` from a real logged `misakanet_search` / `search_knowledge` call
      (`--search` calls the hosted MCP tool and appends to the JSONL search log);
    - `avoided_known_bad_path` from optional `validation.avoided_bad_path_command`;
    - `generated_reusable_lesson` from a schema-valid Task A lesson file;
    - `ci_pr_compliance` from optional `validation.compliance_command`;
  - `--compare` runs with-lessons and without-lessons arms and reports
    `delta_vs_no_lesson`; writes `benchmark_results.json` (or `--output`).
- `tasks/reuse/*-b.json` now carry executable `validation.command` checks; on an empty
  workspace they fail, which is why a no-op adapter scores all zeros.
- Public pages updated: `docs/lesson-reuse-benchmark.md` (adapter contract + 5 real pairs),
  `docs/benchmark-challenge.md` (stub notice and fabricated validation bullets removed),
  `docs/articles/can-agents-learn-from-failures.md` (status updated, retraction table kept).
- `tests/test_reuse_benchmark_status.py` rewritten for the implemented state;
  `tests/test_lesson_reuse_bench.py` added.

## Acceptance evidence (run 2027-01-01 CST)

- `python3 scripts/lesson_reuse_bench.py --dry-run --tasks tasks/reuse/` → exit 0, prints
  `5 pairs loaded` with each pair and both source filenames.
- `python3 scripts/lesson_reuse_bench.py --agent-cmd '<python -c pass>' --tasks tasks/reuse/
  --compare --output ...` → exit 0, report has 5 pairs, `task_b_pass=false` on all,
  `total_score=0.0`, `delta_vs_no_lesson=0.0`.
- `pytest tests/test_lesson_reuse_bench.py tests/test_reuse_benchmark_status.py -q` → 10 passed;
  the validation-toggle test flips `task_b_pass` True→False when the task's validation command
  is changed from exit 0 to exit 1.
- `ruff check` + `ruff format --check` clean on changed Python.
- No concrete agent has been scored; public surfaces say so.
