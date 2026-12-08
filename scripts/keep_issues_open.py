#!/usr/bin/env python3
"""Reopen the closed issues that carry the `keep` label — they are surfaces, not backlog items.

Why this exists (2026-12-07)
----------------------------
`#6077` is a zero-bounty call for trial reports. Its own §7 says "本条长期置顶；§5 的基线在每次发版后
更新" — the issue **is** the feedback surface, so closing it deletes the surface (the author had no
comment to read, and the reporters had nowhere to write). It was closed on 2026-12-05 with
`state_reason: completed` — by a sweep, not by a decision — and reopened a minute later by hand when
the owner noticed.

The convention already exists but was only half enforced: `stale.yml` exempts `keep`,
`scripts/close_settled_intakes.py` did **not** (so any `answered`/`auto-rejected` issue carrying
`keep` was still closeable), and nothing brought an accidentally-closed one back. A label that means
"never close this" needs all three:

1. every closer refuses it — `keep` is now in `close_settled_intakes.NEVER_CLOSE`, and
   `tests/test_keep_issues_open.py` asserts that;
2. **something puts it back** — this script, on a schedule. Anything can close an issue (a bot, a
   bulk edit, a mis-click); a guarantee that only depends on every closer behaving is a guarantee
   with N failure points. The reopen is the part that survives a human mistake too;
3. removing the label is the documented way to close it for good.

Opening the issue is all this does: it adds no comment when the thread already carries this script's
marker (a re-close/reopen cycle must not stack comments), and it never edits labels, bodies or
comments.

Usage
-----
    python3 scripts/keep_issues_open.py              # dry run (default) — prints what it would reopen
    python3 scripts/keep_issues_open.py --json       # machine-readable plan
    python3 scripts/keep_issues_open.py --apply      # reopen them (and say why, once per thread)
    python3 scripts/keep_issues_open.py --jsonl rows.json   # offline (tests, review)

Exit codes: **0** = a plan was produced (including an empty one); **2** = the closed-issue list could
not be read, or a thread's comments could not be read while deciding whether to comment. A run that
cannot see the list is not "nothing to reopen".
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Any

REPO = os.environ.get("GITHUB_REPOSITORY") or "Ikalus1988/MisakaNet"

#: The label that means "this issue is a surface; closing it is a mistake".
LABEL = "keep"

#: Marks the comment this script leaves, so a re-close/reopen cycle does not stack comments.
MARKER = "<!-- keep-issues-open -->"

COMMENT = (
    f"{MARKER}\n\n"
    "This issue carries the `keep` label, so it was **reopened automatically**: it is a long-lived "
    "surface (a standing call for reports, a tracking page), not a backlog item, and closing it "
    "removes the place where the reports go.\n\n"
    "<sub>To close it for good, remove the `keep` label first — the next run only reopens issues "
    "that still carry it. If that was your intent, sorry for the noise; the label is what this "
    "check reads, not who closed it.</sub>"
)


def labels_of(issue: dict) -> set[str]:
    return {str(label.get("name")) for label in issue.get("labels") or [] if label.get("name")}


def is_candidate(issue: dict) -> bool:
    """Closed, labelled `keep`, and not a pull request (the issues endpoint answers for both)."""
    if issue.get("pull_request"):
        return False
    if str(issue.get("state") or "").lower() != "closed":
        return False
    return LABEL in labels_of(issue)


def plan(issues) -> dict:
    """What would be reopened. Pure: no API, no writes."""
    rows = [{"number": int(issue["number"]), "title": str(issue.get("title") or ""),
             "closed_at": issue.get("closed_at")}
            for issue in issues
            if is_candidate(issue)]
    rows.sort(key=lambda row: row["number"])
    return {
        "examined": sum(1 for issue in issues if not issue.get("pull_request")),
        "reopen": rows,
        "total": len(rows),
    }


def format_plan(result: dict) -> str:
    lines = [
        f"examined        : {result['examined']} issue(s) in the closed-issue read",
        f"would reopen    : {result['total']}",
    ]
    for row in result["reopen"]:
        lines.append(f"  {('#' + str(row['number'])):>6}  {row['title'][:78]}")
    if not result["total"]:
        lines.append("")
        lines.append(f"没有要重开的：带 `{LABEL}` 的关闭 issue 一条都没有。这不是失败。")
    return "\n".join(lines)


def _gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def fetch_closed() -> list[dict]:
    proc = _gh("api", f"repos/{REPO}/issues?state=closed&labels={LABEL}&per_page=100", "--paginate")
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "gh api failed")
    return json.loads(proc.stdout or "[]")


def comments_of(number: int) -> list[dict] | None:
    """The thread's comments, or None when the read failed (cannot-tell, not "no comments")."""
    proc = _gh("api", f"repos/{REPO}/issues/{number}/comments?per_page=100", "--paginate")
    if proc.returncode != 0:
        return None
    try:
        return json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        return None


def already_said(comments: list[dict]) -> bool:
    return any(MARKER in str(comment.get("body") or "") for comment in comments)


def reopen(number: int) -> bool:
    proc = _gh("api", "-X", "PATCH", f"repos/{REPO}/issues/{number}", "-f", "state=open")
    return proc.returncode == 0


def explain(number: int) -> bool:
    proc = _gh("api", "-X", "POST", f"repos/{REPO}/issues/{number}/comments", "-f", f"body={COMMENT}")
    return proc.returncode == 0


def apply(result: dict) -> dict:
    """Reopen each candidate; comment only where the thread does not already say why."""
    reopened: list[int] = []
    commented: list[int] = []
    failed: list[dict] = []
    unreadable: list[dict] = []
    for row in result["reopen"]:
        number = row["number"]
        comments = comments_of(number)
        if comments is None:
            # Reopening is safe without the comment read; guessing "no comments" could post a
            # duplicate, so say the thread could not be read and leave it.
            unreadable.append(row)
            if reopen(number):
                reopened.append(number)
            else:
                failed.append({"number": number, "step": "reopen"})
            continue
        if not reopen(number):
            failed.append({"number": number, "step": "reopen"})
            continue
        reopened.append(number)
        if not already_said(comments):
            if explain(number):
                commented.append(number)
            else:
                failed.append({"number": number, "step": "comment"})
    return {"reopened": reopened, "commented": commented, "failed": failed,
            "unreadable_threads": unreadable}


def _load_jsonl(path: str) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="reopen them (default is a dry run)")
    parser.add_argument("--json", action="store_true", help="machine-readable plan")
    parser.add_argument("--jsonl", metavar="PATH", help="read issues from a JSONL file instead of the API")
    args = parser.parse_args(argv)

    try:
        issues = _load_jsonl(args.jsonl) if args.jsonl else fetch_closed()
    except (OSError, json.JSONDecodeError, RuntimeError) as error:
        print(f"could not read the closed-issue list: {error}", file=sys.stderr)
        return 2

    result = plan(issues)
    if args.apply and result["total"]:
        result["applied"] = apply(result)

    if args.json or args.jsonl:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_plan(result))
        if args.apply:
            applied = result.get("applied", {})
            print("")
            print(f"reopened        : {len(applied.get('reopened', []))}")
            print(f"explained       : {len(applied.get('commented', []))}")
            if applied.get("unreadable_threads"):
                print(f"thread unreadable: {len(applied['unreadable_threads'])} ( reopened, not explained )")
            if applied.get("failed"):
                print(f"failed          : {applied['failed']}")
            if applied.get("failed") or applied.get("unreadable_threads"):
                return 2
        elif result["total"]:
            print("")
            print("dry run — nothing was reopened; re-run with --apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())
