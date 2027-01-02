#!/usr/bin/env python3
"""Auto-publish gate-pass `pending-review` intake candidates to D1 (owner ruling 2027-01-02).

The 2026-12-29 review design kept every candidate behind an owner `/lesson-review` comment plus
release-environment approval. Measured 2027-01-02: 181 open `pending-review` issues (92% a single
`mimo` robot-controller batch) and ~0/day human consumption. The owner removed manual review for
clean candidates: ``scripts.lesson_review.auto_publish_issue`` publishes a candidate when the
service-side gate reports **no non-overridable and no overrideable findings**, under the audit
identity ``lesson-gate-auto``, bound to the exact revision + digest. Risk/overrideable candidates
stay in ``pending-review`` for a human.

This script is the GitHub-facing loop around that function: it fetches the issue(s), runs the gate,
posts the review comment, and on success moves the issue out of ``pending-review`` by adding
``auto-published``. It never deletes/edits a published lesson and never touches a candidate the
gate refused.

    python3 scripts/auto_publish_pending.py --issue 7728
    python3 scripts/auto_publish_pending.py --limit 20      # oldest open pending-review first
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

try:
    from scripts import lesson_review as review  # type: ignore
    from scripts.console_utf8 import force_utf8_streams  # type: ignore
except ImportError:  # running `python3 scripts/auto_publish_pending.py` directly
    import lesson_review as review  # type: ignore
    from console_utf8 import force_utf8_streams  # type: ignore


def _gh(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120)
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"gh {' '.join(args[:4])} failed ({proc.returncode}): "
            f"{(proc.stderr or proc.stdout or '').strip()[:400]}")
    return proc


def _gh_json(args: list[str]):
    return json.loads(_gh(args).stdout or "null")


def _list_pending(repo_slug: str, limit: int) -> list[dict]:
    limit = max(1, min(int(limit), 100))
    items = _gh_json([
        "api",
        f"repos/{repo_slug}/issues?state=open&labels=pending-review&per_page={limit}"
        "&sort=created&direction=asc",
    ])
    return [item for item in (items or []) if "pull_request" not in item][:limit]


def _fetch_issue(repo_slug: str, number: int) -> dict:
    return _gh_json(["api", f"repos/{repo_slug}/issues/{number}"])


def _existing_comments(repo_slug: str, number: int) -> list[str]:
    # --paginate --slurp returns one array of page arrays: comments can exceed one page, and the
    # repo gate (tests/test_github_list_reads_paginate.py) requires exhaustive reads to paginate.
    pages = _gh_json([
        "api", "--paginate", "--slurp",
        f"repos/{repo_slug}/issues/{number}/comments?per_page=100",
    ])
    out = []
    for page in pages or []:
        for row in page or []:
            out.append(str(row.get("body") or ""))
    return out


def _ensure_label(repo_slug: str, name: str, description: str, color: str) -> None:
    _gh(["label", "create", name, "--repo", repo_slug, "--description", description,
         "--color", color], check=False)


def process_issue(issue: dict, repo_slug: str) -> dict:
    number = int(issue["number"])
    result = review.auto_publish_issue(issue)
    result = {**result, "issue": number}
    marker = review._comment_markdown(result).splitlines()[0]
    comments = _existing_comments(repo_slug, number)
    if not any(marker in body for body in comments):
        _gh(["issue", "comment", str(number), "--repo", repo_slug, "--body",
             review._comment_markdown(result)])
    labels = {label.get("name") for label in (issue.get("labels") or []) if isinstance(label, dict)}
    if result.get("status") == "published":
        _ensure_label(
            repo_slug, "auto-published",
            "Lesson candidate auto-approved and published to D1 by the service-side gate",
            "0E8A16")
        add = ["--add-label", "auto-published"]
        remove = ["--remove-label", "pending-review"] if "pending-review" in labels else []
        _gh(["issue", "edit", str(number), "--repo", repo_slug, *add, *remove])
    elif result.get("status") in ("needs_human_review", "refused"):
        # Keep `pending-review`: the gate flagged risk/overrideable findings or a conflict, which
        # is exactly the set a human reviews. Adding `needs-owner-override` would be a new
        # vocabulary; the comment names the findings.
        pass
    return result


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--issue", type=int, help="process one issue")
    ap.add_argument("--limit", type=int, default=20, help="max pending-review issues to sweep")
    ap.add_argument("--repo", default="Ikalus1988/MisakaNet")
    args = ap.parse_args(argv)

    issues = [_fetch_issue(args.repo, args.issue)] if args.issue else _list_pending(args.repo, args.limit)
    results = []
    errors = 0
    for issue in issues:
        try:
            results.append(process_issue(issue, args.repo))
        except Exception as exc:  # noqa: BLE001 — report and continue so one bad issue cannot hide others
            errors += 1
            results.append({"issue": issue.get("number"), "status": "error", "error": str(exc)})
    print(json.dumps({
        "processed": len(results),
        "published": sum(1 for r in results if r.get("status") == "published"),
        "needs_human_review": sum(1 for r in results if r.get("status") == "needs_human_review"),
        "refused": sum(1 for r in results if r.get("status") == "refused"),
        "errors": errors,
        "results": results,
    }, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
