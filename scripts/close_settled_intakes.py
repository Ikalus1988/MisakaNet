#!/usr/bin/env python3
"""Close intake issues that have **no remaining work**, by three named rules.

Why this exists (2026-12-06)
----------------------------
Glama's Maintenance grade is computed from a per-month curve — the page's own tooltip is
`"<Month>: N issues opened, M closed"`, and the closed share has been falling:

    Sep 322/291 90% · Oct 729/593 81% · Nov 1094/585 53% · Dec (6 days) 110/28 25%

That reads as "the maintainers are not keeping up", and the interesting part is that a slice of it is
not a backlog at all — it is a **broken delivery path**. `scripts/sync_answered_questions.py` only
reads *closed* issues carrying the `answered` label (its docstring says so, and
`.github/workflows/sync-question-answers.yml` fires on `issues: [closed]`). So an answered question
that was never closed is an answer the reporter will **never receive**, even though the maintainer
already wrote it. Those are not tombstones being tidied for a grade; they are stuck mail.

The three rules, and why each has no judgement left in it
---------------------------------------------------------
1. **`auto-rejected`** — the converter already decided it cannot become a lesson. Nothing is
   pending; the issue records a decision that was made.
2. **`answered`** — an answer exists on the thread **by a human**. Closing is what delivers it
   (rule above), so leaving it open is the defect. The label alone is *not* enough: measured
   2026-12-06, 9 of the 28 issues carrying it have **no comment from anyone but the triage bot**, so
   closing on the label would deliver nothing and close a question nobody answered. The verify step
   below refuses those and names them, because a label without an answer is its own defect.
A fourth rule was drafted and **removed before merge**: close `needs-info` after N days of silence.
The reason it is not here is that the only clock this script can see is the issue's `created_at`, and
a label applied last week to an issue opened in October would fire immediately — a 2026-12-06 review
pointed that out, and the rule closed **zero** issues in the measured set, so the honest move was to
delete it rather than ship a wrong timeout. Closing a `needs-info` issue needs the label's own
timestamp, which means the timeline API; that is a separate change with its own justification.

Everything else is refused, and the refusal is a list rather than a filter, so a label added later
cannot be swept up by accident: an intake that could still become a lesson (`needs-human-review`,
`needs-salvage`), a decision (`decision`), a bounty, or anything already `ready` stays open.

**This is triage, not metric management.** The order matters: if a rule here ever closes something
that *does* have remaining work, the grade is irrelevant and the rule is wrong.

Usage
-----
    python3 scripts/close_settled_intakes.py                     # dry run (default) — prints the plan
    python3 scripts/close_settled_intakes.py --json              # machine-readable plan
    python3 scripts/close_settled_intakes.py --apply             # close them, with a comment
    python3 scripts/close_settled_intakes.py --jsonl rows.json   # offline (tests, review)

Exit codes: **0** = a plan was produced (including an empty one); **2** = the issue list could not be
read. A dry run that cannot list issues must not look like "nothing to close".
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime

REPO = os.environ.get("GITHUB_REPOSITORY") or "Ikalus1988/MisakaNet"

#: Labels that mean "this still has work in it". A rule above never overrides these, and they are
#: checked first: a mislabelled issue (say `needs-human-review` **and** `answered`) stays open,
#: because the second label says a lesson is still expected from it.
NEVER_CLOSE = frozenset({
    "needs-human-review", "needs-salvage", "decision", "bounty", "ready", "needs-ac",
    "do-not-merge",
    # `keep` is the repository's own word for "this issue is a surface, not a backlog item": a
    # standing call for reports (#6077), a tracking page (#1886). It was missing here, so an
    # `answered` or `auto-rejected` issue carrying it was still closeable — and #6077 itself was
    # closed on 2026-12-05 by a sweep. The label is enforced twice now: this set, and
    # `.github/workflows/keep-issues-open.yml`, which reopens anything that closed one anyway
    # (a guarantee that only depends on closers behaving has one failure point per closer).
    "keep",
})

#: `author_association` values that mean "this account can write to the repository". Anything else
#: (CONTRIBUTOR, NONE, FIRST_TIME_CONTRIBUTOR) is a bystander answering another person's question.
PRIVILEGED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})

#: Marks the comment this script leaves, so a second run of `--apply` does not stack comments.
MARKER = "<!-- close-settled-intakes -->"

RULES = {
    "auto-rejected": (
        "The converter has already decided this cannot become a lesson, so nothing is pending here.",
        "Closed as **not convertible**: the intake pipeline rejected this as filed. If you can add a "
        "root cause and a checkable verification, reopen it and it will be re-read.",
    ),
    "answered": (
        "An answer exists on this thread. Closing is what *delivers* it: "
        "`scripts/sync_answered_questions.py` only reads closed issues, so an answered-but-open "
        "question is an answer the reporter never receives.",
        "Closed as **answered**. The answer above is now delivered to the reporter through "
        "`misakanet_me_inbox` — that path reads closed issues only, which is why answering alone "
        "was not enough.",
    ),
}


def _now() -> datetime:
    return datetime.now(UTC)


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def labels_of(issue: dict) -> set[str]:
    return {str(label.get("name")) for label in issue.get("labels") or [] if label.get("name")}


def rule_for(issue: dict, *, now: datetime) -> str | None:
    """Which rule closes this issue, or None. The `NEVER_CLOSE` check comes first on purpose."""
    labels = labels_of(issue)
    if labels & NEVER_CLOSE:
        return None
    if "auto-rejected" in labels:
        return "auto-rejected"
    if "answered" in labels:
        return "answered"
    return None


def plan(issues, *, now: datetime | None = None) -> dict:
    """Group the open issues by the rule that closes them. Pure: no API, no writes."""
    now = now or _now()
    closed: dict[str, list[dict]] = {name: [] for name in RULES}
    kept_by_guard = 0
    for issue in issues:
        if issue.get("pull_request"):
            continue
        name = rule_for(issue, now=now)
        if name is None:
            if labels_of(issue) & NEVER_CLOSE:
                kept_by_guard += 1
            continue
        closed[name].append({"number": int(issue["number"]), "title": str(issue.get("title") or ""),
                             "body": str(issue.get("body") or "")})
    by_rule = {name: sorted(rows, key=lambda r: r["number"]) for name, rows in closed.items() if rows}
    return {
        "examined": sum(1 for issue in issues if not issue.get("pull_request")),
        "close": by_rule,
        "total": sum(len(rows) for rows in by_rule.values()),
        "kept_by_guard": kept_by_guard,
    }


def format_plan(result: dict) -> str:
    lines = [
        f"examined        : {result['examined']} open issue(s)",
        f"would close     : {result['total']}",
        f"kept by guard   : {result['kept_by_guard']}（带 {sorted(NEVER_CLOSE)} 之一，一律不关）",
    ]
    for name, rows in result["close"].items():
        lines += ["", f"{name}  ({len(rows)})  — {RULES[name][0]}"]
        # `#{n:>5}` puts the padding between `#` and the number, which breaks grep-on-a-number.
        lines += [f"  {('#' + str(row['number'])):>6}  {row['title'][:78]}" for row in rows]
    if result.get("unverified"):
        lines += ["", f"标签挂着但没有人类答复  ({len(result['unverified'])})  — 不能关："
                      "关了就是关掉一个没人答的问题",
                  *[f"  {('#' + str(r['number'])):>6}  {r['title'][:78]}"
                    for r in result["unverified"]]]
    if result.get("unreadable"):
        lines += ["", f"读不到评论，未判定  ({len(result['unreadable'])})",
                  *[f"  {('#' + str(r['number'])):>6}  {r['title'][:78]}"
                    for r in result["unreadable"]]]
    if not result["total"]:
        lines += ["", "没有可关的：三条规则的输入都是空的。这不是失败，是当天没有结清的 issue。"]
    return "\n".join(lines)


def _gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def fetch_open() -> list[dict]:
    proc = _gh("api", f"repos/{REPO}/issues?state=open&per_page=100", "--paginate")
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "gh api failed")
    return json.loads(proc.stdout or "[]")


def _is_bot(login: str) -> bool:
    """`github-actions[bot]` and friends. Kept for the guard below, not as the answer rule."""
    return str(login or "").strip().endswith("[bot]")


def _sync_module():
    """The delivery path's own module, imported the way this script is invoked."""
    try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
        import sync_answered_questions as module
    except ImportError:
        from scripts import sync_answered_questions as module  # type: ignore[no-redef]
    return module


