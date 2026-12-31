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
