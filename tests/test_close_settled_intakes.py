#!/usr/bin/env python3
"""`close_settled_intakes.py` may only close what has **no remaining work** — prove it refuses.

The script exists because a slice of the open-intake backlog is not a backlog: `answered` issues are
answers that `sync_answered_questions.py` cannot deliver until they are closed (it reads closed
issues only). But a script that closes intake issues is exactly the kind that must be wrong in the
*refusing* direction, so the tests are written as a list of things it may not touch:

* an intake that could still become a lesson (`needs-human-review`), a decision, a bounty, anything
  `ready` — even when it also carries `answered` or `auto-rejected`;
* a `needs-info` issue inside the window, and one whose creation time cannot be parsed;
* a pull request, which shares the issues endpoint.

And the contract that makes it safe to run: **dry run by default**, `--apply` is the only mode that
writes, and a plan that cannot be produced exits 2 rather than reporting "nothing to close".
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import close_settled_intakes as csi  # noqa: E402  (需要先插入仓库根目录)

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def issue(number, *labels, days_ago=10, title="t"):
    when = (NOW - timedelta(days=days_ago)).isoformat().replace("+00:00", "Z")
    return {"number": number, "title": title, "created_at": when,
            "labels": [{"name": name} for name in labels]}


# ── the three rules ─────────────────────────────────────────────────────────────────────────

def test_auto_rejected_is_settled():
    result = csi.plan([issue(1, "intake", "auto-rejected")], now=NOW)
    assert [r["number"] for r in result["close"]["auto-rejected"]] == [1]


def test_answered_is_settled_because_closure_is_what_delivers_it():
    """The reason this rule exists is a delivery path, not tidiness."""
    result = csi.plan([issue(2, "question", "answered")], now=NOW)
    assert [r["number"] for r in result["close"]["answered"]] == [2]


# ── what it may never touch ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("guard", sorted(csi.NEVER_CLOSE))
def test_a_guarded_label_wins_over_every_rule(guard):
    """Even `answered`: a `needs-human-review` issue still expects a lesson from it."""
    row = issue(10, guard, "answered", "auto-rejected", "needs-info", days_ago=99)
    result = csi.plan([row], now=NOW)
    assert result["total"] == 0, f"{guard} must block every closing rule"
    assert result["kept_by_guard"] == 1


def test_a_pull_request_is_not_an_issue():
    pr = issue(11, "answered")
    pr["pull_request"] = {"url": "x"}
    result = csi.plan([pr], now=NOW)
    assert result["examined"] == 0 and result["total"] == 0


def test_a_plain_intake_with_no_settled_label_stays_open():
    assert csi.plan([issue(12, "intake", "needs-human-review")], now=NOW)["total"] == 0


# ── the plan itself ─────────────────────────────────────────────────────────────────────────

def test_the_plan_counts_what_it_examined():
    rows = [issue(20, "auto-rejected"), issue(21, "answered"), issue(22, "intake"),
            issue(23, "needs-human-review")]
    result = csi.plan(rows, now=NOW)
    assert result["examined"] == 4
    assert result["total"] == 2
    assert sum(len(v) for v in result["close"].values()) == result["total"]


def test_the_plan_is_sorted_so_two_runs_agree():
    rows = [issue(31, "answered"), issue(30, "answered"), issue(29, "answered")]
    result = csi.plan(rows, now=NOW)
    assert [r["number"] for r in result["close"]["answered"]] == [29, 30, 31]


def test_the_text_plan_prints_the_reason_with_the_list():
    result = csi.plan([issue(40, "answered", title="how do I X")], now=NOW)
    text = csi.format_plan(result)
    assert "#40" in text and "deliver" in text
    assert "would close     : 1" in text


def test_an_empty_plan_says_so_without_implying_failure():
    text = csi.format_plan(csi.plan([issue(41, "intake")], now=NOW))
    assert "没有可关的" in text


# ── the CLI contract ────────────────────────────────────────────────────────────────────────

def _write(tmp_path, rows):
    path = tmp_path / "rows.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def test_a_dry_run_writes_nothing_and_says_so(tmp_path, capsys, monkeypatch):
    calls = []
    monkeypatch.setattr(csi, "_gh", lambda *a: calls.append(a) or type("P", (), {"returncode": 0})())
    path = _write(tmp_path, [issue(50, "answered")])
    assert csi.main(["--jsonl", str(path)]) == 0
    out = capsys.readouterr().out
    assert "dry run" in out
    assert calls == [], "`--jsonl` is offline: no API call at all, read or write"
    writes = [a for a in calls if "-X" in a or "-f" in a]
    assert writes == [], "a dry run must never write"


def test_jsonl_input_requires_no_network(tmp_path, capsys):
    path = _write(tmp_path, [issue(51, "auto-rejected"), issue(52, "intake")])
    assert csi.main(["--jsonl", str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total"] == 1
    assert payload["close"]["auto-rejected"][0]["number"] == 51


def test_a_missing_file_is_cannot_tell_not_nothing_to_close(tmp_path, capsys):
    code = csi.main(["--jsonl", str(tmp_path / "absent.json")])
    assert code == 2
    err = capsys.readouterr().err
    assert "不知道" in err, "an unreadable list must not read as an empty one"


# ── the label is not the answer (measured 2026-12-06) ─────────────────────────────────────────
#
# 9 of the 28 issues carrying `answered` had **no comment from anyone but the triage bot**. Closing
# on the label would deliver nothing and close a question nobody answered, so the plan is verified
# against the thread before it is either printed or acted on.

@pytest.mark.parametrize("association,expected", [
    ("OWNER", True), ("MEMBER", True), ("COLLABORATOR", True),
    ("CONTRIBUTOR", False), ("NONE", False), ("FIRST_TIME_CONTRIBUTOR", False),
])
def test_only_an_account_with_write_access_counts_as_the_answer(association, expected):
    """The delivery path's fallback accepts any long comment; this gate asks whose it is.

    Measured 2026-12-06: 9 of the 28 `answered` issues had their answer extracted from a bystander
    (`2lll5`, `zsxh1990`), not from the maintainer. Closing those would serve a stranger's remark to
    the reporter as the answer.
    """
    assert (association in csi.PRIVILEGED_ASSOCIATIONS) is expected


def test_split_verified_moves_unanswered_labels_out_of_the_close_list():
    result = {"examined": 3, "total": 2, "kept_by_guard": 0,
              "close": {"answered": [{"number": 1, "title": "a"}, {"number": 2, "title": "b"}]}}
    answers = {1: True, 2: False}
    original = csi.deliverable_answer
    csi.deliverable_answer = lambda number, body="": answers.get(number)
    try:
        updated = csi.split_verified(result)
    finally:
        csi.deliverable_answer = original
    assert [r["number"] for r in updated["close"]["answered"]] == [1]
    assert [r["number"] for r in updated["unverified"]] == [2]
    assert updated["total"] == 1


def test_split_verified_keeps_a_failed_read_out_of_both_lists():
    """`None` is not `False`: an unreadable thread must not be reported as 'nobody answered'."""
    result = {"examined": 1, "total": 1, "kept_by_guard": 0,
              "close": {"answered": [{"number": 3, "title": "c"}]}}
    original = csi.deliverable_answer
    csi.deliverable_answer = lambda number, body="": None
    try:
        updated = csi.split_verified(result)
    finally:
        csi.deliverable_answer = original
    assert "answered" not in updated["close"]
    assert [r["number"] for r in updated["unreadable"]] == [3]
    assert updated.get("unverified") == []


# ── a closing receipt is not an answer (measured 2026-12-06) ──────────────────────────────────
#
# The first `--apply` closed 12 answered questions with an explanatory comment. `extract_answer`'s
# fallback takes the **last long non-bot comment**, which was that receipt — so `me_inbox` began
# serving "Closed as answered. The answer above is now delivered…" as the maintainer's answer, and
# the real answer was overwritten in D1. The marker below is registered in `AUTOMATED_MARKERS`, which
# is the delivery path's own exclusion list, rather than inventing a second one.

def test_our_closing_comment_is_not_extractable_as_the_answer():
    from scripts.sync_answered_questions import extract_answer

    rows = [
        {"id": 1, "user": {"login": "Ikalus1988"}, "author_association": "OWNER",
         "body": "## ✅ Answered\n\nThe real answer, long enough that the fallback would accept it."},
        {"id": 2, "user": {"login": "Ikalus1988"}, "author_association": "OWNER",
         "body": csi.MARKER + "\n\nClosed as **answered**. The answer above is now delivered…"},
    ]
    answer, _created, comment_id = extract_answer(rows)
    assert comment_id == 1, (
        "the closing receipt was extracted as the answer — `close-settled-intakes` must stay in "
        "sync_answered_questions.AUTOMATED_MARKERS or every closure rewrites the stored answer")
    assert answer and "real answer" in answer


def test_the_marker_the_script_posts_is_the_one_the_extractor_ignores():
    """Two constants in two files; if they drift, closures silently rewrite answers again."""
    from scripts.sync_answered_questions import AUTOMATED_MARKERS

    assert csi.MARKER in AUTOMATED_MARKERS


def test_a_stale_needs_answer_does_not_block_an_answered_issue():
    """`needs-answer` is applied at intake and never removed, so it coexists with `answered`.

    Measured 2026-12-06 on every one of the 12 answered-and-open issues (#2166, #2169, …): each
    carried `needs-answer` **and** `answered`. Treating the stale label as "work is pending" would
    have made the rule fire on nothing, so the later state wins — and the label wants cleaning up,
    which this script deliberately does not do.
    """
    result = csi.plan([issue(60, "question", "needs-answer", "answered")], now=NOW)
    assert [r["number"] for r in result["close"]["answered"]] == [60]


# ── stale questions: closed so the open list means live work, not because they were rejected ──
#
# The 2026-12-09 hand sweep closed 29 of these. A rule is what stops the pile refilling: the
# 7-day boundary promotes ~10 questions a week, so without one the same tidy-up is done again next
# month and owned by nobody. The safety argument is #6504 — the digest renders from the D1 `pending`
# rows, so a closed question keeps its row in #2284 until it is answered.

def question(number, days_ago, *labels, title="[Question] how do I X"):
    return issue(number, *labels, days_ago=days_ago, title=title)


def reader(replies=None):
    """A stand-in for `_thread_comments`: `{}` means every thread is empty, not unreadable."""
    table = replies or {}

    def read(number):
        return table.get(number, [])

    return read


def comment(login, body="something", association="NONE"):
    """A thread comment. `association` is GitHub's `author_association` for the author."""
    return {"user": {"login": login}, "body": body, "author_association": association}


def test_a_stale_unanswered_question_is_selected():
    result = csi.split_stale(csi.plan([question(70, 45)], now=NOW), reader=reader())
    assert [r["number"] for r in result["close"]["stale_question"]] == [70]


def test_a_question_inside_the_window_stays_open():
    """The configured window is the boundary; one day inside it is not the rule's business."""
    result = csi.split_stale(
        csi.plan([question(71, max(1, csi.STALE_QUESTION_DAYS - 1))], now=NOW), reader=reader())
    assert result["total"] == 0


def test_an_unparseable_creation_time_is_not_a_passed_deadline():
    row = question(72, 45)
    row["created_at"] = "not a date"
    assert csi.plan([row], now=NOW)["total"] == 0


def test_the_title_marker_is_matched_case_insensitively():
    result = csi.plan([question(73, 45, title="[question] lower-case")], now=NOW)
    assert [r["number"] for r in result["close"]["stale_question"]] == [73]


def test_a_non_question_title_is_never_selected():
    """`[Lesson]` submissions and `[Bug]` reports are not questions and have their own owners."""
    result = csi.plan([question(74, 45, title="[Lesson] a crash and its fix")], now=NOW)
    assert result["total"] == 0


def test_a_maintainer_reply_keeps_a_stale_question_open():
    live = {75: [comment("github-actions[bot]"),
                 comment("Ikalus1988", "looking at this", association="MEMBER")]}
    result = csi.split_stale(csi.plan([question(75, 45)], now=NOW), reader=reader(live))
    assert result["total"] == 0
    assert [r["number"] for r in result["with_replies"]] == [75], (
        "an answer from someone with write access ends this rule's business; the issue must appear "
        "as refused, not disappear")


def test_a_bystander_reply_does_not_keep_a_stale_question_open():
    """Owner's call, 2026-12-09: an unanswered question is what a visitor sees.

    `me too` is engagement, not an answer — the delivery path would not turn it into one — so it
    cannot hold a question open on the public list forever. Measured 2026-12-09: the 15 candidates
    the old rule refused were refused only because *somebody* had commented.
    """
    live = {75: [comment("github-actions[bot]"), comment("zsxh1990", "same problem here")]}
    result = csi.split_stale(csi.plan([question(75, 45)], now=NOW), reader=reader(live))
    assert [r["number"] for r in result["close"]["stale_question"]] == [75]
    assert not result.get("with_replies")


def test_bot_comments_are_not_replies():
    """The autopilot receipts are posted by `github-actions[bot]`; they are not an answer."""
    bots = {76: [comment("github-actions[bot]"), comment("dependabot[bot]")]}
    result = csi.split_stale(csi.plan([question(76, 45)], now=NOW), reader=reader(bots))
    assert [r["number"] for r in result["close"]["stale_question"]] == [76]


def test_a_comment_from_a_deleted_account_is_not_an_answer():
    """No author ⇒ no `author_association` ⇒ not someone who can answer here.

    This is the direction change of 2026-12-09: the veto is the delivery path's own ("can this
    account write here?"), so a comment with no author is a comment that cannot become an answer.
    """
    rows = {77: [{"body": "gone", "user": None}]}
    result = csi.split_stale(csi.plan([question(77, 45)], now=NOW), reader=reader(rows))
    assert [r["number"] for r in result["close"]["stale_question"]] == [77]


def test_an_unreadable_thread_is_neither_closed_nor_called_unanswered():
    result = csi.split_stale(csi.plan([question(78, 45)], now=NOW),
                             reader=reader({78: None}))
    assert result["total"] == 0
    assert [r["number"] for r in result["stale_unreadable"]] == [78]
    assert [r["number"] for r in result["unreadable"]] == [78]
    assert result["with_replies"] == []


@pytest.mark.parametrize("guard", sorted(csi.NEVER_CLOSE))
def test_the_stale_rule_never_overrides_a_guard_label(guard):
    row = question(79, 99, guard)
    result = csi.plan([row], now=NOW)
    assert result["total"] == 0 and result["kept_by_guard"] == 1


# ── the daily budget ───────────────────────────────────────────────────────────────────────
#
# Closing several hundred issues in one sweep is an unreviewable blast radius, so `--max-stale`
# (default 40) is the ceiling. The cap is only honest if the plan says *how many* it left behind.

def test_the_cap_takes_the_oldest_questions_and_reports_the_rest():
    rows = [question(80, 40), question(81, 60), question(82, 50), question(83, 70)]
    result = csi.split_stale(csi.plan(rows, now=NOW), max_stale=2, reader=reader())
    assert [r["number"] for r in result["close"]["stale_question"]] == [83, 81], (
        "the budget must be spent oldest-first, not on whatever the API listed first")
    assert [r["number"] for r in result["over_cap"]] == [82, 80]
    assert result["total"] == 2 and result["stale_checked"] == 4

    text = csi.format_plan(result)
    assert "候选 4 条" in text, "the plan must say how many candidates were examined"
    assert "这次关 2 条" in text and "超额度跳过 2 条" in text
    assert "#82" in text and "#80" in text, "rows over the cap are named, not just counted"


def test_two_eligible_rows_and_no_cap_hit_say_so_without_naming_a_skip():
    rows = [question(84, 40), question(85, 60)]
    result = csi.split_stale(csi.plan(rows, now=NOW), max_stale=40, reader=reader())
    text = csi.format_plan(result)
    assert [r["number"] for r in result["close"]["stale_question"]] == [85, 84]
    assert "超额度跳过 0 条" in text and result["over_cap"] == []


def test_max_stale_zero_closes_nothing_and_says_why():
    result = csi.split_stale(csi.plan([question(86, 45)], now=NOW), max_stale=0, reader=reader())
    assert result["total"] == 0
    assert [r["number"] for r in result["over_cap"]] == [86]


def test_the_closing_comment_promises_the_digest_still_tracks_it():
    """The comment is the only thing the reporter reads; it must carry the argument for why this is
    not a rejection (the D1 `pending` population from #6504, the living digest #2284)."""
    comment_text = csi.RULES["stale_question"][1]
    assert "#2284" in comment_text and "#6504" in comment_text
    assert "not" in comment_text and "answer" in comment_text


# ── the CLI: reads on a dry run, writes only with `--apply` ──────────────────────────────────

def test_a_stale_dry_run_reads_threads_and_writes_nothing(monkeypatch, capsys):
    calls: list[tuple] = []

    class Proc:
        returncode = 0
        stdout = "[]"
        stderr = ""

    monkeypatch.setattr(csi, "fetch_open", lambda: [question(90, 45), question(91, 45)])
    monkeypatch.setattr(csi, "_gh", lambda *a: calls.append(a) or Proc())
    assert csi.main([]) == 0
    out = capsys.readouterr().out
    assert "would close     : 2" in out
    assert "dry run" in out
    writes = [a for a in calls if "-X" in a or "-f" in a]
    assert writes == [], f"a dry run must never write: {writes}"


def test_an_offline_jsonl_run_does_not_claim_a_stale_question_is_closable(tmp_path, capsys):
    """`--jsonl` reads no threads, so 'no reply' is unknown — not 'nobody replied'."""
    path = _write(tmp_path, [question(92, 45)])
    assert csi.main(["--jsonl", str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total"] == 0
    assert [r["number"] for r in payload["unreadable"]] == [92]


def test_max_stale_must_be_a_non_negative_integer():
    with pytest.raises(SystemExit):
        csi.main(["--max-stale", "-1"])


# ── `salvage_expired`: the one guard with a clock ────────────────────────────────────────────
#
# `needs-salvage` means "this rejected intake might still be rescued", which is a window. Leaving it
# on forever is how `needs-human-review` became a parking lot (221 issues, median 25 days, longest
# 71). The window is measured from the **label's** timestamp: `created_at` fires immediately on an
# old issue that was rejected yesterday, and `updated_at` never fires on a thread people comment on.


def salvaged(number, age_days, *extra, touched=False):
    row = issue(number, "auto-rejected", "needs-salvage", *extra, days_ago=200)
    row["_salvage_label_age_days"] = age_days
    row["_salvage_touched"] = touched
    return row


@pytest.mark.parametrize("age,closes", [
    (0, False),
    (csi.SALVAGE_LABEL_DAYS - 0.1, False),
    (float(csi.SALVAGE_LABEL_DAYS), False),
    (csi.SALVAGE_LABEL_DAYS + 0.5, True),
    (90, True),
])
def test_the_salvage_window_is_measured_from_the_label(age, closes):
    result = csi.plan([salvaged(1, age)], now=NOW)
    assert ("salvage_expired" in result["close"]) is closes, (
        f"label age {age}d must {'close' if closes else 'keep'} the issue — the boundary is the "
        f"label's own timestamp, and {csi.SALVAGE_LABEL_DAYS} days is the window")


def test_an_unmeasured_label_age_is_not_a_passed_deadline():
    """A failed timeline read must keep the issue open: 'unknown' is not 'expired'."""
    result = csi.plan([salvaged(2, None)], now=NOW)
    assert result["total"] == 0 and result["kept_by_guard"] == 1


@pytest.mark.parametrize("guard", sorted(csi.NEVER_CLOSE - {csi.SALVAGE_LABEL}))
def test_the_salvage_window_does_not_override_the_other_guards(guard):
    """Only `needs-salvage` has an expiry. `decision`, `bounty`, `keep` … are permanent statements."""
    result = csi.plan([salvaged(3, 90, guard)], now=NOW)
    assert result["total"] == 0, f"{guard} must still win over an expired salvage window"


def test_salvage_label_age_uses_the_newest_label_event():
    labelled = lambda when, name="needs-salvage": {  # noqa: E731
        "event": "labeled", "label": {"name": name}, "created_at": when}
    rows = [
        labelled("2026-11-01T00:00:00Z"),
        labelled("2026-12-04T12:00:00Z", "auto-rejected"),
        labelled("2026-11-20T00:00:00Z"),          # re-applied later: the newest wins
    ]
    age = csi.salvage_label_age(1, reader=lambda _n: rows)
    # The clock is the module's own (`_now`), so the expectation is computed the same way rather
    # than hardcoded — a test that pins the wall clock starts failing on its own.
    expected = (datetime.now(UTC) - datetime(2026, 11, 20, tzinfo=UTC)).total_seconds() / 86400
    assert age is not None and abs(age - expected) < 0.01, (
        f"expected {expected:.2f} days since the newest `needs-salvage` event, got {age}")


def test_salvage_label_age_is_unknown_when_the_event_is_missing_or_unreadable():
    assert csi.salvage_label_age(1, reader=lambda _n: None) is None, "a failed read is unknown"
    assert csi.salvage_label_age(1, reader=lambda _n: [{"event": "commented"}]) is None, (
        "the label is on the issue but absent from the timeline — unknown, not old")
    assert csi.salvage_label_age(1, reader=lambda _n: [
        {"event": "labeled", "label": {"name": "needs-salvage"}, "created_at": "not a date"}
    ]) is None


def test_stamp_salvage_age_caps_the_lookups_and_reports_what_it_did_not_read():
    rows = [issue(n, "auto-rejected", "needs-salvage") for n in (10, 11, 12)]
    reader = lambda _n: []                      # noqa: E731 — every read yields "unknown"
    report = csi.stamp_salvage_age(rows, reader=reader, limit=2)
    assert report["candidates"] == 3 and report["unmeasured"] == 3 and report["over_cap"] == 1
    assert all(row["_salvage_label_age_days"] is None for row in rows)


def test_the_plan_says_how_the_salvage_window_was_measured():
    result = csi.plan([salvaged(4, 40), salvaged(5, 3)], now=NOW)
    result["salvage"] = {"candidates": 2, "measured": 2, "unmeasured": 0, "over_cap": 0, "touched": 0}
    text = csi.format_plan(result)
    assert "标签时间戳" in text and "候选 2 条" in text
    assert "#4" in text and "#5" not in text, "only the expired one belongs in the close list"


def test_the_digest_delegates_to_this_script_instead_of_its_own_clock():
    """Two closers with two clocks disagreed (and one crashed). There is one mechanism now."""
    workflow = (REPO / ".github" / "workflows" / "intake-salvage-digest.yml").read_text(encoding="utf-8")
    assert "datetime.now() - timedelta" not in workflow, (
        "the digest grew its own close-after-window step again — that one compared a naive "
        "`datetime.now()` with an aware `createdAt` and crashed on every run for months")
    assert "gh issue close" not in workflow, (
        "closing belongs to close_settled_intakes.py, which carries the guard list and the marker")
# ── the read budget: 10x the intake must not turn into a silent no-op ────────────────────────────
#
# `--max-stale` bounds closures; it never bounded *reads*, and a read is up to 5 API calls. At 10x
# volume the candidate list would exhaust the token budget mid-run, every remaining read would fail,
# and the script would print "0 closable" while the workflow stayed green.


def test_reads_are_capped_and_the_rest_are_reported_as_unread():
    rows = [question(90 + i, 45 + i) for i in range(10)]
    result = csi.split_stale(csi.plan(rows, now=NOW), max_stale=10, max_reads=4, reader=reader())
    assert len(result["close"]["stale_question"]) == 4
    assert len(result["stale_unread"]) == 6
    assert result["stale_checked"] == 10
    # Oldest first: the run must spend its reads where the rule is aimed, not on whatever arrived last.
    assert [r["number"] for r in result["close"]["stale_question"]] == [99, 98, 97, 96]
    text = csi.format_plan(result)
    assert "没读" in text and "max-reads 4" in text


def test_a_systemic_read_failure_makes_the_run_exit_two():
    """`0 closed` and `could not check` must not look the same to a scheduler.

    Three or more unreadable threads is a credential/quota/outage signal; one is an individual
    thread (a deleted account, a 500 on one page) and is reported without failing the job.
    """
    rows = [question(95 + i, 45) for i in range(4)]
    result = csi.split_stale(csi.plan(rows, now=NOW), reader=lambda _n: None)
    assert len(result["unreadable"]) == 4
    assert csi._read_failure_exit(result) == 2


def test_one_unreadable_thread_is_reported_without_failing_the_job():
    rows = [question(95, 45), question(96, 45)]
    result = csi.split_stale(csi.plan(rows, now=NOW),
                             reader=lambda n: None if n == 95 else [])
    assert len(result["unreadable"]) == 1
    assert csi._read_failure_exit(result) == 0


def test_a_clean_run_exits_zero():
    rows = [question(96, 45)]
    result = csi.split_stale(csi.plan(rows, now=NOW), reader=reader())
    assert csi._read_failure_exit(result) == 0


# ── `needs_info_expired`: the same clock, for the other reporter-blocked queue ───────────────────
#
# 132 issues were waiting on their reporter on 2026-12-09 and the oldest label was 27 days old, so the
# queue had no exit and no deadline: it could only grow. "waiting" is not a state a visitor can tell
# apart from "ignored", which is why this rule exists (owner, 2026-12-09).


def waiting(number, age_days, *extra, touched=False):
    row = issue(number, NEEDS_INFO, *extra, days_ago=200)
    row["_needs_info_label_age_days"] = age_days
    row["_needs_info_touched"] = touched
    return row


NEEDS_INFO = csi.NEEDS_INFO_LABEL


@pytest.mark.parametrize("age,closes", [
    (0, False),
    (csi.NEEDS_INFO_LABEL_DAYS - 0.1, False),
    (float(csi.NEEDS_INFO_LABEL_DAYS), False),
    (csi.NEEDS_INFO_LABEL_DAYS + 0.5, True),
])
def test_the_needs_info_window_is_measured_from_the_label(age, closes):
    result = csi.plan([waiting(11, age)], now=NOW)
    assert ("needs_info_expired" in result["close"]) is closes


def test_needs_info_with_no_readable_label_time_stays_open():
    result = csi.plan([waiting(12, None)], now=NOW)
    assert result["total"] == 0


# ── both labels on one issue: needs-info's 14-day promise is honored first ───────────────────────
#
# Measured 2026-12-12: 136 of 136 open `needs-info` issues also carry `needs-salvage`, because the
# conversion path adds the salvage labels to the same stalls it asked the reporter about. The
# `needs-salvage` branch returned first, so the clock `docs/maintainer/intake-triage.md` promises
# could never fire for the whole queue. After the 2026-12-17 shrink, unresolved needs-info must wait
# its full 14-day clock instead of being closed early by the 7-day salvage window.


def dual(number, info_age, salvage_age, *, info_touched=False, salvage_touched=False):
    row = issue(number, csi.SALVAGE_LABEL, NEEDS_INFO, "auto-rejected", days_ago=200)
    row["_needs_info_label_age_days"] = info_age
    row["_needs_info_touched"] = info_touched
    row["_salvage_label_age_days"] = salvage_age
    row["_salvage_touched"] = salvage_touched
    return row


def test_needs_info_expiry_names_its_own_rule():
    """When needs-info matures it closes as needs_info_expired, not as a salvage rejection."""
    result = csi.plan([dual(21, 31.5, 3)], now=NOW)
    assert [r["number"] for r in result["close"].get("needs_info_expired", [])] == [21]
    assert "salvage_expired" not in result["close"], (
        "the row must be counted once, under the clock that matured first")


def test_a_needs_info_promise_is_not_truncated_by_the_shorter_salvage_window():
    result = csi.plan([dual(22, csi.NEEDS_INFO_LABEL_DAYS - 1, 31.5)], now=NOW)
    assert result["total"] == 0
    assert "salvage_expired" not in result["close"] and "needs_info_expired" not in result["close"]


def test_neither_window_due_keeps_the_row_and_it_does_not_fall_through():
    """An unmatched salvage row must not be swept up by `auto-rejected` or `stale_question`."""
    row = dual(23, csi.NEEDS_INFO_LABEL_DAYS - 1, csi.SALVAGE_LABEL_DAYS - 1)
    result = csi.plan([row], now=NOW)
    assert result["total"] == 0


def test_after_the_needs_info_ask_is_answered_the_salvage_clock_can_act():
    """Once a human answers the needs-info ask, the 14-day promise no longer blocks salvage."""
    result = csi.plan([dual(24, 40, 31.5, info_touched=True, salvage_touched=False)], now=NOW)
    assert [r["number"] for r in result["close"].get("salvage_expired", [])] == [24], (
        "closing it is what `salvage_expired`'s own comment says happens (`no reply since the "
        "label`); the needs-info receipt would have been false")
    assert "needs_info_expired" not in result["close"]


@pytest.mark.parametrize("guard", sorted(csi.NEVER_CLOSE))
def test_needs_info_expiry_does_not_override_a_guard(guard):
    row = issue(13, NEEDS_INFO, guard, days_ago=200)
    row["_needs_info_label_age_days"] = 90
    assert csi.plan([row], now=NOW)["total"] == 0


def test_the_label_age_reader_works_for_any_label():
    """One clock implementation, two queues — not two copies that can drift."""
    events = lambda when, name: {"event": "labeled", "label": {"name": name}, "created_at": when}  # noqa: E731
    rows = [events("2026-11-01T00:00:00Z", "needs-info"),
            events("2026-11-20T00:00:00Z", "needs-salvage")]
    assert csi.label_age(1, label="needs-info", reader=lambda _n: rows) is not None
    assert csi.label_age(1, label="needs-salvage", reader=lambda _n: rows) is not None
    # A label that is absent from the timeline is unknown, not "old".
    assert csi.label_age(1, label="decision", reader=lambda _n: rows) is None


# ── the two windows must not fire on a thread somebody touched ──────────────────────────────────
#
# Both closing comments promise the same thing — "nobody improved it" / "the ask went unanswered" —
# and until 2026-12-09 neither rule checked. An author adding `## Root Cause` is a *body edit*, which
# does not re-trigger `intake-auto-review`, so the label stays on and day 31 closed a report that had
# been fixed. The window is a window on silence, not on the label.


@pytest.mark.parametrize("factory,rule", [(salvaged, "salvage_expired"), (waiting, "needs_info_expired")])
@pytest.mark.parametrize("touched,closes", [(False, True), (True, False), (None, False)])
def test_a_touched_or_unreadable_thread_never_closes(factory, rule, touched, closes):
    row = factory(31, 45, touched=touched)
    result = csi.plan([row], now=NOW)
    assert (rule in result["close"]) is closes, (
        f"{rule} with touched={touched!r} must {'close' if closes else 'stay open'} — the comment it "
        f"posts asserts nobody touched it, and None means we could not look")


def test_touched_since_reads_a_human_reply_and_nothing_else():
    """`updated_at` was measured on 2026-12-11 and removed: it reads our own label sweeps.

    The rehearsal of the first `needs-info` expiry found a bulk label write at 2026-12-11T00:54–00:56Z
    had bumped `updated_at` on **135 of 135** open `needs-info` issues without leaving a single
    timeline event. Counting that as "someone touched it" made the plan print "touched 87" (which
    reads like 87 reporters answering) and made both windows close **zero** issues forever.
    """
    applied = datetime(2026, 11, 1, tzinfo=UTC)
    quiet = {"number": 1, "updated_at": "2026-11-01T00:00:10Z"}
    assert csi.touched_since(quiet, applied, reader=lambda _n: []) is False
    # A silent label write (the measured shape): `updated_at` moved, the thread did not.
    bumped = {"number": 2, "updated_at": "2026-12-11T00:56:21Z"}
    assert csi.touched_since(bumped, applied, reader=lambda _n: []) is False, (
        "`updated_at` alone is not evidence — a label write that changes nothing still bumps it")
    replied = lambda _n: [{"user": {"login": "someone"}, "body": "fixed it",  # noqa: E731
                           "created_at": "2026-11-02T00:00:00Z", "author_association": "NONE"}]
    assert csi.touched_since(quiet, applied, reader=replied) is True
    bot = lambda _n: [{"user": {"login": "github-actions[bot]"}, "body": "receipt",  # noqa: E731
                       "created_at": "2026-11-02T00:00:00Z"}]
    assert csi.touched_since(quiet, applied, reader=bot) is False, (
        "the triage bot comments on every intake minutes after the label; counting it would make the "
        "window report a 100% reply rate")
    assert csi.touched_since(quiet, applied, reader=lambda _n: None) is None, (
        "a failed thread read is not 'untouched'")


@pytest.mark.parametrize("association", ["OWNER", "MEMBER", "COLLABORATOR"])
def test_touched_since_ignores_maintainer_side_comments(association):
    applied = datetime(2026, 11, 1, tzinfo=UTC)
    row = {"number": 1}
    rows = [{"user": {"login": "Ikalus1988"}, "author_association": association,
             "body": "please add the root cause", "created_at": "2026-11-02T00:00:00Z"}]
    assert csi.touched_since(row, applied, reader=lambda _n: rows) is False


@pytest.mark.parametrize("marker", ["<!-- needs-root-cause -->", "<!-- misakanet-intake-triage -->"])
def test_touched_since_ignores_the_ask_template_markers(marker):
    applied = datetime(2026, 11, 1, tzinfo=UTC)
    row = {"number": 1}
    rows = [{"user": {"login": "reporter"}, "author_association": "NONE",
             "body": f"{marker}\nAdd a `## Root Cause`.", "created_at": "2026-11-02T00:00:00Z"}]
    assert csi.touched_since(row, applied, reader=lambda _n: rows) is False


# ── the issue's own author is not a maintainer-side reply ──────────────────────────────────────
#
# MCP intakes are filed by Ikalus1988 (OWNER), so the old blanket skip for PRIVILEGED_ASSOCIATIONS
# ignored the owner's own supplementary reply. That made touched_since return False and the 7d/14d
# shrinking windows closed the intake while its author was still supplying information. Only the
# author's own login is exempt; a maintainer answering somebody else's question stays ignored here
# (has_maintainer_reply answers that separate question for stale_question).


def owner_intake():
    return {"number": 6728, "user": {"login": "Ikalus1988"},
            "author_association": "OWNER"}


def test_touched_since_counts_owner_supplement_on_owner_filed_mcp_intake():
    applied = datetime(2026, 11, 1, tzinfo=UTC)
    rows = [{"user": {"login": "Ikalus1988"}, "author_association": "OWNER",
             "body": "补充：复现环境是 Windows + Python 3.12",
             "created_at": "2026-11-02T00:00:00Z"}]
    assert csi.touched_since(owner_intake(), applied, reader=lambda _n: rows) is True


@pytest.mark.parametrize("created_at,expected", [
    ("2026-10-31T23:59:59Z", False),
    ("2026-11-01T00:00:00Z", False),
    ("2026-11-01T00:00:01Z", True),
])
def test_touched_since_owner_followup_respects_the_applied_boundary(created_at, expected):
    applied = datetime(2026, 11, 1, tzinfo=UTC)
    rows = [{"user": {"login": "Ikalus1988"}, "author_association": "OWNER",
             "body": "补充信息", "created_at": created_at}]
    assert csi.touched_since(owner_intake(), applied, reader=lambda _n: rows) is expected


def test_touched_since_ignores_owner_answering_someone_elses_issue():
    """The owner as maintainer-answerer on a reporter's issue must not count as reporter touched."""
    applied = datetime(2026, 11, 1, tzinfo=UTC)
    reporter_issue = {"number": 6730, "user": {"login": "zsxh1990"},
                      "author_association": "NONE"}
    rows = [{"user": {"login": "Ikalus1988"}, "author_association": "OWNER",
             "body": "please add the root cause", "created_at": "2026-11-02T00:00:00Z"}]
    assert csi.touched_since(reporter_issue, applied, reader=lambda _n: rows) is False


@pytest.mark.parametrize("association", ["MEMBER", "COLLABORATOR"])
def test_touched_since_ignores_member_or_collaborator_on_someone_elses_issue(association):
    applied = datetime(2026, 11, 1, tzinfo=UTC)
    reporter_issue = {"number": 6731, "user": {"login": "zsxh1990"},
                      "author_association": "NONE"}
    rows = [{"user": {"login": "maintainer"}, "author_association": association,
             "body": "a maintainer note", "created_at": "2026-11-02T00:00:00Z"}]
    assert csi.touched_since(reporter_issue, applied, reader=lambda _n: rows) is False


@pytest.mark.parametrize("association", ["OWNER", "MEMBER", "COLLABORATOR"])
def test_touched_since_counts_a_privileged_author_on_their_own_issue(association):
    applied = datetime(2026, 11, 1, tzinfo=UTC)
    own_issue = {"number": 6732, "user": {"login": "author-login"}}
    rows = [{"user": {"login": "author-login"}, "author_association": association,
             "body": "my own follow-up", "created_at": "2026-11-02T00:00:00Z"}]
    assert csi.touched_since(own_issue, applied, reader=lambda _n: rows) is True


def test_touched_since_owner_issue_still_ignores_bots_ask_markers_and_unreadable_threads():
    applied = datetime(2026, 11, 1, tzinfo=UTC)
    bot_rows = [{"user": {"login": "github-actions[bot]"}, "author_association": "NONE",
                 "body": "automated receipt", "created_at": "2026-11-02T00:00:00Z"}]
    assert csi.touched_since(owner_intake(), applied, reader=lambda _n: bot_rows) is False
    ask_rows = [{"user": {"login": "Ikalus1988"}, "author_association": "OWNER",
                 "body": "<!-- misakanet-intake-triage -->\nAdd a root cause",
                 "created_at": "2026-11-02T00:00:00Z"}]
    assert csi.touched_since(owner_intake(), applied, reader=lambda _n: ask_rows) is False
    assert csi.touched_since(owner_intake(), applied, reader=lambda _n: None) is None


def test_owner_filed_needs_info_intake_survives_owner_supplement_end_to_end():
    """The reported bug: an OWNER-filed MCP intake with an OWNER supplement must not close."""
    applied = datetime.now(UTC) - timedelta(days=40)
    applied_text = applied.isoformat().replace("+00:00", "Z")
    row = issue(6728, "needs-info", days_ago=40)
    row["user"] = {"login": "Ikalus1988"}
    timeline = lambda _n: [{"event": "labeled", "label": {"name": "needs-info"},  # noqa: E731
                           "created_at": applied_text}]
    thread = lambda _n: [  # noqa: E731
        {"user": {"login": "Ikalus1988"}, "author_association": "OWNER",
         "body": "补充复现环境", "created_at": datetime.now(UTC).isoformat()}]
    report = csi.stamp_needs_info_age([row], reader=timeline, thread_reader=thread)
    assert report["touched"] == 1
    assert row["_needs_info_touched"] is True
    assert csi.plan([row])["total"] == 0, "the owner's supplement keeps the intake out of closure"


def test_the_stamp_only_pays_for_thread_reads_past_the_window():
    """The extra read is proportional to what could actually be closed."""
    imported = [issue(1, "needs-salvage", days_ago=200), issue(2, "needs-salvage", days_ago=200)]
    reads = []

    def timeline(number):
        return [{"event": "labeled", "label": {"name": "needs-salvage"},
                 "created_at": "2026-10-01T00:00:00Z"}]

    def threads(number):
        reads.append(number)
        return []

    report = csi.stamp_salvage_age(imported, reader=timeline, thread_reader=threads)
    assert report["measured"] == 2 and report["touched"] == 0
    assert reads == [1, 2], "both rows are past the window, so both must be checked"
    assert all(row["_salvage_touched"] is False for row in imported)


def test_the_script_s_own_receipt_does_not_count_as_a_maintainer_reply():
    """The close comment invites the asker to reply, and it is posted by an OWNER token locally.

    Without this exclusion, every reopened question carries a write-access comment from the script
    itself and `stale_question` can never fire on it again — permanently, silently.
    """
    own_receipt = {"user": {"login": "Ikalus1988"}, "author_association": "OWNER",
                   "body": f"{csi.MARKER}\nClosing this one so the open list means live work."}
    rows = {1: [own_receipt]}
    assert csi.has_maintainer_reply(1, reader=lambda n: rows[n]) is False
    real = {"user": {"login": "Ikalus1988"}, "author_association": "OWNER", "body": "answered above"}
    assert csi.has_maintainer_reply(2, reader=lambda n: [real]) is True


# ── main() runs the clocks before it plans (the bug the unit tests could not see) ───────────────
#
# `plan()` calls `rule_for`, which reads the stamped fields. The first version stamped *after*
# planning, so both fields were absent, `isinstance(None, (int, float))` was false, and every window
# was silently unevaluated — while the plan printed "0 expired", which reads like a measurement.


def test_main_stamps_both_clocks_before_planning(monkeypatch, capsys):
    old = (datetime.now(UTC) - timedelta(days=40)).isoformat().replace("+00:00", "Z")
    rows = [
        {"number": 1, "title": "[Intake] a", "created_at": old, "updated_at": old,
         "labels": [{"name": "auto-rejected"}, {"name": "needs-salvage"}], "body": "", "comments": 0},
        {"number": 2, "title": "[Intake] b", "created_at": old, "updated_at": old,
         "labels": [{"name": "needs-info"}], "body": "", "comments": 0},
    ]
    monkeypatch.setattr(csi, "fetch_open", lambda: rows)
    monkeypatch.setattr(csi, "_thread_comments", lambda n: [])
    monkeypatch.setattr(csi, "_timeline", lambda n: [
        {"event": "labeled",
         "label": {"name": "needs-salvage" if n == 1 else "needs-info"},
         "created_at": old}])

    assert csi.main(["--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert [r["number"] for r in plan["close"].get("salvage_expired", [])] == [1]
    assert [r["number"] for r in plan["close"].get("needs_info_expired", [])] == [2]


def test_a_clock_that_could_not_be_read_makes_the_run_exit_two():
    """The quietest breakage must not be the greenest one.

    Under quota pressure a 403 hits the timeline *before* the thread, so a run whose two windows were
    never evaluated prints exactly what a run with nothing due prints: "0 expired". Three or more
    unmeasured clocks is a broken credential or a broken clock, and that has to reach a human.
    """
    result = {"salvage": {"unmeasured": 2}, "needs_info": {"unmeasured": 1}}
    assert csi._read_failure_exit(result) == 2
    result = {"salvage": {"unmeasured": 1}, "needs_info": {"unmeasured": 0}}
    assert csi._read_failure_exit(result) == 0, "one unreadable clock is reported, not fatal"


# ── the two windows share one budget, because their arrivals are bulk ───────────────────────────
#
# Measured 2026-12-11, rehearsing the first `needs-info` expiry: the labels arrived in three bulk
# writes (87 on 11-12, 30 on 11-21, 12 on 11-28). A per-issue window therefore expires in batches —
# 87 on the same morning — and the rule that closes them had no cap, while `stale_question` has had
# one since it shipped for exactly this reason. A cap does not change what is due; it spreads the
# receipts over a few days so a person can read them.

def _due(number, age, rule="needs_info_expired"):
    name = "needs_info" if rule == "needs_info_expired" else "salvage"
    row = waiting(number, age) if name == "needs_info" else salvaged(number, age)
    result = csi.plan([row], now=NOW)
    assert rule in result["close"], f"fixture for {rule} must be due"
    return result


def test_the_window_budget_spends_on_the_oldest_labels_and_reports_the_rest():
    rows = [waiting(1, 31), waiting(2, 45), waiting(3, 60), salvaged(4, 90)]
    result = csi.plan(rows, now=NOW)
    capped = csi.cap_windows(result, max_window=2)
    closed = {row["number"] for rows in capped["close"].values() for row in rows}
    assert closed == {3, 4}, "the two oldest labels close; the newer two wait for tomorrow"
    assert [row["number"] for row in capped["window_over_cap"]] == [2, 1]
    assert capped["total"] == 2, "`total` must follow the cap, or the run reports work it did not do"


def test_a_budget_larger_than_the_queue_changes_nothing():
    result = csi.plan([waiting(1, 31), salvaged(2, 40)], now=NOW)
    capped = csi.cap_windows(result, max_window=40)
    assert capped["total"] == result["total"]
    assert "window_over_cap" not in capped


def test_main_passes_the_window_budget_through(monkeypatch, capsys):
    """End to end: the flag has to reach the same place `plan()`'s rows come out of."""
    old = (datetime.now(UTC) - timedelta(days=60)).isoformat().replace("+00:00", "Z")
    rows = [{"number": n, "title": f"[Intake] {n}", "created_at": old, "updated_at": old,
             "labels": [{"name": "needs-info"}], "body": "", "comments": 0} for n in (1, 2, 3)]
    monkeypatch.setattr(csi, "fetch_open", lambda: rows)
    monkeypatch.setattr(csi, "_thread_comments", lambda n: [])
    monkeypatch.setattr(csi, "_timeline", lambda n: [
        {"event": "labeled", "label": {"name": "needs-info"}, "created_at": old}])

    assert csi.main(["--json", "--max-window", "1"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["total"] == 1
    assert len(plan["window_over_cap"]) == 2


# ── the receipts must not promise a reopen that nothing performs ───────────────────────────────
#
# Both `needs-info` and `stale_question` used to end with "reply … and it reopens". Nothing reopens
# on a reply: `intake-auto-review.yml` listens on `opened`/`reopened`, and no workflow reads comments
# on closed issues. Owner decision 2026-12-11: change the words, not the machinery — so the receipt
# now tells the author to reopen (GitHub lets them) and says that a comment alone does not.

def test_no_receipt_says_a_reply_reopens_an_issue_by_itself():
    for name, (_rationale, comment) in csi.RULES.items():
        assert "and it reopens" not in comment and "issue reopens" not in comment, (
            f"{name}'s receipt claims a reply reopens the issue; no workflow watches comments on "
            f"closed issues, so the reader would wait for a reopen that never comes")


def test_the_two_author_facing_receipts_say_how_to_actually_reopen():
    for name in ("needs_info_expired", "stale_question"):
        comment = csi.RULES[name][1]
        assert "reopen this issue" in comment, (
            f"{name}'s receipt must name the action that works (the author can reopen their own "
            f"issue), not just invite a comment")


def test_nothing_in_the_repository_reopens_an_issue_on_a_comment():
    """The premise of the wording above, kept as a test so the two cannot drift apart silently.

    If a reopen-on-reply listener is ever added, this fails — and the fix is to update the receipts
    in `RULES` in the same change, not to delete the test.
    """
    for path in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        if "issue_comment" in text and "gh issue reopen" in text:
            pytest.fail(f"{path.name} reopens issues on comments — `RULES` still says a reply does "
                        f"not reopen anything")