def deliverable_answer(number: int, body: str = "") -> bool | None:
    """Would closing this issue actually deliver an answer? True / False / None (read failed).

    This calls `sync_answered_questions.extract_answer` — the **same function the delivery path
    uses** — rather than re-deciding what counts as an answer. Anything else would be a second
    opinion about a fact the other implementation owns: a closure here sends the reporter whatever
    that function returns, and if it returns nothing the reporter gets nothing.

    It is worth knowing what that function accepts, because this gate inherits it: a comment carrying
    an answer marker, or (fallback) the last non-bot comment longer than 100 characters. So a long
    comment from a bystander is treated as the answer by the delivery path, and therefore here.
    That is a **pre-existing property of the delivery path**, not something this script introduces;
    `--verify` surfaces the issues where it matters instead of hiding them.
    """
    try:
        sync = _sync_module()
    except ImportError as exc:                           # pragma: no cover - module moved
        # Explicit, not a silent `None`: a missing module means every `answered` issue would be
        # reported as "unreadable", which is the same class of lie as reporting zero.
        print(f"! cannot import sync_answered_questions: {exc}", file=sys.stderr)
        return None
    # Whether the issue *can* be stored at all. `upsert_answered` skips a submission whose body has
    # no syncable `**Kind:**`, so a "deliverable" verdict that ignored this would promise a delivery
    # the writer refuses to make. A 2026-12-06 review found exactly that gap.
    kind, _problem, _error = sync.parse_kind_and_problem(body)
    if not kind:
        # `upsert_answered` writes nothing for a submission with no `**Kind:**` line, so a
        # "deliverable" verdict here would promise a delivery the writer refuses to make.
        #
        # The writer filters one step further — its own `_SYNCABLE_KINDS` — and that list is a local
        # inside its `main()`, so this script deliberately does **not** copy it: measured 2026-12-06,
        # referencing it as a module constant raised `AttributeError` on the real path (the unit test
        # mocked the verdict, which is why it did not show). The residual gap is stated rather than
        # papered over: an answered intake of a non-syncable kind passes this check and the writer
        # skips it, so the issue is closed without a stored answer. The `Kind` check catches the
        # common case (a body with no header at all); the rest needs the writer's list to become a
        # module constant, which is a change to the delivery path and belongs in its own review.
        return False
    # The **same extractor** the delivery path uses, over a reader with the **same bound**: the
    # delivery path reads at most 5 pages (500 comments) per issue, so a view that read further
    # would judge an answer deliverable that delivery then cannot see. Reading through `gh` also
    # keeps one auth path — the sync module's `gh_api` needs a `GITHUB_TOKEN` in the environment and
    # answers 401 without one, measured 2026-12-06.
    rows = _thread_comments(number)
    if rows is None:
        return None
    extract_answer = sync.extract_answer
    answer, _created, comment_id = extract_answer(rows)
    if answer is None:
        return False
    # Whose answer is it? `extract_answer`'s fallback accepts the last long comment by *anyone*, so
    # without this check a bystander's remark is served to the reporter as "the maintainer's answer"
    # — and closing is what serves it. `author_association` is GitHub's own word for "has write
    # access here", which is the closest thing to "a maintainer" this script can check.
    chosen = next((row for row in rows if row.get("id") == comment_id), None)
    if chosen is None:
        return None
    association = str(chosen.get("author_association") or "").upper()
    return association in PRIVILEGED_ASSOCIATIONS


