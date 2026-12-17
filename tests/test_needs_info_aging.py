#!/usr/bin/env python3
"""The `needs-info` aging surface: buckets, the reply count, the cap, and the honest failures.

The ruling this script implements (`memory/neon-rulings/2026-12-09-needs-info-timeout-dsh.md`)
asked for exactly two numbers, so the tests are written against those two numbers plus the three
ways a reader can be misled: a bot comment counted as an answer, a cap that is not stated, and a
failed read that renders as zero.
"""
from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import needs_info_aging as aging  # noqa: E402

NOW = datetime(2026, 12, 9, tzinfo=UTC)


def _labeled(days_ago: float, label: str = "needs-info") -> dict:
    return {"event": "labeled", "label": {"name": label},
            "created_at": (NOW - timedelta(days=days_ago)).isoformat()}


def _commented(days_ago: float, login: str, association: str = "NONE", body: str = "") -> dict:
    return {"event": "commented", "user": {"login": login}, "author_association": association,
            "body": body, "created_at": (NOW - timedelta(days=days_ago)).isoformat()}


def _issue(number: int) -> dict:
    return {"number": number, "title": f"intake {number}"}


# --- the clock is the label, not created_at -------------------------------------------------

def test_label_time_is_the_last_application_not_the_first():
    events = [_labeled(70), _labeled(10)]
    assert aging.label_applied_at(events) == NOW - timedelta(days=10)


def test_label_time_ignores_other_labels():
    events = [_labeled(70, label="needs-human-review"), _labeled(10)]
    assert aging.label_applied_at(events) == NOW - timedelta(days=10)


def test_no_labeled_event_is_unknown_not_zero_days():
    row = aging.analyse(_issue(1), [], NOW)
    assert row.labeled_days is None


# --- ① the buckets -------------------------------------------------------------------------

def test_buckets_are_cumulative_and_measured_from_the_label():
    rows = [
        aging.Aged(1, 5),      # too young for any bucket
        aging.Aged(2, 30),     # 14d+ and 30d+
        aging.Aged(3, 44),     # 14d+ and 30d+
        aging.Aged(4, 45),     # 14d+ and 30d+
        aging.Aged(5, 61),     # all three
    ]
    summary = aging.summarize(rows, total_open=5)
    assert summary.at_least == {14: 4, 30: 4, 60: 1}


def test_bucket_boundaries_are_inclusive():
    assert aging.summarize([aging.Aged(1, 14)], total_open=1).at_least[14] == 1
    assert aging.summarize([aging.Aged(1, 13)], total_open=1).at_least[14] == 0


def test_issue_opened_long_ago_but_labelled_today_is_not_old():
    """The defect `created_at` caused: a 70-day-old issue labelled yesterday must read as 1 day."""
    events = [_labeled(1)]
    row = aging.analyse(_issue(1), events, NOW)
    assert row.labeled_days == 1
    assert aging.summarize([row], total_open=1).at_least[14] == 0


# --- ②③ the reply count, and bots are not replies ------------------------------------------

def test_reply_after_the_label_counts():
    events = [_labeled(40), _commented(10, "reporter")]
    assert aging.analyse(_issue(1), events, NOW).replied_after is True


def test_reply_before_the_label_does_not_count():
    events = [_commented(50, "reporter"), _labeled(40)]
    assert aging.analyse(_issue(1), events, NOW).replied_after is False


def test_bot_comment_is_not_an_answer():
    events = [_labeled(40), _commented(39, "github-actions[bot]"),
              _commented(38, "misakanet-bot")]
    assert aging.analyse(_issue(1), events, NOW).replied_after is False


def test_the_maintainers_own_ask_is_not_an_answer():
    """#1662/#4196 in the real backlog: the question lands minutes after the label (2026-12-09)."""
    events = [_labeled(12), _commented(11.9, "Ikalus1988", association="OWNER")]
    assert aging.analyse(_issue(1), events, NOW).replied_after is False


def test_ask_marker_is_not_an_answer_whoever_posts_it():
    events = [_labeled(40),
              _commented(39, "someone", body="<!-- needs-root-cause -->\nAdd a `## Root Cause`.")]
    assert aging.analyse(_issue(1), events, NOW).replied_after is False


def test_a_non_maintainer_human_answer_counts():
    events = [_labeled(40), _commented(10, "reporter", association="NONE",
                                       body="Root cause was the proxy config.")]
    assert aging.analyse(_issue(1), events, NOW).replied_after is True


def test_reply_count_only_counts_replied_rows():
    rows = [aging.Aged(1, 40, True), aging.Aged(2, 40, False), aging.Aged(3, 40, True)]
    assert aging.summarize(rows, total_open=3).replied == 2


