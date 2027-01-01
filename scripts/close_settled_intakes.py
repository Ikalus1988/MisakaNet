#!/usr/bin/env python3
"""Close intake issues that have **no remaining work**, by four named rules.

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

The four rules, and why each has no judgement left in it
---------------------------------------------------------
1. **`auto-rejected`** — the converter already decided it cannot become a lesson. Nothing is
   pending; the issue records a decision that was made.
2. **`answered`** — an answer exists on the thread **by a human**. Closing is what delivers it
   (rule above), so leaving it open is the defect. The label alone is *not* enough: measured
   2026-12-06, 9 of the 28 issues carrying it have **no comment from anyone but the triage bot**, so
   closing on the label would deliver nothing and close a question nobody answered. The verify step
   below refuses those and names them, because a label without an answer is its own defect.
3. **`stale_question`** — an open `[Question]` titled issue, created **more than 7 days** ago, with
   **no comment from anyone but a bot** (the rule is written as "no non-bot comment at all", so a
   bystander's remark counts as a reply and blocks it — closing a thread someone engaged with is not
   this rule's business), and carrying none of `NEVER_CLOSE`. The bound is `--max-stale` (default
   **40** per run, oldest first): closing several hundred issues in one sweep is an unreviewable
   blast radius, and an ignored question is not improved by being closed the day the rule ships.

   **Why closing is safe** (this is the whole argument, so it is in the docstring and not in a
   commit message). Until 2026-12-08 the question digest #2284 drew its population from the **open**
   issue list, so closing an unanswered question deleted it from the only list tracking it. #6504
   changed the population to the **D1 `questions` rows with `status='pending'`**, each rendered with
   its own `open`/`closed` mark. A closed-but-unanswered question therefore keeps its row and keeps
   appearing in the digest until someone answers it; the close only removes it from the *open* list.
   Measured on the first live run after #6504: `501 pending in D1 (432 still open)`.

   **Precedent:** on 2026-12-09 this was done by hand for **29** issues (the same criterion, the
   same closing comment now in `RULES`). Automating it is what keeps that number from
   re-accumulating at ~10 issues a week — and without a rule, the 7-day boundary refills the pile
   every day while nobody owns the closing, which is the definition of a three-way-neglected backlog.

   This rule is *not* the `needs-info` timeout that was removed before merge (below): that one keyed
   off a label whose own timestamp this script cannot see, so a label applied yesterday to an
   October issue would fire immediately. Here the clock is the issue's **own creation time**, and
   the condition is "nobody ever replied" — so a maintainer asking for details yesterday is itself
   a reply, and the issue is refused.
A fourth rule was drafted and **removed before merge**: close `needs-info` after N days of silence.
The reason it is not here is that the only clock this script can see is the issue's `created_at`, and
a label applied last week to an issue opened in October would fire immediately — a 2026-12-06 review
pointed that out, and the rule closed **zero** issues in the measured set, so the honest move was to
delete it rather than ship a wrong timeout. Closing a `needs-info` issue needs the label's own
timestamp, which means the timeline API; that is a separate change with its own justification.

Everything else is refused, and the refusal is a list rather than a filter, so a label added later
cannot be swept up by accident: an intake that could still become a lesson (`pending-review`,
`needs-human-review`, `needs-salvage`), a decision (`decision`), a bounty, or anything already
`ready` stays open.

**This is triage, not metric management.** The order matters: if a rule here ever closes something
that *does* have remaining work, the grade is irrelevant and the rule is wrong.

Usage
-----
    python3 scripts/close_settled_intakes.py                     # dry run (default) — prints the plan
    python3 scripts/close_settled_intakes.py --json              # machine-readable plan
    python3 scripts/close_settled_intakes.py --apply             # close them, with a comment
    python3 scripts/close_settled_intakes.py --max-stale 10      # spend less of the daily budget
    python3 scripts/close_settled_intakes.py --max-window 10     # same, for the two label windows
    python3 scripts/close_settled_intakes.py --jsonl rows.json   # offline (tests, review)
    python3 scripts/close_settled_intakes.py --closed-question-count 740 \
        --closed-question-cap 750                               # spend no more than the headroom
    python3 scripts/close_settled_intakes.py --non-question-only  # opt-in: skip the question family

`question` labels carry a separate hard capacity gate: `workers/register-proxy-sw.js` paginates
closed `question` issues in `QUESTION_BOARD_CLOSED_QUESTION_PAGES = 8` pages of 100 (800 hard
limit), and going over degrades `/question-board`. Each run counts the closed `question` issues
(read-only in live mode, or injected with `--closed-question-count N` offline) and closes at most
`max(0, cap - closed)` of the planned `question`-labelled issues (cap defaults to 750). Excess rows
are moved to `deferred_for_question_cap` and reported; non-`question` cleanup is unaffected.

The dry-run plan separates three counters that all look like "not closing" but are not the same:
rows the rule would close, rows the rule selected but the `--max-stale` budget did not reach, and
rows refused because a human did reply. An offline `--jsonl` run can read no threads, so
`stale_question` candidates land in "unreadable" rather than being reported as closable.

Exit codes: **0** = a plan was produced (including an empty one); **2** = the issue list could not be
read, or **three or more** checks could not be made (threads or label timestamps — one or two is an
individual thread and is reported without failing the job). A run that could not check must not look
like "nothing to close".
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path ...
    from console_utf8 import force_utf8_streams
except ImportError:  # ... `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams  # type: ignore[no-redef]

REPO = os.environ.get("GITHUB_REPOSITORY") or "Ikalus1988/MisakaNet"

#: Labels that mean "this still has work in it". A rule above never overrides these, and they are
#: checked first: a mislabelled issue (say `needs-human-review` **and** `answered`) stays open,
#: because the second label says a lesson is still expected from it.
NEVER_CLOSE = frozenset({
    # `pending-review` is the D1 review queue (Stage 2): it is consumed by `/lesson-review` in
    # `.github/workflows/lesson-review.yml`, so no age/window rule may close it.
    "pending-review",
    "needs-human-review", "needs-salvage", "decision", "bounty", "ready", "needs-ac",
    "do-not-merge",
    # `keep` is the repository's own word for "this issue is a surface, not a backlog item": a
    # standing call for reports (#6077), a tracking page (#1886). It was missing here, so an
    # `answered` or `auto-rejected` issue carrying it was still closeable — and #6077 itself was
    # closed on 2026-12-05 by a sweep. The label is enforced twice now: this set, and
    # `.github/workflows/protect-pinned-issues.yml` (every 6 hours, plus on `closed`), which runs
    # `scripts/keep_issues_open.py --apply` and reopens anything a closer closed anyway — a
    # guarantee that only depends on closers behaving has one failure point per closer.
    # (This comment used to name `.github/workflows/keep-issues-open.yml`, which does not exist;
    # found 2026-12-09 while adding the salvage window. A comment that points at a missing file is
    # worse than no comment: it reads as an implemented safeguard.)
    "keep",
})

#: `author_association` values that mean "this account can write to the repository". Anything else
#: (CONTRIBUTOR, NONE, FIRST_TIME_CONTRIBUTOR) is a bystander answering another person's question.
PRIVILEGED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
ASK_MARKERS = ("<!-- needs-root-cause -->", "<!-- misakanet-intake-triage -->")

#: Marks the comment this script leaves, so a second run of `--apply` does not stack comments.
MARKER = "<!-- close-settled-intakes -->"

#: `stale_question`'s two thresholds. The title marker is matched case-insensitively because the
#: intake bot is the only thing that writes it and it has been observed both ways.
STALE_QUESTION_DAYS = 7
STALE_QUESTION_TITLE = "[question]"

#: `salvage_expired`'s window, measured from the **label**'s own timestamp — never from the issue's
#: `created_at`. A rejected intake is created and rejected in the same minute today, but a re-score or
#: a later batch can put the label on a months-old issue, and then a `created_at` clock closes it the
#: day the label lands (the mistake that got the `needs-info` timeout deleted before merge, 2026-12-06).
SALVAGE_LABEL = "needs-salvage"
SALVAGE_LABEL_DAYS = 7

#: `needs-info` is the other queue whose only exit is the reporter: we asked a question, and until it
#: is answered the issue cannot move. Owner's ruling (2026-12-09): an issue that only its reporter can
#: unblock is not "waiting", it is *parked*, and parked items are what a visitor reads as a backlog
#: nobody works. The clock starts when the label is applied — never at `created_at`, which would close
#: a months-old issue the day we finally asked (the mistake that got an earlier timeout deleted).
NEEDS_INFO_LABEL = "needs-info"
NEEDS_INFO_LABEL_DAYS = 14

#: How many `stale_question` closures one run may do. A cap exists because the failure mode of the
#: rule is not "closed one wrong issue" but "closed several hundred overnight": the plain
#: eligibility set (every open `[Question]` older than 7 days) grows by roughly ten a week and had
#: never been drained, so the first uncapped `--apply` would have been a mass closure nobody
#: reviewed.
DEFAULT_MAX_STALE = 40

#: How many threads one run may read. The closure cap above does not bound this, and the read is the
#: expensive half: `_thread_comments` pages up to **5** times, so the worst case is 5 requests per
#: read — 400 reads is 2,000 requests, twice a 1,000/hour token budget. The *typical* thread stops on
#: the first page (measured 2026-12-09: the busiest had 55 comments, one page), which is where the
#: ~900 figure in earlier notes came from; the cap is set at 400 because the alternative — reading
#: less — spends the budget on a queue that cannot be closed anyway, and the run reports the rows it
#: did not read instead of being told by a 403 halfway. Lower it first if the queue ever grows past
#: the window's appetite; the report says `over_cap` when it does.
DEFAULT_MAX_READS = 400

#: How many `labeled` events one run may fetch. The timeline API is one call per issue, and these are
#: the two queues whose whole point is a label clock (197 + 132 = 329 on 2026-12-09). 400 leaves room
#: for both to grow by half before the run starts reporting "unmeasured"; unmeasured is never read as
#: expired, so hitting the cap costs a day's delay, not a wrong closure.
DEFAULT_MAX_LABEL_LOOKUPS = 400

#: How many closures one run may spend across the **two label windows** (`salvage_expired` +
#: `needs_info_expired`), oldest label first. Same argument as `DEFAULT_MAX_STALE`, measured on
#: 2026-12-11: the `needs-info` labels arrived in bulk (87 issues on 11-12, 30 on 11-21, 12 on
#: 11-28), so the day a batch crosses the window it crosses **all at once** — the rehearsal of the
#: first expiry had 87 due on 12-13 in a single run. A cap does not change which issues are due, it
#: spreads the comments and closures over a few days so a person can read what happened.
DEFAULT_MAX_WINDOW = 40

#: The rules whose only clock is a label timestamp. They share one budget.
WINDOW_RULES = ("salvage_expired", "needs_info_expired")

#: The exact label the Worker's closed-question pagination queries. Only issues carrying this
#: label grow the closed-question count and need the capacity gate.
QUESTION_LABEL = "question"
#: Labels that put an issue in the **question family** even when it does not carry the literal
#: `question` label. The `--non-question-only` opt-in keeps every one of these out of a cleanup
#: batch: `type:question` and `needs-answer` are applied by the intake path and must not be swept
#: up by a non-question closure run, and `stale_question` is covered by its rule name/title too.
QUESTION_FAMILY_LABELS = frozenset({"question", "type:question", "needs-answer"})
#: Worker constant `QUESTION_BOARD_CLOSED_QUESTION_PAGES = 8`, 100 issues per page.
QUESTION_BOARD_CLOSED_QUESTION_PAGES = 8
CLOSED_QUESTION_HARD_LIMIT = QUESTION_BOARD_CLOSED_QUESTION_PAGES * 100
#: Safety cap strictly below the 800 hard limit. The cleanup plan (2026-12-18) uses 750.
DEFAULT_CLOSED_QUESTION_CAP = 750

#: Where each window rule's stamped age lives on the issue dict (`_stamp_label_age`).
WINDOW_AGE_KEYS = {"salvage_expired": "_salvage_label_age_days",
                   "needs_info_expired": "_needs_info_label_age_days"}

RULES = {
    "salvage_expired": (
        "Rejected by the scorer, sat in `needs-salvage` for 7 days, and nobody replied since. The "
        "salvage window is a window, not a queue: "
        "leaving the label on forever is how a parking lot gets built (`needs-human-review` reached "
        "221 issues that way).",
        "Closed as **not salvaged**: this was rejected as a lesson candidate and then sat in "
        "`needs-salvage` for more than 7 days without anyone replying. Not a judgement on the "
        "report — the failure was real. If you can add the missing section (a root cause, or a "
        "checkable verification), reopen it and it is re-read the same day.",
    ),
    "needs_info_expired": (
        "We asked the reporter for something only they can supply, 14 days passed with no answer, and "
        "the issue cannot move without it. Closing it is what makes the open list mean *actionable*. "
        "The clock starts when the label is applied, so a months-old issue we asked about yesterday "
        "gets 14 more days, not zero.",
        "Closed as **stale request**: this is waiting on information only you can supply, and the "
        "request has been open for more than 14 days. Not a rejection — nothing about the report was "
        "judged. Reply with what was asked (or just say \"still need this\") **and reopen this "
        "issue**: GitHub lets its author reopen it, and a reopened intake goes back into the "
        "`needs-info` queue to be read again. A comment on its own does not reopen anything — no "
        "automation watches replies on closed issues, so nothing would pick it up.",
    ),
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
    "stale_question": (
        "Open `[Question]`, older than 7 days, and **no answer** (a reply from an account with "
        "write access) exists on it. "
        "Closing is safe: the digest renders from the D1 `pending` rows (#6504), not from the open "
        "state, so the question stays in #2284 until it is answered.",
        # Near-verbatim the comment used for the 2026-12-09 manual sweep of 29 issues: a reader who
        # sees this on their own question must not read it as "the maintainers rejected this".
        "Closing this one so the open list means *live* work again — **not** because the question "
        "is answered or unwelcome.\n\n"
        "It stays tracked: the question digest (#2284) is rendered from the D1 `pending` rows, not "
        "from the open state, so a closed question keeps its row and keeps appearing there until "
        "someone answers it. That is what #6504 changed, and it is why closing is safe now.\n\n"
        "If you came here looking for the answer: it is not known yet. If you are the author, you "
        "can reopen this issue (a comment alone does not) — either way, answer in #2284, which is "
        "where it is tracked and does not depend on this issue being open.\n\n"
        "Why close at all: this has been open for over 7 days and nobody has answered it, and an "
        "open list where unanswered questions sit for months is what a visitor reads as a backlog "
        "nobody is working (owner, 2026-12-09). A `me too` or a follow-up does not change that — "
        "only an answer does, which is why a reply from a maintainer keeps the thread open.",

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


def _earliest_matured_window(issue: dict, labels: set[str]) -> str | None:
    """The window rule that matured, or None.

    A `needs-info` issue keeps its full 14-day promise even though it also carries `needs-salvage`
    (whose standalone window is 7 days): closing it on day 8 as "not salvaged" would truncate the
    14-day window the receipt promised the reporter. Once a human has answered the `needs-info` ask
    (`_needs_info_touched is True`), the salvage clock is no longer blocked by that promise.
    """
    info_present = NEEDS_INFO_LABEL in labels
    info_age = issue.get("_needs_info_label_age_days")
    info_touched = issue.get("_needs_info_touched")
    info_matured = (info_present and isinstance(info_age, (int, float))
                    and info_age > NEEDS_INFO_LABEL_DAYS and info_touched is False)
    if info_matured:
        return "needs_info_expired"
    salvage_allowed = not info_present or info_touched is True
    if salvage_allowed and labels & {SALVAGE_LABEL}:
        age = issue.get("_salvage_label_age_days")
        if isinstance(age, (int, float)) and age > SALVAGE_LABEL_DAYS \
                and issue.get("_salvage_touched") is False:
            return "salvage_expired"
    return None


def rule_for(issue: dict, *, now: datetime) -> str | None:
    """Which rule closes this issue, or None. The `NEVER_CLOSE` check comes first on purpose."""
    labels = labels_of(issue)
    # One guard has an expiry, and it is the only one: `needs-salvage` means "this rejected intake
    # might still be rescued", which is a *window* (`SALVAGE_LABEL_DAYS` from the label's own
    # timestamp). Every other guard is a permanent statement about the issue and wins over every
    # rule. `_salvage_label_age_days` is injected by `stamp_salvage_age`; without it the issue stays
    # guarded, because "we did not read the clock" is not "the window passed".
    if labels & (NEVER_CLOSE - {SALVAGE_LABEL}):
        return None
    # Both windows are read before either is applied: an issue can carry `needs-salvage` **and**
    # `needs-info`, and the earlier label is its exit (`_earliest_matured_window` records the
    # measurement). A salvage-labelled row that is not due still leaves here — it must not fall
    # through to `auto-rejected`/`stale_question`, which would close it on a different clock.
    window = _earliest_matured_window(issue, labels)
    if labels & {SALVAGE_LABEL}:
        return window
    if "auto-rejected" in labels:
        return "auto-rejected"
    if "answered" in labels:
        return "answered"
    if NEEDS_INFO_LABEL in labels:
        # Inside the window, unmeasured, or touched since: the reporter still has it.
        return window
    if _is_stale_question(issue, now=now):
        # Only a *candidate*: whether anyone ever replied is a fact about the thread, not about the
        # issue object, so `split_stale` checks that before this row may be closed.
        return "stale_question"
    return None


def _is_stale_question(issue: dict, *, now: datetime) -> bool:
    """Cheap half of the `stale_question` rule: title + age. Comments are read by `split_stale`."""
    if STALE_QUESTION_TITLE not in str(issue.get("title") or "").lower():
        return False
    created = _parse(issue.get("created_at"))
    # An unparseable creation time is **not** "old enough": a missing clock must not be read as a
    # passed deadline. Same direction as every other failure in this file.
    if created is None:
        return False
    return (now - created) > timedelta(days=STALE_QUESTION_DAYS)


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
                             "body": str(issue.get("body") or ""),
                             # Carried so the closed-question capacity gate can identify rows that
                             # spend the Worker's `label=question&state=closed` pagination budget.
                             "labels": sorted(labels_of(issue)),
                             # Carried so `split_stale` can order the cap oldest-first without a
                             # second read; ignored by the other rules.
                             "created_at": issue.get("created_at"),
                             # Carried for the same reason by `cap_windows`: the two window rules
                             # share a budget and spend it on the oldest labels first.
                             "label_age_days": issue.get(WINDOW_AGE_KEYS.get(name, ""))})
    by_rule = {name: sorted(rows, key=lambda r: r["number"]) for name, rows in closed.items() if rows}
    return {
        "examined": sum(1 for issue in issues if not issue.get("pull_request")),
        "close": by_rule,
        "total": sum(len(rows) for rows in by_rule.values()),
        "kept_by_guard": kept_by_guard,
    }


def cap_windows(result: dict, *, max_window: int = DEFAULT_MAX_WINDOW) -> dict:
    """Spend at most `max_window` closures across the two label windows, oldest label first.

    A cap, not a filter: rows it does not reach stay in the plan's `window_over_cap` list and are
    printed, so "nothing was closed today" can never be confused with "nothing was due". The
    argument is `DEFAULT_MAX_STALE`'s, applied to a queue whose arrivals are bulkier: `needs-info`
    labels landed 87 at a time, so without this the day a batch crosses the window it closes in one
    step — the failure mode being not "one wrong issue" but "eighty at once, nobody read them".
    """
    due = [row for name in WINDOW_RULES for row in (result["close"].get(name) or [])]
    if len(due) <= max_window:
        return result
    oldest = sorted(due, key=lambda r: (-(r.get("label_age_days") or 0.0), r["number"]))
    keep = {row["number"] for row in oldest[:max_window]}
    updated = dict(result)
    updated["close"] = dict(result["close"])
    for name in WINDOW_RULES:
        rows = [row for row in (result["close"].get(name) or []) if row["number"] in keep]
        if rows:
            updated["close"][name] = rows
        else:
            updated["close"].pop(name, None)
    updated["window_over_cap"] = oldest[max_window:]
    updated["max_window"] = max_window
    updated["total"] = sum(len(rows) for rows in updated["close"].values())
    return updated


def _row_is_question_family(name: str, row: dict) -> bool:
    """Whether a planned row belongs to the question family.

    Three signals, any one enough: a question-family label (`question`, `type:question`,
    `needs-answer`), the `stale_question` rule itself (an unlabelled `[Question]` post still is a
    question), or the `[Question]` title marker.
    """
    labels = set()
    for label in row.get("labels") or []:
        if isinstance(label, dict):
            if label.get("name"):
                labels.add(str(label["name"]))
        else:
            labels.add(str(label))
    if labels & QUESTION_FAMILY_LABELS:
        return True
    if name == "stale_question":
        return True
    return STALE_QUESTION_TITLE in str(row.get("title") or "").lower()


def filter_question_family(result: dict) -> dict:
    """Move every question-family row out of `close` into `skipped_question_family`.

    Pure: the input result is not mutated. `skipped_question_family` is sorted ascending by issue
    number and `total` follows the filtered `close`, so a caller that prints or applies the result
    can never see or touch a question-family issue. Empty rule buckets are dropped from `close`.
    """
    updated = dict(result)
    kept: dict[str, list[dict]] = {}
    skipped: list[dict] = []
    for name, rows in (result.get("close") or {}).items():
        keep_rows = []
        for row in rows:
            if _row_is_question_family(name, row):
                skipped.append(row)
            else:
                keep_rows.append(row)
        if keep_rows:
            kept[name] = keep_rows
    skipped.sort(key=lambda row: row["number"])
    updated["close"] = kept
    updated["skipped_question_family"] = skipped
    updated["total"] = sum(len(rows) for rows in kept.values())
    return updated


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
    if "skipped_question_family" in result:
        skipped = result["skipped_question_family"]
        lines += ["", f"--non-question-only：question 家族移入 skipped_question_family  ({len(skipped)})"
                       "  — 不关任何 question / type:question / needs-answer / [Question] 单",
                  *[f"  {('#' + str(r['number'])):>6}  {r['title'][:78]}" for r in skipped]]
    if result.get("stale_checked"):
        budget = result.get("max_stale", DEFAULT_MAX_STALE)
        rows = result["close"].get("stale_question") or []
        skipped = result.get("over_cap") or []
        refused = result.get("with_replies") or []
        unread = result.get("stale_unreadable") or []
        lines += ["", f"stale_question 候选 {result['stale_checked']} 条 → "
                       f"这次关 {len(rows)} 条（--max-stale {budget}）/ "
                       f"超额度跳过 {len(skipped)} 条 / 有维护者回复 {len(refused)} 条 / "
                       f"读不到评论 {len(unread)} 条"]
        if skipped:
            lines += ["", f"条件都满足，但这次被 --max-stale {budget} 跳过  ({len(skipped)})"
                           "  — 按创建时间从老到新排名，剩下这些下次再关",
                      *[f"  {('#' + str(r['number'])):>6}  {r['title'][:78]}" for r in skipped]]
        unread_cap = result.get("stale_unread") or []
        if unread_cap:
            lines += ["", f"候选超过 --max-reads {result.get('max_reads')}，这次没读  ({len(unread_cap)})"
                           "  — 读线程是花钱的那一半（每条最多 5 次请求），没读的不算「没人回」",
                      *[f"  {('#' + str(r['number'])):>6}  {r['title'][:78]}" for r in unread_cap]]
        if refused:
            lines += ["", f"已经有维护者回复，不关  ({len(refused)})"
                           "  — 有人答过的提问不归这条规则管；旁观者的「我也是」不算答案",
                      *[f"  {('#' + str(r['number'])):>6}  {r['title'][:78]}" for r in refused]]
    salvage = result.get("salvage") or {}
    if salvage.get("candidates"):
        lines += ["", f"needs-salvage 窗口（标签时间戳，{SALVAGE_LABEL_DAYS} 天）  "
                       f"候选 {salvage['candidates']} 条 → 读到标签时间 {salvage['measured']} 条 / "
                       f"读不到 {salvage['unmeasured']} 条 / 超上限未读 {salvage['over_cap']} 条"
                       f" / 标签后有人回复 {salvage.get('touched', 0)} 条"
                       "  — 读不到或有人回复的一律不关"]
        overdue = result["close"].get("salvage_expired") or []
        if overdue:
            lines += [f"  窗口已过、可关  ({len(overdue)})",
                      *[f"  {('#' + str(r['number'])):>6}  {r['title'][:78]}" for r in overdue]]
        else:
            lines += [f"  没有窗口已过的：标签都还在 {SALVAGE_LABEL_DAYS} 天内，或时间读不到"]
    needs_info = result.get("needs_info") or {}
    if needs_info.get("candidates"):
        rows = result["close"].get("needs_info_expired") or []
        lines += ["", f"needs-info 窗口（标签时间戳，{NEEDS_INFO_LABEL_DAYS} 天）  "
                       f"候选 {needs_info['candidates']} 条 → 读到标签时间 {needs_info['measured']} 条 / "
                       f"读不到 {needs_info['unmeasured']} 条 / 超上限未读 {needs_info['over_cap']} 条"
                       f" / 标签后有人回复 {needs_info.get('touched', 0)} 条"
                       "  — 读不到或有人回复的一律不关",
                  *([f"  窗口已过、可关  ({len(rows)})"] +
                    [f"  {('#' + str(r['number'])):>6}  {r['title'][:78]}" for r in rows]
                    if rows else [f"  没有窗口已过的：标签都还在 {NEEDS_INFO_LABEL_DAYS} 天内，或时间读不到"])]
    if result.get("window_over_cap"):
        skipped = result["window_over_cap"]
        lines += ["", f"窗口已过，但这次被 --max-window {result.get('max_window')} 跳过  ({len(skipped)})"
                       "  — 两个窗口共用一个预算，按标签从老到新排名，剩下的下次再关",
                  *[f"  {('#' + str(r['number'])):>6}  {r['title'][:78]}" for r in skipped]]
    if result.get("deferred_for_question_cap"):
        skipped = result["deferred_for_question_cap"]
        closed = result.get("closed_question_count")
        closed_text = "未知（按 0 余量保守处理）" if closed is None else str(closed)
        lines += ["", f"告警：closed question 容量护栏触发 — 已闭 question {closed_text} / "
                       f"上限 {result.get('closed_question_cap')}（余量 {result.get('question_headroom')}）",
                  f"超余额度移入 deferred_for_question_cap  ({len(skipped)})"
                  "  — 只限制带 `question` 标签的待关单，非 question 清理不受影响",
                  *[f"  {('#' + str(r['number'])):>6}  {r['title'][:78]}" for r in skipped]]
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
        if result.get("stale_checked"):
            # The candidate set was *not* empty — saying "no input" here would be the same class of
            # lie as reporting a failed read as "nobody answered".
            lines += ["", f"没有可关的：{result['stale_checked']} 条 stale 候选都读过评论，"
                           "全部有人回过（或读不到），所以一条也不关。"]
        else:
            lines += ["", "没有可关的：规则的输入都是空的。这不是失败，是当天没有结清的 issue。"]
    return "\n".join(lines)


def _gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def fetch_open() -> list[dict]:
    proc = _gh("api", f"repos/{REPO}/issues?state=open&per_page=100", "--paginate")
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "gh api failed")
    return json.loads(proc.stdout or "[]")


def fetch_closed_question_count() -> int | None:
    """Read-only count of closed `question` issues, or None when the read fails.

    The live count is the input to the capacity gate. A failed read returns None so the caller
    fails closed (zero headroom) rather than treating "could not read" as "zero closed".
    """
    proc = _gh("issue", "list", "--repo", REPO, "--state", "closed",
               "--label", QUESTION_LABEL, "--limit", "1000", "--json", "number")
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(data, list):
        return None
    return len(data)


def cap_closed_questions(result: dict, *, closed_question_count: int | None,
                         cap: int = DEFAULT_CLOSED_QUESTION_CAP) -> dict:
    """Spend the closed-`question` pagination headroom on question-labelled closures only.

    `headroom = max(0, cap - closed_question_count)`; excess question rows move to
    `deferred_for_question_cap` so `--apply` never closes them. Non-`question` rows are untouched.
    A count of None is unknown and is handled as zero headroom (fail closed); the caller reports it.
    Selection is deterministic: lowest issue numbers first across all rules.
    """
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
        raise ValueError("cap must be a non-negative integer")
    if closed_question_count is not None and (
            isinstance(closed_question_count, bool) or not isinstance(closed_question_count, int)
            or closed_question_count < 0):
        raise ValueError("closed_question_count must be a non-negative integer or None")
    question_rows = []
    for name, rows in result["close"].items():
        for row in rows:
            if QUESTION_LABEL in (row.get("labels") or []):
                question_rows.append((name, row))
    if not question_rows:
        return result
    headroom = 0 if closed_question_count is None else max(0, cap - closed_question_count)
    ordered = sorted(question_rows, key=lambda item: (item[1]["number"], item[0]))
    keep = {row["number"] for _name, row in ordered[:headroom]}
    deferred = [row for _name, row in ordered[headroom:]]
    updated = dict(result)
    updated["close"] = {}
    total = 0
    for name, rows in result["close"].items():
        kept_rows = [row for row in rows
                     if QUESTION_LABEL not in (row.get("labels") or [])
                     or row["number"] in keep]
        if kept_rows:
            updated["close"][name] = kept_rows
            total += len(kept_rows)
    updated["total"] = total
    updated["closed_question_count"] = closed_question_count
    updated["closed_question_cap"] = cap
    updated["question_headroom"] = headroom
    if deferred:
        updated["deferred_for_question_cap"] = deferred
    else:
        updated.pop("deferred_for_question_cap", None)
    return updated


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


def label_applied_at(number: int, *, label: str, reader=None) -> datetime | None:
    """When `label` was (last) applied to this issue, or None when that is unknown.

    The timeline API is the only source of a **label's** timestamp: the issue object carries
    `created_at` and `updated_at`, and using `created_at` here is the specific mistake that got an
    earlier `needs-info` timeout deleted before merge (2026-12-06: a label applied last week to an
    October issue fires immediately). `updated_at` is wrong the other way — any later comment resets
    it, so the window would never pass on a thread people argue in.

    Shared by both reporter-blocked queues (salvage and needs-info) so the two clocks cannot drift.
    None means "not measured", and nothing in this file closes an issue whose clock it could not read.
    """
    rows = (reader or _timeline)(number)
    if rows is None:
        return None
    newest = None
    for row in rows:
        if row.get("event") != "labeled":
            continue
        applied = row.get("label") or {}
        if str(applied.get("name") or "") != label:
            continue
        when = _parse(row.get("created_at"))
        if when is None:
            return None
        if newest is None or when > newest:
            newest = when
    if newest is None:
        # The label is on the issue (that is how it got here) but the timeline does not show it being
        # added — the issue predates the page window, or a process the events do not record applied
        # it. Unknown, not "old enough".
        return None
    return newest


def label_age(number: int, *, label: str, reader=None) -> float | None:
    """Days since `label` was applied, or None."""
    applied = label_applied_at(number, label=label, reader=reader)
    if applied is None:
        return None
    return (_now() - applied).total_seconds() / 86400


def _login_of(obj: dict | None) -> str:
    """The login on an issue/comment `user` object, or an empty string when absent."""
    if not isinstance(obj, dict):
        return ""
    user = obj.get("user")
    if isinstance(user, dict):
        return str(user.get("login") or "").strip()
    return str(user or "").strip()


def touched_since(issue: dict, applied: datetime, *, reader=None) -> bool | None:
    """Did a **person reply** after the label went on? True / False / None (read failed).

    Both clocks close an issue because *nothing happened*: the salvage window's own comment promises
    "nobody replied", and the `needs-info` one promises the ask went unanswered. Until 2026-12-09
    neither checked — they only looked at the label's age — so an author who added the missing
    `## Root Cause` or who replied in a comment would still be closed on day 31, with a comment
    asserting nobody had touched it.

    **`updated_at` is not evidence, and was removed on 2026-12-11 after it was measured.** The 12-09
    version of this function also treated an `updated_at` more than two minutes past the label as an
    edit. Rehearsing the first `needs-info` expiry found that this reads *our own automation*, not
    the reporter: at 2026-12-11T00:54–00:56Z a bulk label write touched **135 of 135** open
    `needs-info` issues, two minutes apart per issue, and left **no timeline event at all** (a write
    that changes nothing still bumps `updated_at`). The plan reported "标签后有人动过 87" on the day
    the first batch came due — which reads like 87 reporters answering, and was 87 silent label
    writes. With that signal in place the window could never fire: measured on the same data, the
    `needs-info` rule would have closed **0** on 12-13, 12-21 and 12-28, forever.

    The cost of dropping it: a body edit that no comment accompanies no longer blocks closing. That
    is the safe direction — the receipt posted with the close says how to reopen, and a wrong
    closure is visible and reversible, while a clock that never fires is neither. A non-bot comment
    after the label is the signal that the reporter actually answered. `None` (a failed thread read)
    is **not** "untouched".

    A privileged association (`OWNER` / `MEMBER` / `COLLABORATOR`) is normally a maintainer-side
    comment — asking for the missing root cause does not mean the reporter answered. The exception
    is the issue's own author: MCP intake is filed by `Ikalus1988` (`OWNER`), and their
    supplementary reply on their own intake is exactly the reporter answering, so it counts.
    Comparing the comment login to the issue author's login keeps both sides: owner-authored intake
    replies are touched, while a maintainer answering someone else's question is still ignored here.
    """
    comments = (_thread_comments if reader is None else reader)(int(issue["number"]))
    if comments is None:
        return None
    issue_author = _login_of(issue).casefold()
    for row in comments:
        login = _login_of(row)
        if _is_bot(login):
            continue
        body = str(row.get("body") or "")
        if any(marker in body for marker in ASK_MARKERS):
            continue
        if str(row.get("author_association") or "").upper() in PRIVILEGED_ASSOCIATIONS:
            if not issue_author or login.casefold() != issue_author:
                continue
        when = _parse(row.get("created_at"))
        if when is None:
            return None
        if when > applied:
            return True
    return False


def salvage_label_age(number: int, *, reader=None) -> float | None:
    """`label_age` for the salvage window."""
    return label_age(number, label=SALVAGE_LABEL, reader=reader)


def _stamp_label_age(issues: list[dict], *, label: str, key: str, window_days: int,
                     touched_key: str, reader=None, thread_reader=None,
                     limit: int) -> dict:
    """Annotate every issue carrying `label` with its age. One timeline read per issue, capped.

    Mutates the issue dicts in place (the `key` field): `plan` takes the issue objects as given and
    must stay a pure function of them. Rows past the cap are stamped `None` — reported as unmeasured,
    and an unmeasured issue is never closed.
    """
    candidates = [issue for issue in issues
                  if not issue.get("pull_request") and label in labels_of(issue)]
    measured = unmeasured = touched = 0
    for index, issue in enumerate(candidates):
        if index >= limit:
            issue[key] = None
            unmeasured += 1
            continue
        applied = label_applied_at(int(issue["number"]), label=label, reader=reader)
        if applied is None:
            issue[key] = None
            unmeasured += 1
            continue
        age = (_now() - applied).total_seconds() / 86400
        issue[key] = age
        measured += 1
        if age > window_days:
            # Only rows that could actually be closed pay for the thread read.
            verdict = touched_since(issue, applied, reader=thread_reader)
            issue[touched_key] = verdict
            if verdict is None:
                unmeasured += 1
            elif verdict:
                touched += 1
    return {"candidates": len(candidates), "measured": measured, "unmeasured": unmeasured,
            "touched": touched, "over_cap": max(0, len(candidates) - limit)}


def stamp_salvage_age(issues: list[dict], *, reader=None, thread_reader=None,
                      limit: int = DEFAULT_MAX_LABEL_LOOKUPS) -> dict:
    return _stamp_label_age(issues, label=SALVAGE_LABEL, key="_salvage_label_age_days",
                            window_days=SALVAGE_LABEL_DAYS, touched_key="_salvage_touched",
                            reader=reader, thread_reader=thread_reader, limit=limit)


def stamp_needs_info_age(issues: list[dict], *, reader=None, thread_reader=None,
                         limit: int = DEFAULT_MAX_LABEL_LOOKUPS) -> dict:
    """The same clock for the other reporter-blocked queue."""
    return _stamp_label_age(issues, label=NEEDS_INFO_LABEL, key="_needs_info_label_age_days",
                            window_days=NEEDS_INFO_LABEL_DAYS, touched_key="_needs_info_touched",
                            reader=reader, thread_reader=thread_reader, limit=limit)


def has_maintainer_reply(number: int, *, reader=None) -> bool | None:
    """Did an account **with write access** reply? True / False / None (read failed).

    This used to be "any non-bot account", on the reasoning that a bystander's "same problem here"
    is engagement. On 2026-12-09 the owner named the cost that reasoning ignores: an *unanswered*
    question sitting on the open list for months is what a visitor sees, and it reads as a backlog
    nobody is working. A bystander's remark is not an answer — the delivery path itself would not
    turn it into one (`extract_answer` requires the marker or the author's write access), so it must
    not be able to keep a question open forever either.

    So the veto is now the same one `answered` uses: a reply from someone who can write here.
    Everything else (a "me too", an agent's own diagnostic follow-up, the triage receipt) does not
    hold the issue open, and the closing comment says so and how to reopen.

    The reader is bounded by `_thread_comments` (5 pages), the same bound the delivery path uses. A
    thread where the first 500 comments are all bot receipts and a maintainer replied after that
    would be judged reply-free; measured 2026-12-09 the busiest such thread had 55 comments, so this
    is stated rather than fixed.
    """
    rows = (reader or _thread_comments)(number)
    if rows is None:
        return None
    for row in rows:
        if _is_bot((row.get("user") or {}).get("login")):
            continue
        # The script's own closing comment is posted with the operator's token when it runs from a
        # workstation (`GH_TOKEN=$(gh auth token) python3 scripts/close_settled_intakes.py`), so its
        # author association is OWNER. That receipt says "reply and reopen" — counting it as
        # an answer would make every reopened question permanently unclosable, silently. The marker is
        # already excluded from the answer path (`sync_answered_questions.AUTOMATED_MARKERS`).
        if MARKER in str(row.get("body") or ""):
            continue
        if str(row.get("author_association") or "").upper() in PRIVILEGED_ASSOCIATIONS:
            return True
    return False


def split_stale(result: dict, *, max_stale: int = DEFAULT_MAX_STALE,
                max_reads: int = DEFAULT_MAX_READS, reader=None) -> dict:
    """Verify `stale_question` candidates against their threads, then spend at most `max_stale`.

    Three ways a candidate leaves the close list, and the plan reports each separately because they
    look identical from the outside ("nothing was closed"): someone replied (the rule does not
    apply), the thread could not be read (unknown, not "no reply"), and the daily budget ran out
    (the rule does apply, this run just did not reach it). Collapsing them into one number is how a
    script starts reporting a lie.
    """
    rows = result["close"].get("stale_question") or []
    if not rows:
        return result
    # Reading is the expensive half and it used to be unbounded: `max_stale` limited how many were
    # *closed*, not how many threads were read, and each thread is up to 5 API calls. At 10x the
    # current intake (≈400/day) the 7-day window holds ≈1,400 candidates ≈ 12,000 requests against
    # a token budget of 1,000/hour — the run would hit 403 halfway, every remaining read would fail,
    # and the script would report "0 closable, 0 failed" while the workflow stayed green. So the
    # candidate list is now read oldest-first and capped, and the rest is reported as unread.
    oldest_first = sorted(rows, key=lambda r: (_parse(r.get("created_at")) or datetime.max.replace(tzinfo=UTC),
                                               r["number"]))
    to_read, not_read = oldest_first[:max_reads], oldest_first[max_reads:]
    closable, with_replies, unreadable = [], [], []
    for row in to_read:
        verdict = has_maintainer_reply(row["number"], reader=reader)
        if verdict is None:
            unreadable.append(row)
        elif verdict:
            with_replies.append(row)
        else:
            closable.append(row)
    # Oldest first: the cap is a budget, and spending it on the newest questions would leave the
    # oldest ones — the ones the rule exists for — untouched every run.
    oldest = datetime.max.replace(tzinfo=UTC)
    closable.sort(key=lambda r: (_parse(r.get("created_at")) or oldest, r["number"]))
    selected, over_cap = closable[:max_stale], closable[max_stale:]
    updated = dict(result)
    updated["close"] = dict(result["close"])
    if selected:
        updated["close"]["stale_question"] = selected
    else:
        updated["close"].pop("stale_question", None)
    updated["over_cap"] = over_cap
    updated["with_replies"] = with_replies
    updated["stale_checked"] = len(rows)
    updated["stale_unreadable"] = unreadable
    updated["stale_unread"] = not_read
    updated["max_stale"] = max_stale
    updated["max_reads"] = max_reads
    # Extend rather than replace: `split_verified` may have already put `answered` rows here, and a
    # second pass that overwrote them would silently drop a failed read.
    updated["unreadable"] = list(result.get("unreadable") or []) + unreadable
    if not updated["unreadable"]:
        updated.pop("unreadable", None)
    updated["total"] = sum(len(rows_) for rows_ in updated["close"].values())
    return updated


def _timeline(number: int) -> list[dict] | None:
    """An issue's timeline events, or None when the read failed.

    Two pages of 100. `labels are added` events land early in a thread that is then argued in, so a
    busy issue's newest pages are comments; a bound that never saw the label event would report the
    issue as unmeasured (safe) rather than as expired (unsafe), which is the direction this file
    fails in everywhere else.
    """
    rows: list[dict] = []
    for page in range(1, 3):
        proc = _gh("api", f"repos/{REPO}/issues/{number}/timeline?per_page=100&page={page}")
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


def _non_negative(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {number}")
    return number


def main(argv=None) -> int:
    force_utf8_streams()
    parser = argparse.ArgumentParser(
        description="Close intake issues that have no remaining work (dry run by default)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--apply", action="store_true",
                        help="actually comment and close; without this, only prints the plan")
    parser.add_argument("--json", action="store_true", help="machine-readable plan")
    parser.add_argument("--jsonl", default=None, metavar="PATH",
                        help="read open issues from a file instead of the API (offline review/tests)")
    parser.add_argument("--max-stale", type=_non_negative, default=DEFAULT_MAX_STALE, metavar="N",
                        help="at most N `stale_question` closures per run, oldest first "
                             f"(default {DEFAULT_MAX_STALE}; 0 closes none)")
    parser.add_argument("--max-reads", type=_non_negative, default=DEFAULT_MAX_READS, metavar="N",
                        help="at most N thread reads per run, oldest candidates first "
                             f"(default {DEFAULT_MAX_READS}; the rest are reported as unread)")
    parser.add_argument("--max-window", type=_non_negative, default=DEFAULT_MAX_WINDOW, metavar="N",
                        help="at most N closures per run across the two label windows, oldest label "
                             f"first (default {DEFAULT_MAX_WINDOW}; the rest are reported as skipped)")
    parser.add_argument("--non-question-only", action="store_true", default=False,
                        help="opt-in: move every question-family row (question / type:question / "
                             "needs-answer / stale_question) out of the close plan into "
                             "skipped_question_family; leaves the default cron behavior unchanged")
    parser.add_argument("--closed-question-count", type=_non_negative, default=None, metavar="N",
                        help="known count of closed issues carrying the `question` label "
                             "(offline/test injection; live mode reads it with gh when omitted)")
    parser.add_argument("--closed-question-cap", type=_non_negative,
                        default=DEFAULT_CLOSED_QUESTION_CAP, metavar="N",
                        help="hard cap for closed issues carrying the `question` label "
                             f"(default {DEFAULT_CLOSED_QUESTION_CAP}, below the Worker's "
                             f"{CLOSED_QUESTION_HARD_LIMIT}-issue pagination redline)")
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

    # Order is load-bearing: both clocks are read by `rule_for`, which `plan` calls. Stamping after
    # `plan` (the first version of this change, 2026-12-09) left both fields absent, `isinstance(None,
    # (int, float))` false, and every window silently unevaluated — the run then printed "0 expired"
    # for 132 `needs-info` issues whose labels were 27 days old, which reads exactly like a
    # measurement. `tests/test_close_settled_intakes.py` now drives `main()` end to end for this.
    salvage = ({"candidates": 0, "measured": 0, "unmeasured": 0, "over_cap": 0}
               if args.jsonl else stamp_salvage_age(issues))
    needs_info = ({"candidates": 0, "measured": 0, "unmeasured": 0, "over_cap": 0}
                  if args.jsonl else stamp_needs_info_age(issues))
    result = plan(issues)
    result["salvage"] = salvage
    result["needs_info"] = needs_info
    if args.non_question_only:
        # Before the budget and verify steps: filtered rows must not consume the window/stale
        # budgets or trigger a single thread read, and a non-question batch must never spend the
        # closed-question capacity check on rows it cannot close.
        result = filter_question_family(result)
    # Before the two verify steps, which only remove rows: a budget spent here cannot be un-spent
    # by them, and `cap_windows` keeps `total` consistent for both callers.
    result = cap_windows(result, max_window=args.max_window)
    if args.jsonl:
        # Offline: no thread reads at all. A `stale_question` candidate is therefore *unreadable*
        # rather than closable — printing it as closable would be a claim this run did not check.
        result = split_stale(result, max_stale=args.max_stale, max_reads=args.max_reads,
                             reader=lambda _n: None)
    else:
        # Ask the thread, not the label: `extract_answer` is what the delivery path will run, and an
        # `answered` label it cannot answer from is exactly the defect this step surfaces. Reads
        # only — a dry run still writes nothing.
        result = split_verified(result)
        result = split_stale(result, max_stale=args.max_stale, max_reads=args.max_reads)
    closed_question_count = args.closed_question_count
    has_question_rows = any(
        QUESTION_LABEL in (row.get("labels") or [])
        for rows in result["close"].values() for row in rows
    )
    if has_question_rows and closed_question_count is None and not args.jsonl:
        closed_question_count = fetch_closed_question_count()
        if closed_question_count is None:
            print("! 无法读取已关闭 `question` 数量：按 0 余量保守处理，本次不关闭任何 question 单。",
                  file=sys.stderr)
    result = cap_closed_questions(result, closed_question_count=closed_question_count,
                                  cap=args.closed_question_cap)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get("deferred_for_question_cap"):
            print(f"告警：closed question 容量护栏触发，"
                  f"{len(result['deferred_for_question_cap'])} 条移入 deferred_for_question_cap "
                  f"（已闭 {result.get('closed_question_count')} / 上限 {result.get('closed_question_cap')}）",
                  file=sys.stderr)
    else:
        print(format_plan(result))

    if not args.apply:
        # stderr when `--json`: the hint is prose, and a caller parsing stdout must not have to
        # strip it. Same rule as the rest of this repository's machine-readable modes.
        if result["total"]:
            stream = sys.stderr if args.json else sys.stdout
            print("（dry run — 加 `--apply` 才会真的评论并关闭）", file=stream)
        # A dry run that could not read is still a run that cannot be trusted; the same exit code
        # applies, or the scheduled job would be green exactly when the clock is broken.
        return _read_failure_exit(result)

    closed = apply_plan(result)
    print(f"\nclosed {closed} of {result['total']} planned")
    return _read_failure_exit(result)


def _read_failure_exit(result: dict) -> int:
    """Exit 2 when any thread read failed — for `--apply` runs too.

    A run where the only thing that happened is "every read failed" currently prints 0 and exits 0,
    which is the same output as a day with nothing to close. The workflow then reports green and the
    queue keeps refilling while everyone believes a rule is looking at it. `needs_info_aging.py`
    made the same call for the same reason; this is the second half of it.
    """
    unreadable = len(result.get("unreadable") or [])
    # Label-clock reads fail first under quota pressure (a 403 hits the timeline before the thread),
    # and a run where the clocks were never read prints the same "0 expired" as a run where nothing
    # was due. Both halves have to feed the exit code, or the most likely breakage is the quietest.
    unmeasured = sum(int((result.get(name) or {}).get("unmeasured") or 0)
                     for name in ("salvage", "needs_info"))
    attempted = unreadable + len(result.get("close", {}).get("stale_question") or []) \
        + len(result.get("with_replies") or []) + len(result.get("over_cap") or [])
    if not unreadable and not unmeasured:
        return 0
    if unmeasured:
        print(f"\n{unmeasured} 条窗口无法判定（标签时间或线程读不到）：不能当成「没到期」。",
              file=sys.stderr)
        if unmeasured < 3:
            return 0
        return 2
    # One or two failures are an individual issue (a deleted account's timeline, a thread that 500s);
    # three or more is a credential, a quota or an outage, and that must reach a human. The report
    # always prints the count either way — this only decides whether the *job* goes red.
    if unreadable < 3 and attempted >= unreadable:
        print(f"\n{unreadable} 条线程读不到（{attempted} 条里）：按「未判定」跳过，不当成「没人回」。",
              file=sys.stderr)
        return 0
    print(f"\n{unreadable} of {attempted} thread reads failed：这次**没有**检查完，不能当成「没人回」。",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
