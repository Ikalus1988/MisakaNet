# Evidence-level float guard — 2026-12-27

## Defect

`misakanet/evidence.py::normalize_evidence_level` had a numeric branch:

```python
if isinstance(value, (int, float)):
    candidate = f"E{int(value)}"
```

Two failure modes came from a single malformed lesson frontmatter value:

1. **Crash on non-finite floats.** `evidence_level: .nan` → `int(float('nan'))`
   raises `ValueError`; `.inf` → `OverflowError`. Any caller that fans a
   frontmatter value through this function — `scripts/update_lessons_json.py`,
   `scripts/sync_lessons_to_d1.py`, `misakanet-index.py`, `score_lessons.py` —
   would abort the whole index / data rebuild because of one bad lesson.
2. **Silent upgrade on fractional floats.** `evidence_level: 3.9` → `int(3.9)`
   == `3` → `E3`. That contradicts the module's own contract that anything
   malformed normalises to `E0`; a typo quietly promoted the trust rung.

## Fix

Numeric handling is now strict and total (never raises, never upgrades):

| input | result | why |
| --- | --- | --- |
| `bool` | `E0` | bools are ints in Python — rejected first, unchanged |
| `int` | `E{value}` | unchanged; unknown ints (e.g. `-1`, `7`) miss the `EVIDENCE_SEMANTICS` keys and fall to `E0` |
| `float`, finite & integral & `0 <= v <= 4` | `E{int(v)}` | e.g. `3.0 -> E3`, `0.0 -> E0` |
| `float`, anything else (`nan`, `inf`, `-inf`, `3.9`, `-0.5`, `4.0000001`) | `E0` | guarded before `int()` can raise or truncate |
| any other type | string path | `str(value).strip().upper()`, still gated by `EVIDENCE_SEMANTICS` |

`import math` was added for `math.isfinite`.

## Invariants

- **Total function.** `normalize_evidence_level` never raises for any input; a
  malformed value can no longer take down an index rebuild.
- **No accidental promotion.** Only exact, in-range integer-valued numerics map
  to `E1–E4`. `nan`, `inf` and fractional floats collapse to `E0`.
- **No silent truncation.** `3.9` is rejected, not floored to `E3`.
- **String path untouched.** `'E2'`, `' e4 '`, `'e2'` still normalise as before;
  unknown strings still degrade to `E0`.

## Thresholds

- Integer range gate: `0 <= value <= 4` (inclusive), matching the `E0–E4` scale.
- Integrality gate: `value.is_integer()` — the float must equal a whole number.
- Finiteness gate: `math.isfinite(value)` — excludes `nan`, `inf`, `-inf`.

## Rollback

This is a pure, local change to `normalize_evidence_level` (plus a new
guard-test function in `tests/test_evidence_levels.py`). To roll back, revert the
commit; there is no data migration and no change to on-disk formats, so reverting
simply restores the old (crashing / truncating) behaviour. No CHANGELOG entry is
made here — release-please owns `CHANGELOG.md`.
