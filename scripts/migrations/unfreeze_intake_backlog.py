#!/usr/bin/env python3
"""RETIRED (2027-01-01, Stage 2 / D1 sole-source follow-up).

This helper was written on 2026-12-30 for a pre-Stage-2 world where `pending-review` was a
frozen-period waiting label and the intended unfreeze policy was to escalate anything older than
7 days to `needs-human-review`.

That policy is superseded:

* `pending-review` is now the **D1 review queue** consumed by `/lesson-review` in
  `.github/workflows/lesson-review.yml` (both `approve` and `review` auto-review decisions land
  there), and it is protected by `close_settled_intakes.NEVER_CLOSE`.
* Moving those issues to `needs-human-review` would recreate the queue nobody walks and take them
  out of the `/lesson-review` trigger surface.

The script therefore fails closed instead of applying the obsolete relabel. Use the read-only
`/lesson-review evaluate` flow (or `scripts/migrations/reclassify_review_band.py` for the
`needs-info` → `pending-review` repair) instead.

Exit code: 2 (retired; no GitHub calls, no writes).
"""
from __future__ import annotations

import argparse
import sys


MESSAGE = (
    "unfreeze_intake_backlog is RETIRED: pending-review is the Stage-2 D1 review queue consumed "
    "by /lesson-review (and is in close_settled_intakes.NEVER_CLOSE). Do not escalate it to "
    "needs-human-review; use /lesson-review evaluate or reclassify_review_band.py instead."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", help="ignored (retired)")
    parser.add_argument("--apply", action="store_true", help="ignored (retired)")
    parser.add_argument("--json", action="store_true", help="ignored (retired)")
    parser.add_argument("--limit", type=int, default=50, help="ignored (retired)")
    parser.add_argument("--now", help="ignored (retired)")
    parser.parse_args(argv)
    print(MESSAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
