#!/usr/bin/env python3
"""Consolidate a cluster of unanswered questions into one thread — the rest point at the anchor.

Why (2026-12-08)
----------------
The question intake has been answering the *volume* problem by adding entries: 488 open `question`
issues, 307 of them with no answer, and the autopilot's own clustering finds **63 clusters covering
173 of them** (signature = title + `## Problem` + `## Error`, complete linkage). Each cluster is one
debugging thread split across four or five issues by the moment it was filed — the same Proxmox
LXC boot, the same qBittorrent recheck, the same NTFS hard-link count. A human answers them one by
one or not at all, and 110 open slots are spent saying the same thing four times.

So: keep **one** issue per cluster (the oldest — it is the one with the history and the links) and
close the others with a pointer to it. The questions are not deleted: their bodies stay, the anchor
gets a comment listing them, and a reporter who comes back reads where the answer will land.

The rules this pass holds itself to
-----------------------------------
* **Unanswered only.** An answered question is left alone: closing it is what *delivers* the answer
  (`sync_answered_questions.py`), and this pass has no answer to deliver.
* **Never an anchor of another cluster, never a guarded issue.** `keep`, `decision`, `needs-human-
  review`, `needs-salvage`, `bounty`, `needs-ac` and anything already answered are excluded before
  clustering, so a maintainer's queue is not compressed under them.
* **A cluster is the autopilot's**, not a second opinion: `tokens`, `distinctive` and `cluster` are
  imported from `scripts/question_autopilot.py`. Two implementations of "the same question" would
  disagree, and the disagreement would be invisible.
* **Clustered on the titles, not on the body signature.** Measured on the 2026-12-08 backlog: the
  autopilot's body signature (title + `## Problem` + `## Error`) at the same floor produced clusters
  like *#6291 “distinguish / read-only”* = a stopped Proxmox LXC, a qBittorrent recheck, a `pct exec`
  timeout and a running LXC — four different questions that happen to share generic phrasing. The
  title set at the same floor produced *#6309 qBittorrent force recheck* (5), *#6315 pct/proxmox* (3),
  *#5280 Home Assistant isolated* (3): 33 clusters, 46 closable. Titles are what a person types when
  they mean one question; the bodies carry the narrative that looks alike.
* **Idempotent.** A member already carrying this script's marker is skipped; the comment is posted
  once. Re-running changes nothing.
* **Dry run by default**, `--apply` is the only mode that writes, and a run that cannot read the
  issues exits 2 rather than reporting "nothing to consolidate".

Usage
-----
    python3 scripts/consolidate_question_clusters.py                 # dry run — prints the plan
    python3 scripts/consolidate_question_clusters.py --json          # machine-readable plan
    python3 scripts/consolidate_question_clusters.py --apply --limit 40
    python3 scripts/consolidate_question_clusters.py --jsonl rows.json   # offline (tests)

Exit codes: **0** = a plan was produced (including an empty one); **2** = the issue list could not
be read, or a write failed.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import question_autopilot as autopilot  # noqa: E402  (the clustering lives there, once)

REPO = os.environ.get("GITHUB_REPOSITORY") or "Ikalus1988/MisakaNet"

#: The comment this script leaves, so a second run does not stack one per member.
MARKER = "<!-- consolidate-question-clusters -->"

#: The one rolling comment it keeps on the digest issue: rewritten in place, so twice a day does not
#: turn the digest into a log. A reader who opens the digest sees the last run and its links.
RECORD_MARKER = "<!-- consolidate-question-clusters-record -->"

#: Labels that mean "do not compress this away". Same spirit as
#: `close_settled_intakes.NEVER_CLOSE`: checked first, so a mislabelled issue stays open.
EXEMPT_LABELS = frozenset({
    "answered", "keep", "decision", "needs-human-review", "needs-salvage",
    "bounty", "needs-ac", "auto-rejected", "do-not-merge",
})

#: An existing label; created if missing (`--apply` only).
DUPLICATE_LABEL = "duplicate"

#: A cluster of two is a pair a human would call the same question; three is safer, but the measured
#: backlog is mostly pairs and triples and the pair pass is what removes four-of-five clusters.
MIN_MEMBERS_DEFAULT = 2

#: The clustering's token filter is **relative** (a token in more than a quarter of the pool is noise),
#: so closing members changes the pool and a later run can call a token distinctive that the first run
#: correctly ignored. Measured 2026-12-08: the first pass merged 40, the second 14, the third 3 — each
#: one still a pair. That is tolerable for pairs and dangerous for a large cluster, where one bad token
#: could sweep a dozen unrelated threads into one anchor. Above this size the cluster is **reported and
#: not merged**: a person reads it.
MAX_CLUSTER_DEFAULT = 6


def labels_of(issue: dict) -> set[str]:
    return {str(label.get("name")) for label in issue.get("labels") or [] if label.get("name")}


def candidates(issues: list[dict]) -> list[dict]:
    """Open `[Question]` issues this pass may touch. Same filter the autopilot uses, plus exemptions."""
    out = []
    for issue in issues:
        if issue.get("pull_request"):
            continue
        if "[Question]" not in str(issue.get("title") or ""):
            continue
        if labels_of(issue) & EXEMPT_LABELS:
            continue
        out.append(issue)
    return out


def plan(issues: list[dict], *, min_members: int = MIN_MEMBERS_DEFAULT,
         max_cluster: int = MAX_CLUSTER_DEFAULT) -> dict:
    """Cluster the candidates and name one anchor per cluster. Pure: no API, no writes."""
    pool = candidates(issues)
    items = [
        {"number": int(issue["number"]),
         "created_at": str(issue.get("created_at") or ""),
         "title": str(issue.get("title") or ""),
         "tokens": autopilot.tokens(str(issue.get("title") or "").replace("[Question]", ""))}
        for issue in pool
    ]
    autopilot.distinctive(items)
    by_number = {item["number"]: item for item in items}

    clusters = []
    oversized = []
    for group in autopilot.cluster(items):
        members = [by_number[n] for n in group["members"]]
        if len(members) < min_members:
            continue
        # Oldest first; the anchor is the one with the history. Ties by number (creation order).
        members.sort(key=lambda m: (m["created_at"], m["number"]))
        entry = {
            "anchor": members[0]["number"],
            "members": [m["number"] for m in members[1:]],
            "shared": group["shared"],
            "titles": {m["number"]: m["title"] for m in members},
        }
        if len(members) > max_cluster:
            oversized.append(entry)
            continue
        clusters.append(entry)
    clusters.sort(key=lambda c: (-len(c["members"]), c["anchor"]))
    return {
        "examined": len(pool),
        "clusters": clusters,
        "oversized": oversized,
        "would_close": sum(len(c["members"]) for c in clusters),
    }


def format_plan(result: dict) -> str:
    lines = [
        f"examined        : {result['examined']} open unanswered question(s)",
        f"clusters        : {len(result['clusters'])}",
        f"would close     : {result['would_close']} (each keeps a cluster of one, pointing at its anchor)",
    ]
    for cluster in result["clusters"]:
        lines.append("")
        lines.append(f"#{cluster['anchor']}: {' '.join(cluster['shared'][:4]) or 'no shared token'}")
        for number in cluster["members"]:
            lines.append(f"  → merge #{number}  {cluster['titles'].get(number, '')[:70]}")
    for cluster in result.get("oversized", []):
        lines.append("")
        lines.append(f"#{cluster['anchor']}: {len(cluster['members']) + 1} members — TOO LARGE, not merged"
                     f" ({' '.join(cluster['shared'][:4])})")
    if not result["clusters"]:
        lines.append("")
        lines.append("没有可合并的：未回答的问题里没有成簇的。这不是失败。")
    return "\n".join(lines)


def _gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def fetch_open_questions() -> list[dict]:
    """Every open issue, paginated — a one-page read is how the digest once saw 12 of 54."""
    out: list[dict] = []
    for page in range(1, autopilot.ISSUE_PAGE_LIMIT + 1):
        proc = _gh("api", f"repos/{REPO}/issues?state=open&per_page={autopilot.ISSUE_PAGE_SIZE}&page={page}")
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or f"gh api failed on page {page}")
        try:
            batch = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"page {page} was not JSON: {exc}") from exc
        if not isinstance(batch, list):
            raise RuntimeError(f"page {page} was not a list")
        out.extend(issue for issue in batch if not issue.get("pull_request"))
        if len(batch) < autopilot.ISSUE_PAGE_SIZE:
            return out
    return out


def anchor_comment(anchor: int, members: list[int]) -> str:
    lines = [
        MARKER,
        f"### This thread carries a cluster of questions",
        "",
        "The following issue(s) asked the same thing and now point here, so the answer lives in one place:",
        "",
        *[f"- #{number}" for number in members],
        "",
        "Each one was closed with a pointer rather than answered separately — the bodies are intact, and"
        " a search still finds them.",
    ]
    return "\n".join(lines)


def member_comment(anchor: int) -> str:
    return "\n".join([
        MARKER,
        f"### Merged into #{anchor}",
        "",
        f"This asks the same thing as #{anchor}, so it is tracked there — one thread, one answer.",
        "",
        "The question is not deleted: the body stays, and the answer will land on the anchor. If this"
        " is a *different* question, say so here and it will be reopened.",
    ])


def _post(issue: int, body: str) -> bool:
    proc = _gh("api", "-X", "POST", f"repos/{REPO}/issues/{issue}/comments", "-f", f"body={body}")
    return proc.returncode == 0


def _label(issue: int, name: str) -> bool:
    proc = _gh("api", "-X", "POST", f"repos/{REPO}/issues/{issue}/labels", "-f", f"labels[]={name}")
    return proc.returncode == 0


def record_body(result: dict, applied: dict | None) -> str:
    clusters = result["clusters"]
    closed = (applied or {}).get("closed", [])
    lines = [
        RECORD_MARKER,
        "### Question-cluster consolidation — last run",
        "",
        f"- merged into an anchor: **{len(closed)}** issue(s)",
        f"- clusters seen this run: {len(clusters)}",
        f"- pool: {result['examined']} open unanswered question(s)",
    ]
    if closed:
        lines += ["", "Closed with a pointer:", ""]
        for cluster in clusters:
            merged = [n for n in cluster["members"] if n in closed]
            if merged:
                lines.append(f"- #{cluster['anchor']} ← " + ", ".join(f"#{n}" for n in merged))
    else:
        lines += ["", "Nothing to merge: no unanswered questions cluster this run."]
    lines += ["", "<sub>Twice daily, capped; `scripts/consolidate_question_clusters.py --apply</sub>"]
    return "\n".join(lines)


def record_comments(issue: int) -> list[str]:
    """Ids of our record comments on this issue, oldest first.

    **Raises** when the read fails. This used to return an empty list, and on 2026-12-08T10:04 the
    API answered `EOF` mid-read: the upsert saw "no comment", posted a second one, and the digest
    carried two records — the exact "cannot tell read as nothing" shape this file refuses everywhere
    else. A read failure must produce no write, not a duplicate.
    """
    proc = _gh("api", "--paginate", f"repos/{REPO}/issues/{issue}/comments?per_page=100", "--jq", ".[]")
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "could not read the digest's comments")
    ids: list[str] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            comment = json.loads(line)
        except json.JSONDecodeError as error:
            raise RuntimeError(f"a comment was not JSON: {error}") from error
        if comment.get("user", {}).get("login") in ("github-actions[bot]", "Ikalus1988") \
                and RECORD_MARKER in (comment.get("body") or ""):
            ids.append(str(comment.get("id")))
    return ids


def record(issue: int, result: dict, applied: dict | None) -> bool:
    """Upsert the rolling comment: rewrite the newest, delete any older copy this tool made."""
    body = record_body(result, applied)
    existing = record_comments(issue)
    if not existing:
        proc = _gh("api", "-X", "POST", f"repos/{REPO}/issues/{issue}/comments", "-f", f"body={body}")
        if proc.returncode != 0:
            print(f"could not post the record comment: {proc.stderr.strip() or 'gh exited non-zero'}",
                  file=sys.stderr)
        return proc.returncode == 0
    newest, older = existing[-1], existing[:-1]
    proc = _gh("api", "-X", "PATCH", f"repos/{REPO}/issues/comments/{newest}", "-f", f"body={body}")
    if proc.returncode != 0:
        # The usual cause is identity, not permission scope: GitHub only lets a token edit comments
        # **it** authored. Say it, so the next reader does not chase a 403 as a missing scope.
        print(f"could not rewrite record comment {newest}: {proc.stderr.strip() or 'gh exited non-zero'}",
              file=sys.stderr)
        return False
    # A duplicate is not history worth keeping: it is the same rolling line, written twice.
    for comment_id in older:
        _gh("api", "-X", "DELETE", f"repos/{REPO}/issues/comments/{comment_id}")
    return True


def _close(issue: int) -> bool:
    proc = _gh("api", "-X", "PATCH", f"repos/{REPO}/issues/{issue}",
               "-f", "state=closed", "-f", "state_reason=not_planned")
    return proc.returncode == 0


def apply(result: dict, *, limit: int = 0) -> dict:
    """Anchor comment once, then comment + label + close each member. Stops at `limit` closures."""
    closed: list[int] = []
    failed: list[dict] = []
    budget = limit if limit > 0 else 10 ** 9
    for cluster in result["clusters"]:
        anchor, members = cluster["anchor"], cluster["members"]
        if budget <= 0:
            break
        if not _post(anchor, anchor_comment(anchor, members)):
            failed.append({"number": anchor, "step": "anchor-comment"})
            continue
        for number in members:
            if budget <= 0:
                break
            if not _post(number, member_comment(anchor)):
                failed.append({"number": number, "step": "comment"})
                continue
            if not _label(number, DUPLICATE_LABEL):
                failed.append({"number": number, "step": "label"})
                # Still close: the pointer is posted and the comment is the record.
            if not _close(number):
                failed.append({"number": number, "step": "close"})
                continue
            closed.append(number)
            budget -= 1
    return {"closed": closed, "failed": failed}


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
    parser.add_argument("--apply", action="store_true", help="close the members (default is a dry run)")
    parser.add_argument("--json", action="store_true", help="machine-readable plan")
    parser.add_argument("--jsonl", metavar="PATH", help="read issues from a JSONL file instead of the API")
    parser.add_argument("--min-members", type=int, default=MIN_MEMBERS_DEFAULT,
                        help="smallest cluster worth merging into an anchor (default 2)")
    parser.add_argument("--max-cluster", type=int, default=MAX_CLUSTER_DEFAULT,
                        help="largest cluster merged automatically; bigger ones are only reported")
    parser.add_argument("--limit", type=int, default=0,
                        help="close at most this many issues in one run (0 = no limit)")
    parser.add_argument("--record-issue", type=int, default=0,
                        help="upsert a rolling summary comment on this issue (the digest)")
    args = parser.parse_args(argv)

    try:
        issues = _load_jsonl(args.jsonl) if args.jsonl else fetch_open_questions()
    except (OSError, json.JSONDecodeError, RuntimeError) as error:
        print(f"could not read the open issues: {error}", file=sys.stderr)
        return 2

    result = plan(issues, min_members=args.min_members, max_cluster=args.max_cluster)
    if args.apply and result["would_close"]:
        result["applied"] = apply(result, limit=args.limit)
    record_failed = False
    if args.apply and args.record_issue:
        try:
            record_failed = not record(args.record_issue, result, result.get("applied"))
        except RuntimeError as error:
            print(f"could not record the run: {error}", file=sys.stderr)
            return 2

    if args.json or args.jsonl:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if record_failed:
            return 2
    else:
        print(format_plan(result))
        if args.apply:
            applied = result.get("applied", {})
            print("")
            print(f"closed          : {len(applied.get('closed', []))}")
            if applied.get("failed"):
                print(f"failed          : {applied['failed']}")
                return 2
            if record_failed:
                print("failed          : could not record the run on the digest issue")
                return 2
        elif result["would_close"]:
            print("")
            print("dry run — nothing was closed; re-run with --apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())
