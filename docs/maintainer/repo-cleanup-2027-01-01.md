# Repo diary cleanup + release-please observation (2027-01-01)

## Removed (recoverable from git history)

Per `archive/README.md`'s own bar — a helper/record stays only when a tracked test or data file
names it — removed 34 archived files and the internal growth report:

- `docs/growth/weekly-report-2026-08-07.md` (0 references; superseded by
  `docs/maintainer/growth-funnel.md`)
- `archive/skills/browser-harness.SKILL.md` (retired skill-harvest import, 0 references)
- `archive/wiki/*` (pre-`docs/` wiki, 0 live references)
- `archive/hub/orchestrator/dedup_engine.py` (retired Hub prototype, 0 live references)
- `archive/lessons-review-checklist.md` (retired process record, 0 references)
- unreferenced `archive/dead/*` scripts and `archive/_merged/*` lessons not cited by
  `data/query-aliases.json` / tests / data inventory

Kept exactly two cited files:
- `archive/dead/scripts/batch_lesson_upgrade.py` — cited by `data/query-aliases.json`
- `archive/_merged/pip-install-failure-fix.md` — cited by `data/query-aliases.json`

Updated `archive/README.md`, `data/README.md` (removed dead-path claims), `pyproject.toml` and the
test comments about `archive/`/retired `_fix.py`, and added `tests/test_archive_has_live_consumer.py`
(restricted to live `data/` + `tests/` references) to keep the bar enforced.

## Docs and scripts cleanup (same PR)

Deleted docs that were only historical or one-off material (recoverable from git history):

- `docs/openclaw-pr/`, `docs/e2b-pr/`, `docs/plans/` (including `zsxh-next-steps.md`),
  `docs/prd/`, `docs/roadmap/`, `docs/baseline/`, `docs/reports/`, `docs/journey-reports/`,
  `docs/archive/`
- root docs with no live consumer: `docs/bm25_weight_tuning.md`,
  `docs/fanuc-knowledge-card-2026-07.md`, `docs/verified-semantics.md`,
  `docs/mcp-eval-20260903.md`, `docs/smoke-test-report.md`, `docs/frontend-status.md`,
  `docs/provenance.md`

Kept current contract docs, reviews, field reports, external pilots and gates. Updated live
references in `JOIN.md`, `ROADMAP.md`, `workers/d1/schema.sql`, `scripts/sync_lesson_count.py`,
`docs/ring0-founder-track.md`, `.gitignore`, and the history-prefix allowlists in tests.

Deleted 7 scripts with no live callers (`add-provenance.ps1`, `setup-dev.sh`,
`find_duplicate_lessons.py`, `report_preview.py`, `track_adoption.py`,
`check_downstream_prs.py`, `dco_label_backfill.py`, plus its unit test). Moved standalone tools into
buckets and updated every workflow/test/doc path:

- `scripts/ci/` — `audit_dependencies.py`, `check_design_convergence.py`,
  `check_doc_freshness.py`, `check_docs_data_copy.py`, `check_external_asset_integrity.py`,
  `check_field_reports.py`, `check_live_redirects.py`, `check_page_scripts.py`,
  `check_workflow_scripts.py`, `verify_question_population.py`, `verify_task.py`,
  `hygiene_check.sh`, `push_preflight.py`, `probe_mcp_body.py`, `workers_builds_watch.py`,
  `verify-glama-listing.py`, `cindy_a_layer_boundary.py`
- `scripts/benchmarks/` — 14 benchmark scripts plus `lesson_reuse_bench.py`,
  `intake_benchmark.py`, `gen_intake_benchmark.py`, `evidence_distribution.py`,
  `sample_report.py`, `growth_funnel_snapshot.py`, `backlog_triage_report.py`,
  `update_readme_benchmark.py`
- `scripts/migrations/` — 8 migration scripts plus `auto_fix_lessons.py`,
  `update_contributor_points.py`, `update_install_checksums.py`, `reconcile_bounty_backlog.py`,
  `reconcile_bug_backlog.py`

`scripts/README.md` documents the bucket rules. Root scripts are live entry points and modules
imported by tests/workflows; nested scripts resolve the repo root one level further up and put
`scripts/` on `sys.path` for sibling helpers.

## Release-please observation + narrow fix

The root release line (`release-please-config.json` package `"."`) counts every feat/fix commit in
the repo except excluded prefixes, so plugin-only commits bumped `3.x` / PyPI / npm and emitted
release notes for surfaces that did not change in the published artifact. Examples measured from
git:
- 3.69.1, 3.70.0, 3.70.1, 3.70.2 — cindy-plugin commits only/dominated
- 3.72.0 — the #7587 benchmark commit (`scripts/`, `docs/`, `tests/`, `tasks/`; no `misakanet/`
  package code)

Added `.cindy-plugin` and `.cindy-plugin-community` to the root package's `exclude-paths` (with
regression tests) so pure plugin-only commits no longer bump the root release. Note the limitation:
release-please `exclude-paths` is a directory-prefix matcher, so plugin commits that also touch
`docs/integrations`, `tests/`, or `workers/misakanet-cindy-plugin.test.mjs` still count. Fully
decoupling root releases from repo-wide changes (or plugin commits that only touch plugin + tests +
docs) is a product decision: either accept `3.x` as repo-wide, or narrow root releases to shipped
payload paths / separate plugin release events.
