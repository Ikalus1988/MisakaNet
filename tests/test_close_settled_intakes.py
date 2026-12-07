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
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import close_settled_intakes as csi  # noqa: E402  (需要先插入仓库根目录)

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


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


def test_needs_info_outside_the_window_is_settled():
    result = csi.plan([issue(3, "needs-info", days_ago=45)], needs_info_days=30, now=NOW)
    assert [r["number"] for r in result["close"]["needs-info-stale"]] == [3]


def test_needs_info_inside_the_window_is_left_alone():
    """The reporter may still be working on it; closing early is the wrong direction."""
    result = csi.plan([issue(4, "needs-info", days_ago=5)], needs_info_days=30, now=NOW)
    assert result["total"] == 0


def test_an_unparseable_creation_time_is_left_alone():
    bad = {"number": 5, "title": "t", "created_at": "not a date", "labels": [{"name": "needs-info"}]}
    assert csi.plan([bad], now=NOW)["total"] == 0


# ── what it may never touch ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("guard", sorted(csi.NEVER_CLOSE))
def test_a_guarded_label_wins_over_every_rule(guard):
    """Even `answered`: a `needs-human-review` issue still expects a lesson from it."""
    row = issue(10, guard, "answered", "auto-rejected", "needs-info", days_ago=99)
    result = csi.plan([row], needs_info_days=30, now=NOW)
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
    csi.deliverable_answer = answers.get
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
    csi.deliverable_answer = lambda number: None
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
