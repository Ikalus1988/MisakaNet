#!/usr/bin/env python3
"""`scripts/backfill_answered_labels.py` — which issues it would label, and which it must not.

Why a test for a labelling script
---------------------------------
The label is the **only** entry point to `sync_answered_questions.py`: an unlabelled answer is
invisible to search forever. So both directions of a mistake are expensive:

* labelling an issue whose thread has no answer puts a non-answer into the FAQ corpus — agents would
  then be served "here is a question nobody answered" as an answer;
* skipping one that does have an answer is the silence this script exists to end.

The rule is not restated here. The test checks that the script *cannot disagree* with the sync: it
must call `extract_answer`, the same function the sync uses, rather than looking for markers itself.

Two properties are pinned because getting them wrong is silent
--------------------------------------------------------------
**The read is REST, never GraphQL-with-comments.** Asking GraphQL for `comments` on 500 issues
returns `HTTP 502` at this repository's size (measured 2026-12-07, reproduced outside CI), and this
step runs *first* in `sync-question-answers.yml` — so the delivery step after it never ran and eight
scheduled runs in a row failed here (11-28 … 12-06). The test asserts that `candidates()` never goes
through `gh_json` at all: the moment it does, the 502 can come back and every other test here would
stay green.

**Issues with no comments are skipped before any thread request.** A REST issue carries
`comments: N`. Without that filter, unlabelled-and-unanswerable issues sit at the head of every run
and the per-run cap starves everything behind them — a review found exactly that in the first
version of this fix.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import backfill_answered_labels as backfill  # noqa: E402
import sync_answered_questions as sync  # noqa: E402

ANSWER = {"body": "<!-- misakanet-answer -->\nUse the header form.", "created_at": "2026-10-02T00:00:00Z",
          "id": 1, "user": {"login": "Ikalus1988"}, "author_association": "OWNER"}
BOT = {"body": "<!-- misakanet-intake-triage -->\nTriaged.", "created_at": "2026-10-01T00:00:00Z",
       "id": 2, "user": {"login": "github-actions[bot]"}}
PLAIN = {"body": "thanks for reporting", "created_at": "2026-10-01T00:00:00Z",
         "id": 3, "user": {"login": "someone"}}


def issue(number, labels, comments=(), state="closed", comments_count=None):
    return {"number": number, "title": f"issue {number}", "state": state,
            "closed_at": "2026-10-01T00:00:00Z" if state == "closed" else None,
            "labels": [{"name": name} for name in labels],
            "comments": len(comments) if comments_count is None else comments_count,
            "_thread": list(comments)}


def wire(monkeypatch, issues):
    """Stub the sync's two readers; `candidates()` must not need anything else."""
    by_number = {int(i["number"]): i["_thread"] for i in issues}
    monkeypatch.setattr(sync, "fetch_question_issues",
                        lambda closed: [i for i in issues if (i["state"] == "closed") == closed])
    monkeypatch.setattr(sync, "fetch_issue_comments", lambda number: by_number.get(int(number), []))
    # The guard for the 502: `candidates()` must not reach for the GraphQL list query at all.
    def refuse(*_a, **_k):
        raise AssertionError("candidates() went through gh_json — that is the query that 502s")
    monkeypatch.setattr(backfill, "gh_json", refuse)


# ── what it should label ─────────────────────────────────────────────────────────────────────

def test_an_unlabelled_issue_with_a_real_answer_is_a_candidate(monkeypatch):
    wire(monkeypatch, [issue(1, ["question"], [BOT, ANSWER])])
    rows = backfill.candidates()
    assert [r["number"] for r in rows] == [1]
    assert rows[0]["answer_chars"] > 0


def test_an_answered_but_open_issue_is_a_candidate(monkeypatch):
    """The label is what the delivery loop reads, not what closing means.

    Measured 2026-11-02: #4109 had been answered in-thread on 2026-10-30, was still open and
    unlabelled, so the daily sync skipped it and the answer never reached the FAQ. A first version
    of this script only asked for `--state closed`, which fixed the closed backlog and left every
    answered-but-open question exactly where it was.
    """
    wire(monkeypatch, [issue(7, ["question"], [BOT, ANSWER], state="open")])
    assert [r["number"] for r in backfill.candidates()] == [7]


def test_an_already_labelled_issue_is_not_reported(monkeypatch):
    wire(monkeypatch, [issue(2, ["question", "answered"], [ANSWER])])
    assert backfill.candidates() == []


# ── what it must not label ────────────────────────────────────────────────────────────────

def test_a_thread_with_no_answer_is_not_labelled(monkeypatch):
    wire(monkeypatch, [issue(3, ["question"], [BOT, PLAIN])])
    assert backfill.candidates() == []


