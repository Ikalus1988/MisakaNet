#!/usr/bin/env python3
"""Give `answered` to closed question issues whose thread already contains an answer.

Why this exists (2026-10-28)
----------------------------
Measured before running it: **79 closed `question` issues, 42 of them without the `answered` label**,
and `sync_answered_questions.py` skips anything unlabelled. So 42 questions had answers written in
their threads and were **permanently unsearchable** — not wrong, not stale, just never indexed,
with no mechanism that would ever notice.

Running it moved D1 `questions` from 36 answered to 73 (30% → 60% of the question corpus searchable),
and 38 of the 42 had an extractable answer. The other four genuinely had none.

The durable part is why it is a script and not a one-off: the label is the only entry point to the
sync, and nothing adds it on close. Run this on a schedule (it is wired into
`sync-question-answers.yml`) and the backlog cannot re-form.

The rule is the sync's own — `extract_answer` from `sync_answered_questions.py`, which requires an
`ANSWER_MARKERS` hit and no `AUTOMATED_MARKERS`. Re-implementing it here would let the two disagree
about what an answer is.

Usage
-----
    python3 scripts/backfill_answered_labels.py             # report only
    python3 scripts/backfill_answered_labels.py --apply     # label them
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date

LABEL = "answered"


def gh_json(args: list[str]) -> list:
    out = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise SystemExit(f"error: gh {' '.join(args)} failed: {out.stderr[:300]}")
    return json.loads(out.stdout or "[]")


def _sync():
    """The sync module's own readers — REST, retrying, 404-tolerant, short-page aware.

    Hand-rolling a second reader here is what the first version of this fix did, and a review found
    three defects in it at once: no `len(batch) < 100` early stop (so a 1-comment issue cost two
    requests), `rows.extend()` on a non-list, and a single 404 killing the whole step. `gh_api`
    already retries and maps 404 to `[]`; `fetch_issue_comments` already stops on a short page.
    """
    try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
        import sync_answered_questions as module
    except ImportError:
        from scripts import sync_answered_questions as module  # type: ignore[no-redef]
    return module


def candidates(max_lookups: int = 200) -> list[dict]:
    """Question issues with no `answered` label that DO have an answer in-thread.

    **Open and closed**, because the label is what the answer delivery loop reads, not what closing
    means: measured 2026-11-02, `#4109` had been answered in-thread on 2026-10-30 and was still
    open and unlabelled, so the daily sync skipped it and the answer never reached the FAQ.

    Two things about the shape of this read, both learned from failures:

    * **No inline comments.** Asking GraphQL for `comments` on 500 issues returns `HTTP 502` at this
      repository's size (measured 2026-12-07, reproduced outside CI), and this step runs first in
      `sync-question-answers.yml` — so the delivery step after it never ran, and **eight scheduled
      runs in a row failed here** (11-28 … 12-06). REST never inlines comments, which is why the
      readers are REST.
    * **Comments-with-a-count first.** A REST issue carries `comments: N`, so the zero-comment ones
      are dropped before any thread request. Without this, unlabelled-and-unanswerable issues sit at
      the head of every run forever and the cap starves everything behind them (a review caught
      exactly that in the first version of this fix).
    """
    sync = _sync()
    issues = sync.fetch_question_issues(closed=True) + sync.fetch_question_issues(closed=False)
    unlabelled = [i for i in issues if LABEL not in {l["name"] for l in i.get("labels") or []}]
    with_comments = [i for i in unlabelled if int(i.get("comments") or 0) > 0]
    # Closed first: those are the ones whose answers can actually be delivered today.
    closed = [i for i in with_comments if i.get("state") == "closed"]
    open_ = [i for i in with_comments if i.get("state") != "closed"]

    def rotate(rows: list[dict]) -> list[dict]:
        """Shift the window by **one per day**, inside the group.

        One, not `max_lookups`: stepping by the window width looks like it sweeps the list, but the
        offset then only ever takes `len % gcd(len, step)` distinct values — and because the *open*
        group receives only the slots the closed group leaves, a large closed backlog made the open
        group's coverage collapse to a couple of positions while everything else starved. A review
        caught that (2026-12-07). Stepping by one covers every element over `len` days whatever the
        sizes are, as long as the group gets at least one slot — which `looked` below guarantees.
        """
        if not rows:
            return rows
        return rows[date.today().toordinal() % len(rows):] + rows[:date.today().toordinal() % len(rows)]

    # The closed group gets the window minus one slot, so an open issue is always examined: without
    # that reservation a closed backlog of `max_lookups` or more starves the open group completely.
    open_slot = 1 if open_ else 0
    closed_take = min(len(closed), max(1, max_lookups - open_slot)) if closed else 0
    looked = (rotate(closed)[:closed_take]
              + rotate(open_)[:max(0, max_lookups - closed_take)])
    looked = list(looked)
    failed: list[int] = []
    found = []
    for issue in looked:
        try:
            answer, _created, comment_id = sync.extract_answer(
                sync.fetch_issue_comments(int(issue["number"])))
        except Exception as exc:                       # noqa: BLE001 — one issue must not stop the rest
            failed.append(int(issue.get("number") or 0))
            print(f"  ! #{issue.get('number')}: could not read the thread — {exc}", file=sys.stderr)
            continue
        if not answer:
            continue
        found.append({"number": int(issue["number"]), "title": issue.get("title") or "",
                      "closed_at": issue.get("closed_at"), "answer_id": comment_id,
                      "answer_chars": len(answer)})
    print(f"looked at {len(looked)}/{len(with_comments)} issue(s) that have comments "
          f"({len(unlabelled) - len(with_comments)} skipped with none)", file=sys.stderr)
    if looked and len(failed) == len(looked):
        # Every read failed. That is not "nothing to label" — the caller must be able to tell the two
        # apart, or a broken token reads as a clean run (a review found the first version swallowed
        # this with a bare `except`).
        raise SystemExit("error: every thread read failed — this run could not judge anything")
    return sorted(found, key=lambda i: i["number"])


def label(issue_number: int) -> bool:
    out = subprocess.run(["gh", "issue", "edit", str(issue_number), "--add-label", LABEL],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    return out.returncode == 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="add the label (default: report only)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    rows = candidates()
    if args.json:
        print(json.dumps({"candidates": rows, "count": len(rows)}, ensure_ascii=False, indent=1))
    else:
        print(f"{len(rows)} question issue(s) carry an answer but no `{LABEL}` label")
        for row in rows:
            print(f"  #{row['number']:5d} {row['answer_chars']:5d} chars  {row['title'][:70]}")

    if not args.apply or not rows:
        return 0

    failed = [row["number"] for row in rows if not label(row["number"])]
    print(f"labelled {len(rows) - len(failed)}/{len(rows)}"
          + (f"; failed: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
