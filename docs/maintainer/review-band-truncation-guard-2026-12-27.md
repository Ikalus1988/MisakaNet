# Review-band reader: a capped read must fail closed, not green (2026-12-27)

`scripts/audit_review_band.py` reports one number: how many open **old-form** intakes (the
2026-09/10 form, which had no `## Root Cause` field) are labelled but were never asked for a cause.
It is meant to **fail** (`exit 1`) on a non-zero value and `exit 2` when the queue cannot be read at
all (`#3759`).

## The gap this closes

`open_intakes()` read the open `mcp-intake` issues with a hard-coded `--limit 1000` and no
truncation check. `gh issue list` returns issues **newest-first**, so when the open backlog exceeds
1000 rows the **oldest** slice — precisely the 2026-09/10 band this audit exists to check — falls off
the end of the read. The band then looks empty (`old == []`, `missing == []`) and the script prints
green and `return 0`. That is the same failure the file's own docstring names: *"a green run from a
broken query is the failure this whole file is about."* It guarded the 0-row case but not the
"1000 rows, not all of them" case.

The backlog is not hypothetical: `close_settled_intakes.py` measured ~1094 intakes opened in a single
month (November), so crossing 1000 open is a matter of time — and the gate would go permanently green
exactly when the band most needs auditing.

## The fix

- `open_intakes(limit=DEFAULT_LIMIT)` requests `limit + 1` rows, so "more than the budget" is
  observable: `len(rows) > limit` ⇒ `TruncatedRead(limit, seen)`. An exact-`limit` backlog is a
  complete read (we asked for one more and did not get it).
- `main()` catches `TruncatedRead` and returns **2** (same as the empty-read case) with a message
  telling the operator to raise `--limit`. The previously-parsed-but-unused `--limit` is now wired to
  the reader.
- No behaviour change for a read that fits in the budget; only the truncation path is new.

Regression coverage in `tests/test_audit_review_band.py`: `TruncatedRead` on `limit + 1` rows, no
raise at exactly `limit` rows, and `main()` returning 2 when the reader signals truncation.
