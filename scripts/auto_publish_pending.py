#!/usr/bin/env python3
"""Auto-publish gate-pass `pending-review` intake candidates to D1 (owner ruling 2027-01-02).

The 2026-12-29 review design kept every candidate behind an owner `/lesson-review` comment plus
release-environment approval. Measured 2027-01-02: 181 open `pending-review` issues (92% a single
`mimo` robot-controller batch) and ~0/day human consumption. The owner removed manual review for
clean candidates: ``scripts.lesson_review.auto_publish_issue`` publishes a candidate when the
service-side gate reports **no non-overridable and no overrideable findings**, under the audit
identity ``lesson-gate-auto``, bound to the exact revision + digest. Risk/overrideable candidates
stay in ``pending-review`` for a human.

This script is the GitHub-facing batch loop around that function. It is designed for hundreds to
thousands of intakes/day:

* the verified D1 snapshot is opened once per batch (not re-hashed per issue);
* D1 writes go through the Cloudflare REST API in CI (``d1_revisions_remote.production_execute_sql``);
* issues are processed by a bounded thread pool (I/O bound on GitHub + D1);
* flagged/refused candidates get ``auto-publish-flagged`` and are skipped by later sweeps so a
  sticky human-review item can never consume a batch slot forever;
* the pending-review list is paginated and filtered; GitHub's core rate-limit budget caps a run
  rather than burning the whole window on errors.

    python3 scripts/auto_publish_pending.py --issue 7728
    python3 scripts/auto_publish_pending.py --limit 200 --workers 8
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

try:
    from scripts import lesson_review as review  # type: ignore
    from scripts.console_utf8 import force_utf8_streams  # type: ignore
except ImportError:  # running `python3 scripts/auto_publish_pending.py` directly
    import lesson_review as review  # type: ignore
    from console_utf8 import force_utf8_streams  # type: ignore

FLAGGED_LABEL = "auto-publish-flagged"
FLAGGED_LABEL_DESC = "Gate flagged candidate; left in pending-review for human review"
PUBLISHED_LABEL = "auto-published"
PUBLISHED_LABEL_DESC = "Lesson candidate auto-approved and published to D1 by the service-side gate"

#: GitHub REST component calls per issue (comment read/post + label edit + headroom); used to cap
#: a batch against `GET /rate_limit` so a scheduled run exits clean instead of 403-ing through the
#: rest of its queue. The secondary rate limit still applies; keep the worker count modest.
_CALLS_PER_ISSUE = 4
_RATE_RESERVED = 50

_LABEL_LOCK = threading.Lock()
_ENSURED_LABELS: set[tuple[str, str]] = set()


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
    limit = max(1, min(int(limit), 1000))
    pages = _gh_json([
        "api", "--paginate", "--slurp",
        f"repos/{repo_slug}/issues?state=open&labels=pending-review&per_page=100"
        "&sort=created&direction=asc",
    ])
    out: list[dict] = []
    for page in pages or []:
        for item in page or []:
            if "pull_request" in item:
                continue
            labels = {
                label.get("name") for label in (item.get("labels") or [])
                if isinstance(label, dict)
            }
            if FLAGGED_LABEL in labels:
                continue
            out.append(item)
            if len(out) >= limit:
                return out
    return out


def _fetch_issue(repo_slug: str, number: int) -> dict:
    return _gh_json(["api", f"repos/{repo_slug}/issues/{number}"])


def _existing_comments(repo_slug: str, number: int) -> list[str]:
    # --paginate --slurp returns one array of page arrays: comments can exceed one page, and the
    # repo gate (tests/test_github_list_reads_paginate.py) requires exhaustive reads to paginate.
    pages = _gh_json(["api", "--paginate", "--slurp", f"repos/{repo_slug}/issues/{number}/comments?per_page=100"])
    out = []
    for page in pages or []:
        for row in page or []:
            out.append(str(row.get("body") or ""))
    return out


def _ensure_label(repo_slug: str, name: str, description: str, color: str) -> None:
    key = (repo_slug, name)
    with _LABEL_LOCK:
        if key in _ENSURED_LABELS:
            return
    _gh(["label", "create", name, "--repo", repo_slug, "--description", description,
         "--color", color], check=False)
    with _LABEL_LOCK:
        _ENSURED_LABELS.add(key)


def process_issue(issue: dict, repo_slug: str, corpus_root: Path | str | None = None,
                  reserve=None) -> dict:
    number = int(issue["number"])
    if corpus_root is not None:
        result = review.auto_publish_issue(
            issue, verified_corpus_root=corpus_root, reserve=reserve)
    elif reserve is not None:
        result = review.auto_publish_issue(issue, reserve=reserve)
    else:
        result = review.auto_publish_issue(issue)
    result = {**result, "issue": number}
    marker = review._comment_markdown(result).splitlines()[0]
    comments = _existing_comments(repo_slug, number)
    if not any(marker in body for body in comments):
        _gh(["issue", "comment", str(number), "--repo", repo_slug, "--body",
             review._comment_markdown(result)])
    labels = {label.get("name") for label in (issue.get("labels") or []) if isinstance(label, dict)}
    if result.get("status") == "published":
        _ensure_label(repo_slug, PUBLISHED_LABEL, PUBLISHED_LABEL_DESC, "0E8A16")
        add = ["--add-label", PUBLISHED_LABEL]
        remove = ["--remove-label", "pending-review"] if "pending-review" in labels else []
        _gh(["issue", "edit", str(number), "--repo", repo_slug, *add, *remove])
        # A published lesson is no longer an intake with work left: close it with the review
        # comment already posted. Without this, processed intakes sit open forever and the repo
        # open count misreads as backlog (202 open auto-published issues on 2027-01-02).
        _gh(["issue", "close", str(number), "--repo", repo_slug, "--reason", "completed"])
    elif result.get("status") in ("needs_human_review", "refused"):
        # Still pending-review for a human, but tagged so the automated sweep skips it next time.
        # Without this, every flagged issue at the head of the queue is re-evaluated on every
        # sweep and eventually consumes all batch slots.
        _ensure_label(repo_slug, FLAGGED_LABEL, FLAGGED_LABEL_DESC, "D93F0B")
        if FLAGGED_LABEL not in labels:
            _gh(["issue", "edit", str(number), "--repo", repo_slug,
                 "--add-label", FLAGGED_LABEL])
    return result


def close_published_open(repo_slug: str, limit: int = 1000, workers: int = 8) -> dict:
    """Close open issues already published by the gate (backlog cleanup / crash recovery).

    Newly published issues are closed inside ``process_issue``; this sweep closes intakes that
    were published before that close step existed, or where a crash landed between the label edit
    and the close call. Already closed issues are not returned by the open list, so the sweep is
    idempotent and converges to an empty page.
    """
    limit = max(1, min(int(limit), 1000))
    pages = _gh_json([
        "api", "--paginate", "--slurp",
        f"repos/{repo_slug}/issues?state=open&labels=auto-published&per_page=100",
    ])
    targets: list[int] = []
    for page in pages or []:
        for item in page or []:
            if "pull_request" in item:
                continue
            targets.append(int(item["number"]))
            if len(targets) >= limit:
                break
        if len(targets) >= limit:
            break

    def _close(number: int) -> dict:
        try:
            _gh(["issue", "close", str(number), "--repo", repo_slug,
                 "--reason", "completed"])
            return {"issue": number, "status": "closed"}
        except Exception as exc:  # noqa: BLE001 — report and continue
            return {"issue": number, "status": "error", "error": str(exc)}

    results: list[dict] = []
    if targets:
        n_workers = max(1, min(int(workers), len(targets)))
        if n_workers == 1:
            results = [_close(n) for n in targets]
        else:
            with ThreadPoolExecutor(max_workers=n_workers) as pool:
                results = list(pool.map(_close, targets))
    errors = sum(1 for r in results if r.get("status") == "error")
    return {
        "closed": sum(1 for r in results if r.get("status") == "closed"),
        "errors": errors,
        "results": results,
    }


def _core_remaining() -> int | None:
    try:
        data = _gh_json(["api", "rate_limit"])
        remaining = ((data or {}).get("resources") or {}).get("core", {}).get("remaining")
        return int(remaining) if remaining is not None else None
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--issue", type=int, help="process one issue")
    ap.add_argument("--limit", type=int, default=200, help="max pending-review issues to sweep")
    ap.add_argument("--workers", type=int, default=8, help="concurrent issue workers")
    ap.add_argument("--close-published-only", action="store_true",
                    help="close open auto-published issues and exit (backlog cleanup)")
    ap.add_argument("--repo", default="Ikalus1988/MisakaNet")
    args = ap.parse_args(argv)

    if args.close_published_only:
        result = close_published_open(args.repo, limit=1000, workers=args.workers)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result["errors"] else 0

    remaining = None
    if not args.issue:
        remaining = _core_remaining()
        if remaining is not None:
            affordable = max(0, (remaining - _RATE_RESERVED) // _CALLS_PER_ISSUE)
            if affordable <= 0:
                print(json.dumps({
                    "processed": 0, "published": 0, "needs_human_review": 0,
                    "refused": 0, "errors": 0, "rate_limited": True,
                    "rate_remaining": remaining, "results": [],
                }, ensure_ascii=False, indent=2))
                return 0
            args.limit = min(args.limit, affordable)

    issues = ([_fetch_issue(args.repo, args.issue)] if args.issue
              else _list_pending(args.repo, args.limit))
    results_by_index: dict[int, dict] = {}
    errors = 0
    if issues:
        claimed: set[tuple[str, str]] = set()
        claim_lock = threading.Lock()

        def _reserve(path: str, lesson_id: str) -> bool:
            keys = {("path", path), ("id", lesson_id)}
            with claim_lock:
                if keys & claimed:
                    return False
                claimed.update(keys)
                return True

        with review.d1_snapshot.open_corpus_snapshot() as corpus_root:
            workers = max(1, min(int(args.workers), len(issues)))
            if workers == 1:
                for idx, issue in enumerate(issues):
                    try:
                        results_by_index[idx] = process_issue(
                            issue, args.repo, corpus_root, _reserve)
                    except Exception as exc:  # noqa: BLE001 — one bad issue cannot hide others
                        errors += 1
                        results_by_index[idx] = {
                            "issue": issue.get("number"), "status": "error", "error": str(exc)}
            else:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = {
                        pool.submit(process_issue, issue, args.repo, corpus_root, _reserve): idx
                        for idx, issue in enumerate(issues)
                    }
                    for fut in as_completed(futures):
                        idx = futures[fut]
                        issue = issues[idx]
                        try:
                            results_by_index[idx] = fut.result()
                        except Exception as exc:  # noqa: BLE001
                            errors += 1
                            results_by_index[idx] = {
                                "issue": issue.get("number"), "status": "error",
                                "error": str(exc)}
    results = [results_by_index[i] for i in range(len(issues))]
    summary = {
        "processed": len(results),
        "published": sum(1 for r in results if r.get("status") == "published"),
        "needs_human_review": sum(1 for r in results if r.get("status") == "needs_human_review"),
        "refused": sum(1 for r in results if r.get("status") == "refused"),
        "errors": errors,
        "results": results,
    }
    if remaining is not None:
        summary["rate_remaining"] = remaining
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