def test_unlabeled_rows_are_not_silently_bucketed():
    summary = aging.summarize([aging.Aged(1, None), aging.Aged(2, 61)], total_open=2)
    assert summary.unlabeled == 1
    assert summary.at_least[60] == 1


# --- ④ the cap is stated -------------------------------------------------------------------

def test_cap_text_names_both_numbers():
    summary = aging.summarize([aging.Aged(i, 40) for i in range(100)], total_open=132)
    out = aging.render(summary)
    assert "capped at 100 of 132" in out


def test_no_cap_text_when_everything_was_measured():
    summary = aging.summarize([aging.Aged(1, 40)], total_open=1)
    assert "capped at" not in aging.render(summary)


def test_the_clock_is_stated_so_all_zeros_cannot_look_like_a_dead_step():
    summary = aging.summarize([aging.Aged(1, 11), aging.Aged(2, 10)], total_open=2)
    out = aging.render(summary)
    assert summary.at_least == {14: 0, 30: 0, 60: 0}
    assert "- the oldest applied label in that set is 11d old" in out


def test_collect_reads_only_the_cap_and_reports_the_true_total(monkeypatch):
    monkeypatch.setattr(aging, "fetch_open", lambda repo=aging.REPO: [_issue(n) for n in range(5)])
    monkeypatch.setattr(aging, "fetch_timeline",
                        lambda repo, number: [_labeled(50)])
    summary = aging.collect(cap=2, now=NOW)
    assert summary.total_open == 5
    assert summary.analysed == 2
    assert "capped at 2 of 5" in aging.render(summary)


# --- the rendered section ------------------------------------------------------------------

def test_render_carries_the_two_numbers_and_the_read_only_boundary():
    out = aging.render(aging.summarize([aging.Aged(1, 61, True), aging.Aged(2, 31)],
                                       total_open=132))
    first, second = out.splitlines()[2], out.splitlines()[3]
    assert first.startswith("- 132 open · by time since the label was applied: ")
    assert "14d+ **2**" in first and "30d+ **2**" in first and "60d+ **1**" in first
    assert second.startswith("- of those, **1** have had a non-bot reply")
    assert "the band's own ask does not count" in second
    assert "nothing here closes an issue" in out
    assert "not a work queue" in out
    assert "stale.yml" in out


# --- ⑤ a failed read is not a zero --------------------------------------------------------

def test_timeline_failure_raises_instead_of_reporting_zero(monkeypatch):
    monkeypatch.setattr(aging, "fetch_open", lambda repo=aging.REPO: [_issue(1)])

    def boom(repo, number):
        raise aging.ReadError(f"could not read the timeline of #{number}")

    monkeypatch.setattr(aging, "fetch_timeline", boom)
    with pytest.raises(aging.ReadError):
        aging.collect(now=NOW)


def test_listing_failure_raises_instead_of_reporting_zero(monkeypatch):
    def boom(repo=aging.REPO):
        raise aging.ReadError("could not list open `needs-info` issues")

    monkeypatch.setattr(aging, "fetch_open", boom)
    with pytest.raises(aging.ReadError):
        aging.collect(now=NOW)


def test_main_exits_non_zero_when_the_read_fails(monkeypatch, capsys):
    def boom(repo=aging.REPO):
        raise aging.ReadError("gh api failed")

    monkeypatch.setattr(aging, "fetch_open", boom)
    assert aging.main(["--now", NOW.isoformat()]) == 2
    captured = capsys.readouterr()
    assert "NOT measured" in captured.err
    assert captured.out == ""            # nothing to paste into a digest


# --- a dropped connection is retried, a real answer is not --------------------------------

def _proc(returncode: int, stdout: str = "", stderr: str = ""):
    import subprocess

    return subprocess.CompletedProcess(["gh"], returncode, stdout, stderr)


def test_transport_blip_is_retried_then_succeeds(monkeypatch):
    calls = []

    def fake_run(*args, **kwargs):
        calls.append(args)
        if len(calls) < 3:
            return _proc(1, stderr="Get \"https://api.github.com/...\": EOF")
        return _proc(0, stdout="[]")

    monkeypatch.setattr(aging.subprocess, "run", fake_run)
    monkeypatch.setattr(aging.time, "sleep", lambda _s: None)
    assert aging._gh("api", "repos/x/y/issues").returncode == 0
    assert len(calls) == 3


def test_client_error_is_not_retried(monkeypatch):
    calls = []

    def fake_run(*args, **kwargs):
        calls.append(args)
        return _proc(1, stderr="gh: Not Found (HTTP 404)")

    monkeypatch.setattr(aging.subprocess, "run", fake_run)
    monkeypatch.setattr(aging.time, "sleep", lambda _s: None)
    assert aging._gh("api", "repos/x/y/issues").returncode == 1
    assert len(calls) == 1
