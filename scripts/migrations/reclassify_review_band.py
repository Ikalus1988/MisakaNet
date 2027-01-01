#!/usr/bin/env python3
"""Repair open intake issues mislabeled `needs-info` by the auto-review `review` fall-through.

Measured 2027-01-01: 167 open complete reports in the 40-75 review band carried `needs-info` and
were waiting for the 14-day closure clock, even though they were complete enough to belong to the
D1 review queue (`pending-review`, consumed by `/lesson-review`).

The script is deliberately report-first:

* default (`--plan` / no flag): read-only; prints counts and the due issue numbers;
* `--apply`: remove `needs-info` and add `pending-review` for exactly the planned issues;
* `--input FILE` / `--json`: offline fixture / machine-readable output;
* it never closes, comments on, or otherwise edits an issue;
* only `[Intake]` issues whose current scorer decision is `review` AND whose body converts via
  `intake_lesson_to_file.convert` (with the shared content-based domain fallback) are selected.
  Review-band reports that still lack Root Cause/Fix stay `needs-info` — the submitter really owes
  that information — and question/proposal/rejected/guard-label issues are never touched.

Exit codes: 0 = plan produced (or applied), 2 = input unreadable / gh failed / full page (refuse a
truncated read).
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "scripts"))

try:
    from console_utf8 import force_utf8_streams
except ImportError:
    from scripts.console_utf8 import force_utf8_streams  # type: ignore[no-redef]

import intake_auto_review as auto_review  # noqa: E402
import intake_lesson_to_file as conv  # noqa: E402

GH_REPO = "Ikalus1988/MisakaNet"
PAGE_LIMIT = 1000
INTAKE_LABELS = frozenset({"intake", "mcp-intake"})
#: Labels that contradict the review-band interpretation. Questions are not lessons; proposals
#: have their own decision queue; rejected/salvage issues already have a verdict; guard labels win.
NEVER_RECLASSIFY = frozenset({
    "question", "type:question", "needs-answer", "decision", "auto-rejected", "needs-salvage",
    "needs-human-review", "keep", "bounty", "ready", "needs-ac", "do-not-merge",
})
NEEDS_INFO = "needs-info"
PENDING = "pending-review"


class ReadError(RuntimeError):
    """The issue list could not be read; never render that as an empty plan."""


def labels_of(row: dict) -> set[str]:
    raw = row.get("labels")
    if not isinstance(raw, list):
        return set()
    out: set[str] = set()
    for item in raw:
        if isinstance(item, dict) and item.get("name"):
            out.add(str(item["name"]))
        elif isinstance(item, str):
            out.add(item)
    return out


def default_canonical() -> set[str]:
    return set(json.loads((REPO / "data" / "domains.json").read_text(encoding="utf-8"))["canonical"])


def convertible(row: dict, canonical: set[str]):
    """Same conversion path as `/lesson-review` (explicit Domain wins, else inferred)."""
    raw = conv.field(conv.clean(row.get("body") or ""), "Domain").lower()
    mapped = conv.DOMAIN_MAP.get(raw, raw)
    override = None
    if mapped not in canonical:
        inferred = conv.infer_domain(f"{row.get('body') or ''} {row.get('title') or ''}")
        if inferred:
            override = {"domain": inferred}
    return conv.convert(row, canonical, override)


def plan(
    rows: list[dict],
    *,
    canonical: set[str] | None = None,
    decision_for=None,
    convertible_for=None,
) -> dict:
    """Pure classification; returns due rows and an explicit skip histogram."""
    canonical = canonical if canonical is not None else default_canonical()
    decision_for = decision_for or (
        lambda row: auto_review.auto_review_issue(
            int(row["number"]), str(row.get("title") or ""), str(row.get("body") or "")
        ).decision
    )
    convertible_for = convertible_for or (lambda row: convertible(row, canonical))

    due: list[dict] = []
    skipped: collections.Counter = collections.Counter()
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("pull_request"):
            skipped["pull_request"] += 1
            continue
        if str(row.get("state") or "open").lower() == "closed":
            skipped["closed"] += 1
            continue
        labels = labels_of(row)
        if NEEDS_INFO not in labels:
            skipped["not_needs_info"] += 1
            continue
        if not labels & INTAKE_LABELS:
            skipped["not_intake"] += 1
            continue
        if labels & NEVER_RECLASSIFY:
            skipped["guard_or_other_queue"] += 1
            continue
        title = str(row.get("title") or "")
        if not title.startswith("[Intake]"):
            skipped["not_intake_title"] += 1
            continue
        decision = decision_for(row)
        if decision != "review":
            skipped[f"decision_{decision}"] += 1
            continue
        record, _notes = convertible_for(row)
        if record is None:
            skipped["review_not_convertible"] += 1
            continue
        due.append({
            "number": int(row["number"]),
            "title": title,
            "labels": sorted(labels),
        })
    due.sort(key=lambda item: item["number"])
    return {
        "examined": sum(1 for row in rows if isinstance(row, dict)),
        "due_count": len(due),
        "due": due,
        "skipped": dict(sorted(skipped.items())),
    }


def _run_gh(args: list[str]) -> str:
    proc = subprocess.run(
        ["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=180,
    )
    if proc.returncode != 0:
        raise ReadError(f"gh {' '.join(args[:3])} failed: {proc.stderr.strip()[:300]}")
    return proc.stdout


def load_open_needs_info(limit: int = PAGE_LIMIT) -> list[dict]:
    out = _run_gh([
        "issue", "list", "--repo", GH_REPO, "--state", "open", "--label", NEEDS_INFO,
        "--limit", str(limit), "--json", "number,title,body,labels,state",
    ])
    rows = json.loads(out or "[]")
    if limit and len(rows) >= limit:
        raise ReadError(
            f"gh returned {len(rows)} issues, exactly the --limit ({limit}): refusing a possibly "
            "truncated queue")
    return rows


def apply_plan(due: list[dict], *, editor=None) -> list[int]:
    """Apply `needs-info -> pending-review` to the planned numbers only."""
    editor = editor or _gh_edit
    applied: list[int] = []
    for item in due:
        number = int(item["number"])
        editor(number)
        applied.append(number)
    return applied


def _gh_edit(number: int) -> None:
    _run_gh([
        "issue", "edit", str(number), "--repo", GH_REPO,
        "--remove-label", NEEDS_INFO, "--add-label", PENDING,
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", help="offline JSON file of needs-info issues (zero gh calls)")
    parser.add_argument("--apply", action="store_true", help="relabel due issues; default is dry-run")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--limit", type=int, default=PAGE_LIMIT, help="gh issue list page size")
    parser.add_argument("--output", help="write the full plan JSON to this path")
    args = parser.parse_args(argv)
    force_utf8_streams()

    try:
        if args.input:
            rows = json.loads(Path(args.input).read_text(encoding="utf-8"))
        else:
            rows = load_open_needs_info(args.limit)
    except (OSError, ValueError, ReadError) as exc:
        print(f"reclassify_review_band: {exc}", file=sys.stderr)
        return 2

    result = plan(rows)
    if args.output:
        Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.apply:
        try:
            result["applied"] = apply_plan(result["due"])
        except ReadError as exc:
            print(f"reclassify_review_band: {exc}", file=sys.stderr)
            return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"examined: {result['examined']}  due: {result['due_count']}")
        print(f"skipped: {result['skipped']}")
        if result["due"]:
            print("due issues: " + ", ".join(f"#{item['number']}" for item in result["due"]))
        if args.apply:
            print(f"applied: {len(result.get('applied', []))}")
        else:
            print("dry-run only; pass --apply to relabel")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