def test_the_automated_markers_are_not_answers(monkeypatch):
    autopilot = {"body": "<!-- misakanet-question-autopilot -->\n### Automated triage\n" + "x" * 200,
                 "created_at": "2026-10-01T00:00:00Z", "id": 4,
                 "user": {"login": "github-actions[bot]"}}
    wire(monkeypatch, [issue(4, ["question"], [autopilot])])
    assert backfill.candidates() == []


# ── the two properties that fail silently ─────────────────────────────────────────────────

def test_an_issue_with_no_comments_costs_no_thread_request(monkeypatch):
    """`comments: 0` is known from the list payload; asking for the thread anyway is waste, and
    worse, it lets unanswerable issues occupy the per-run cap."""
    asked = []
    issues = [issue(10, ["question"], [], comments_count=0),
              issue(11, ["question"], [ANSWER], comments_count=1)]
    by_number = {10: [], 11: [ANSWER]}
    monkeypatch.setattr(sync, "fetch_question_issues",
                        lambda closed: [i for i in issues if (i["state"] == "closed") == closed])
    monkeypatch.setattr(sync, "fetch_issue_comments",
                        lambda number: asked.append(number) or by_number.get(int(number), []))
    monkeypatch.setattr(backfill, "gh_json", lambda *a, **k: pytest.fail("gh_json must not be used"))
    rows = backfill.candidates()
    assert [r["number"] for r in rows] == [11]
    assert asked == [11], f"a thread was read for an issue with no comments: {asked}"


def test_closed_issues_are_looked_at_before_open_ones(monkeypatch):
    """A closed answer can be delivered today; an open one cannot. Under a cap, order is the
    difference between progress and starvation."""
    issues = [issue(20, ["question"], [ANSWER], state="open"),
              issue(21, ["question"], [ANSWER], state="closed")]
    wire(monkeypatch, issues)
    rows = backfill.candidates(max_lookups=1)
    assert [r["number"] for r in rows] == [21]


def test_one_unreadable_thread_does_not_stop_the_rest(monkeypatch):
    """`gh_api` maps 404 to `[]`, but a transient 5xx can still raise; one bad issue must not
    abandon every issue behind it."""
    issues = [issue(30, ["question"], [ANSWER]), issue(31, ["question"], [ANSWER])]
    monkeypatch.setattr(sync, "fetch_question_issues",
                        lambda closed: [i for i in issues if (i["state"] == "closed") == closed])

    def flaky(number):
        if int(number) == 30:
            raise RuntimeError("HTTP 503")
        return [ANSWER]

    monkeypatch.setattr(sync, "fetch_issue_comments", flaky)
    monkeypatch.setattr(backfill, "gh_json", lambda *a, **k: pytest.fail("gh_json must not be used"))
    assert [r["number"] for r in backfill.candidates()] == [31]


# ── the CLI ────────────────────────────────────────────────────────────────────────────────

def test_it_reports_without_applying_by_default(monkeypatch, capsys):
    wire(monkeypatch, [issue(5, ["question"], [ANSWER])])
    labelled = []
    monkeypatch.setattr(backfill, "label", lambda n: labelled.append(n) or True)
    assert backfill.main([]) == 0
    assert labelled == []
    assert "#    5" in capsys.readouterr().out


def test_apply_labels_every_candidate(monkeypatch):
    wire(monkeypatch, [issue(6, ["question"], [ANSWER]), issue(8, ["question"], [ANSWER])])
    labelled = []
    monkeypatch.setattr(backfill, "label", lambda n: labelled.append(n) or True)
    assert backfill.main(["--apply"]) == 0
    assert labelled == [6, 8]


def test_a_failed_label_is_reported_and_exits_non_zero(monkeypatch):
    wire(monkeypatch, [issue(9, ["question"], [ANSWER])])
    monkeypatch.setattr(backfill, "label", lambda _n: False)
    assert backfill.main(["--apply"]) == 1


def test_the_window_rotates_so_the_tail_is_not_starved(monkeypatch):
    """An issue with comments but no answer never gains the label, so it never leaves the list.

    With a fixed `[:max_lookups]` those issues re-occupy the head on every run and everything behind
    them is never examined — measured 2026-12-07: 458 unlabelled question issues, all with comments
    (the triage bot writes to every thread), so "skip the ones with no comments" removes nothing.
    The window is offset by the day, so coverage happens across runs without storing state.
    """
    issues = [issue(n, ["question"], [PLAIN]) for n in range(100, 140)]
    seen_today = []
    monkeypatch.setattr(sync, "fetch_question_issues",
                        lambda closed: [i for i in issues if (i["state"] == "closed") == closed])
    monkeypatch.setattr(sync, "fetch_issue_comments",
                        lambda number: seen_today.append(int(number)) or [PLAIN])
    monkeypatch.setattr(backfill, "gh_json", lambda *a, **k: pytest.fail("gh_json must not be used"))

    class Day:
        def __init__(self, ordinal):
            self._ordinal = ordinal

        def toordinal(self):
            return self._ordinal

    import datetime as real_datetime

    class FakeDate(real_datetime.date):
        _ordinal_override = 1

        @classmethod
        def today(cls):
            return real_datetime.date.fromordinal(737000 + cls._ordinal_override)

    monkeypatch.setattr(backfill, "date", FakeDate)
    FakeDate._ordinal_override = 0
    backfill.candidates(max_lookups=5)
    first = set(seen_today)
    seen_today.clear()
    FakeDate._ordinal_override = 1
    backfill.candidates(max_lookups=5)
    second = set(seen_today)
    assert first != second, (
        "the same five issues were examined on two different days — the tail of the list is starved")