def split_verified(result: dict) -> dict:
    """Move `answered` rows without a human comment out of `close`, into `unverified`."""
    rows = result["close"].get("answered") or []
    if not rows:
        return result
    closable, unverified, unreadable = [], [], []
    for row in rows:
        verdict = deliverable_answer(row["number"], row.get("body") or "")
        if verdict is None:
            unreadable.append(row)
        elif verdict:
            closable.append(row)
        else:
            unverified.append(row)
    updated = dict(result)
    updated["close"] = dict(result["close"])
    if closable:
        updated["close"]["answered"] = closable
    else:
        updated["close"].pop("answered", None)
    updated["unverified"] = unverified
    updated["unreadable"] = unreadable
    updated["total"] = sum(len(rows_) for rows_ in updated["close"].values())
    return updated


def _thread_comments(number: int) -> list[dict] | None:
    """Up to 5 pages of an issue's comments — the delivery path's own bound.

    `None` means the read failed, which is not the same as "no comments": that distinction is what
    keeps a failure from being reported as "nobody answered".
    """
    rows: list[dict] = []
    for page in range(1, 6):
        proc = _gh("api", f"repos/{REPO}/issues/{number}/comments?per_page=100&page={page}")
        if proc.returncode != 0:
            return None
        try:
            batch = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError:
            return None
        if not isinstance(batch, list) or not batch:
            break
        rows.extend(batch)
    return rows


