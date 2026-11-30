#!/usr/bin/env python3
"""Record a Search Console reading in ``data/seo-baseline.json``.

The point of a script for this, rather than editing JSON by hand, is the ``previous`` block: moving
the old numbers aside is the step that turns a file into a trend, and it is exactly the step a person
under time pressure skips. Here it happens every time, in one place, with the date stamped.

    python3 scripts/seo_baseline.py --indexed 561 --crawled-not-indexed 121
    python3 scripts/seo_baseline.py --indexed 561 --crawled-not-indexed 121 --dry-run

Breakdown keys other than ``crawled_not_indexed`` may be updated with ``--redirect 185 --not-found 16``
etc., but they are optional — Search Console changes its buckets now and then, and a reading with only
the two headline numbers is still a reading.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASELINE = ROOT / "data" / "seo-baseline.json"

#: CLI flag → key in ``not_indexed_breakdown``. Only the two the project actually acts on are
#: required; the rest are here so a full reading can be recorded when someone has one.
BREAKDOWN_FLAGS = {
    "redirect": "page_with_redirect",
    "not_found": "not_found_404",
    "robots": "excluded_by_robots_txt",
    "soft_404": "soft_404",
    "other": "other",
}


def update(baseline: dict, *, indexed: int | None, crawled_not_indexed: int | None,
           breakdown: dict[str, int], measured_on: str) -> dict:
    """Return a new baseline dict; the input is not mutated (so a dry run cannot half-apply)."""
    out = json.loads(json.dumps(baseline))          # deep copy, keys are JSON-safe
    old = out.get("not_indexed_breakdown", {})

    # `previous` records what the *headline* number was, because that is the only figure whose
    # direction anyone reads. Keeping the whole old breakdown would suggest the buckets are stable
    # enough to compare, and they are not.
    out["previous"] = {
        "measured_on": out.get("measured_on"),
        "crawled_not_indexed": old.get("crawled_not_indexed"),
    }

    if indexed is not None:
        out["indexed"] = indexed

    merged = dict(old)
    merged.update(breakdown)
    if crawled_not_indexed is not None:
        merged["crawled_not_indexed"] = crawled_not_indexed
    out["not_indexed_breakdown"] = merged

    # The total is the sum of its parts, so it is computed rather than typed — a hand-entered total
    # that disagrees with the breakdown is a bug that survives for months.
    out["not_indexed"] = sum(v for v in merged.values() if isinstance(v, int))
    out["measured_on"] = measured_on
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--baseline", type=pathlib.Path, default=BASELINE)
    ap.add_argument("--indexed", type=int)
    ap.add_argument("--crawled-not-indexed", type=int, dest="crawled")
    for flag, _key in BREAKDOWN_FLAGS.items():
        ap.add_argument(f"--{flag.replace('_', '-')}", type=int, dest=flag)
    ap.add_argument("--measured-on", default=None, help="ISO date; defaults to today")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    if args.indexed is None and args.crawled is None:
        ap.error("give at least --indexed or --crawled-not-indexed; an empty reading overwrites nothing useful")

    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    breakdown = {key: getattr(args, flag) for flag, key in BREAKDOWN_FLAGS.items()
                 if getattr(args, flag) is not None}

    updated = update(
        baseline,
        indexed=args.indexed,
        crawled_not_indexed=args.crawled,
        breakdown=breakdown,
        measured_on=args.measured_on or dt.date.today().isoformat(),
    )

    before = baseline["not_indexed_breakdown"]["crawled_not_indexed"]
    after = updated["not_indexed_breakdown"]["crawled_not_indexed"]
    change = after - before
    print(f"crawled-not-indexed: {before} → {after} ({'+' if change > 0 else ''}{change})")
    print(f"not indexed total:   {baseline.get('not_indexed')} → {updated['not_indexed']}")
    print(f"measured_on:         {baseline.get('measured_on')} → {updated['measured_on']}")

    if args.dry_run:
        print("\n-- dry run, nothing written --")
        return 0

    args.baseline.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8", newline="\n")
    print(f"\nwrote {args.baseline}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
