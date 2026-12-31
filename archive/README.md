# Archive

Retired material whose only reason to stay in the tree is a **live citation from a test or data file**.
Nothing here is indexed: the search engine reads the D1 corpus, not this directory, so a file here can
never surface in a search result. Git history is the archive for everything else.

The bar for a file in this directory is: **name the consumer** — a test, a data file, or a live decision
record. "We might want it later" is what git history is for, and this directory is not a diary.

## Contents (the complete list)

- `dead/scripts/batch_lesson_upgrade.py` — `data/query-aliases.json` cites it as `alias_evidence`
  for the `合并冲突` alias; `tests/test_query_aliases.py` checks that citation remains tracked.
- `_merged/pip-install-failure-fix.md` — cited as `alias_evidence` for the `venv` alias in
  `data/query-aliases.json`.

`tests/test_archive_has_live_consumer.py` enforces that every file here other than this README is
named by a live consumer in `data/` or `tests/` (a dated maintainer note does not count).

## What was removed, and why

- **2026-11-14**: `conversation-dumps/` (17 files) and `hook-raw/` (6) — raw Chinese conversation
  transcripts with a standing TODO and no consumer; whatever was generalizable became a lesson.
- **2027-01-01**: the retired Hub prototype (`hub/`), skill-harvest import (`skills/`), pre-`docs/`
  wiki (`wiki/`), the old lessons-review checklist, unreferenced dead scripts and uncited merged
  lessons — none had a live consumer under the bar above. Git history still has every file, and
  old review documents/changelog entries remain historical records, not consumers.