def _has_receipt(number: int) -> bool:
    """Whether this script already commented on the issue — the idempotency test."""
    rows = _thread_comments(number)
    if rows is None:
        return False                        # cannot tell: post rather than skip silently
    return any(MARKER in str(row.get("body") or "") for row in rows)


def apply_plan(result: dict) -> int:
    """Close what the plan names, one comment each. Returns the number actually closed."""
    done = 0
    for name, rows in result["close"].items():
        body = f"{MARKER}\n\n{RULES[name][1]}\n"
        for row in rows:
            number = row["number"]
            # The marker is a *receipt already posted* test, not just a label on the body: a retry
            # after a partial failure, or an issue someone reopened, must not collect a second
            # comment. A 2026-12-06 review caught that this claim was in the docstring and not in
            # the code.
            if _has_receipt(number):
                print(f"  = #{number}: already has a receipt comment, closing only")
            else:
                comment = _gh("api", f"repos/{REPO}/issues/{number}/comments", "-f", f"body={body}")
                if comment.returncode != 0:
                    print(f"  ! #{number}: comment failed — {comment.stderr.strip()[:120]}",
                          file=sys.stderr)
                    continue
            closed = _gh("api", "-X", "PATCH", f"repos/{REPO}/issues/{number}",
                         "-f", "state=closed")
            if closed.returncode != 0:
                print(f"  ! #{number}: close failed — {closed.stderr.strip()[:120]}", file=sys.stderr)
                continue
            done += 1
            print(f"  closed #{number} ({name})")
    return done


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Close intake issues that have no remaining work (dry run by default)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--apply", action="store_true",
                        help="actually comment and close; without this, only prints the plan")
    parser.add_argument("--json", action="store_true", help="machine-readable plan")
    parser.add_argument("--jsonl", default=None, metavar="PATH",
                        help="read open issues from a file instead of the API (offline review/tests)")
    args = parser.parse_args(argv)

    try:
        if args.jsonl:
            with open(args.jsonl, encoding="utf-8") as handle:
                text = handle.read().strip()
            issues = json.loads(text) if text.startswith("[") else [
                json.loads(line) for line in text.splitlines() if line.strip().startswith("{")]
        else:
            issues = fetch_open()
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"取数失败：{exc}", file=sys.stderr)
        print("没有拿到 issue 列表，因此这次**不知道**该关哪些（不是「一条都不用关」）。", file=sys.stderr)
        return 2

    result = plan(issues)
    if not args.jsonl:
        # Ask the thread, not the label: `extract_answer` is what the delivery path will run, and an
        # `answered` label it cannot answer from is exactly the defect this step surfaces. Reads
        # only — a dry run still writes nothing.
        result = split_verified(result)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_plan(result))

    if not args.apply:
        # stderr when `--json`: the hint is prose, and a caller parsing stdout must not have to
        # strip it. Same rule as the rest of this repository's machine-readable modes.
        if result["total"]:
            stream = sys.stderr if args.json else sys.stdout
            print("（dry run — 加 `--apply` 才会真的评论并关闭）", file=stream)
        return 0

    closed = apply_plan(result)
    print(f"\nclosed {closed} of {result['total']} planned")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