def test_an_open_issue_is_always_examined_even_behind_a_closed_backlog(monkeypatch):
    """The closed group takes the window *minus one slot* on purpose.

    A review (2026-12-07) found the first version's arithmetic: the offset stepped by the window
    width, so it only ever took `gcd(len, step)` distinct positions — and because the open group
    received only the slots the closed group left, a closed backlog of `max_lookups` or more starved
    it completely.
    """
    closed = [issue(n, ["question"], [PLAIN]) for n in range(200, 260)]
    opened = [issue(300, ["question"], [ANSWER], state="open")]
    issues = closed + opened
    monkeypatch.setattr(sync, "fetch_question_issues",
                        lambda closed: [i for i in issues if (i["state"] == "closed") == closed])
    monkeypatch.setattr(sync, "fetch_issue_comments",
                        lambda number: {i["number"]: i["_thread"] for i in issues}.get(int(number), []))
    monkeypatch.setattr(backfill, "gh_json", lambda *a, **k: pytest.fail("gh_json must not be used"))
    rows = backfill.candidates(max_lookups=10)
    assert [r["number"] for r in rows] == [300], (
        "the open issue never got a slot — the closed backlog consumed the whole window")


def test_every_read_failing_is_cannot_judge_not_nothing_to_label(monkeypatch, capsys):
    issues = [issue(40, ["question"], [ANSWER]), issue(41, ["question"], [ANSWER])]
    monkeypatch.setattr(sync, "fetch_question_issues",
                        lambda closed: [i for i in issues if (i["state"] == "closed") == closed])

    def broken(_number):
        raise RuntimeError("HTTP 502")

    monkeypatch.setattr(sync, "fetch_issue_comments", broken)
    monkeypatch.setattr(backfill, "gh_json", lambda *a, **k: pytest.fail("gh_json must not be used"))
    with pytest.raises(SystemExit) as excinfo:
        backfill.candidates()
    assert "could not judge" in str(excinfo.value)


# ── whose reply counts as the answer (2026-12-08) ──────────────────────────────────────────────
#
# `extract_answer`'s fallback takes the last long non-bot comment from **anyone**. Measured on
# 2026-12-08: 153 open questions carried `answered` on a reply by a CONTRIBUTOR (e.g. #2337, 2,122
# characters by `2lll5`), and `close_settled_intakes` refused every one of them — it requires the
# answer's author to have write access, because closing is what serves the text to the reporter as
# the maintainer's answer. Two scripts, one fact: the list is imported, not restated.

BYSTANDER = {"body": "x" * 200, "created_at": "2026-10-02T00:00:00Z", "id": 5,
             "user": {"login": "2lll5"}, "author_association": "CONTRIBUTOR"}


def test_a_bystanders_long_reply_is_not_an_answer(monkeypatch):
    wire(monkeypatch, [issue(20, ["question"], [BOT, BYSTANDER])])
    assert backfill.candidates() == [], (
        "a long reply from someone without write access must not get the label — the delivery path "
        "would serve it to the reporter as the maintainer's answer")


def test_stale_labels_separates_no_answer_from_bystander(monkeypatch):
    wire(monkeypatch, [
        issue(30, ["question", "answered"], [BOT, BYSTANDER]),
        issue(31, ["question", "answered"], [ANSWER]),
        issue(32, ["question", "answered"], [BOT]),
    ])
    rows = {row["number"]: row["reason"] for row in backfill.stale_labels()}
    assert rows == {30: "bystander", 32: "no answer"}, rows


def test_stale_labels_leaves_the_privileged_answers_alone(monkeypatch):
    wire(monkeypatch, [issue(33, ["question", "answered"], [ANSWER])])
    assert backfill.stale_labels() == []


def test_the_unlabel_dry_run_writes_nothing(monkeypatch, capsys):
    wire(monkeypatch, [issue(34, ["question", "answered"], [BOT])])
    calls = []
    monkeypatch.setattr(backfill.subprocess, "run", lambda *a, **k: calls.append(a) or type(
        "P", (), {"returncode": 0})())
    assert backfill.main(["--unlabel"]) == 0
    assert calls == []
    assert "without an answer from someone with write access" in capsys.readouterr().out
