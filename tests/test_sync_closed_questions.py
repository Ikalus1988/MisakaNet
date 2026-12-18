#!/usr/bin/env python3
"""`--sync-closed` retires closed non-answered question rows in D1 — offline SQLite contract.

The public question board reads D1 `questions` rows with `status='pending'` and pages closed
issues to hide the ones that reached a terminal state. A closed `auto-rejected` / `duplicate` /
withdrawn question whose row stays `pending` therefore eats that closed-issue page budget
(8 pages = 800 issues). `build_close_sql_plan` produces guarded statements that move those rows
to `status='closed'`, and must never overwrite an `answered` row (the answer is the deliverable)
or the `github-actions[bot]` window sweep the board deliberately keeps visible.

These tests load the real `workers/d1/schema.sql` into an in-memory SQLite database — same table
shape as D1 — and execute the generated statements, then re-run them to prove idempotency.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import sync_answered_questions as saq  # noqa: E402


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript((REPO / "workers" / "d1" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def _seed(conn: sqlite3.Connection) -> None:
    conn.executemany(
        "INSERT INTO questions (issue_number, dedup_hash, problem, source, status, answer, "
        "created, updated) VALUES (?, ?, ?, 'github', ?, ?, datetime('now'), datetime('now'))",
        [
            (1, "hash-auto-rejected", "pending row closed as auto-rejected", "pending", None),
            (2, "hash-duplicate", "pending row closed as duplicate", "pending", None),
            (3, "hash-answered", "answered row closed with answered label", "answered",
             "the maintainer's real answer"),
            (4, "hash-window", "pending row closed by the automation window sweep", "pending", None),
        ],
    )
    conn.commit()


CLOSED_ISSUES = [
    {"number": 1, "state": "closed", "labels": [{"name": "auto-rejected"}],
     "closed_by": {"login": "Ikalus1988", "type": "User"}},
    {"number": 2, "state": "closed", "labels": [{"name": "duplicate"}],
     "closed_by": {"login": "Ikalus1988", "type": "User"}},
    {"number": 3, "state": "closed", "labels": [{"name": "answered"}],
     "closed_by": {"login": "Ikalus1988", "type": "User"}},
    {"number": 4, "state": "closed", "labels": [{"name": "question"}],
     "closed_by": {"login": "github-actions[bot]", "type": "Bot"}},
]


def _status(conn: sqlite3.Connection, number: int) -> tuple[str, str | None]:
    row = conn.execute(
        "SELECT status, answer FROM questions WHERE issue_number = ?", (number,)).fetchone()
    assert row is not None
    return row[0], row[1]


def test_generated_plan_closes_terminal_and_withdrawn_rows_only():
    conn = _db()
    _seed(conn)
    plan = saq.build_close_sql_plan(CLOSED_ISSUES)
    assert [item["issue_number"] for item in plan] == [1, 2], (
        "only the terminal-label pending rows (auto-rejected, duplicate) are closable — the "
        "answered row and the automation-window row must stay out of the plan")
    assert [item["reason"] for item in plan] == ["auto-rejected", "duplicate"]

    for item in plan:
        conn.execute(item["sql"], item["params"])
    conn.commit()

    assert _status(conn, 1)[0] == "closed"
    assert _status(conn, 2)[0] == "closed"
    assert "closed" not in {
        row[0] for row in conn.execute(
            "SELECT status FROM questions WHERE issue_number IN (1, 2) AND status = 'pending'")}
    assert _status(conn, 3) == ("answered", "the maintainer's real answer"), (
        "the answered row and its answer must be untouched")
    assert _status(conn, 4)[0] == "pending", (
        "the automation window sweep (github-actions[bot], no excluded label) stays pending so "
        "the board keeps it visible")


def test_rerunning_the_plan_is_idempotent():
    conn = _db()
    _seed(conn)
    plan = saq.build_close_sql_plan(CLOSED_ISSUES)
    for item in plan:
        conn.execute(item["sql"], item["params"])
    conn.commit()
    before = conn.total_changes
    for item in plan:
        cur = conn.execute(item["sql"], item["params"])
        assert cur.rowcount == 0, f"#{item['issue_number']} changed a row on the second pass"
    conn.commit()
    assert conn.total_changes == before
    assert _status(conn, 3)[0] == "answered"
    assert _status(conn, 4)[0] == "pending"


def test_sql_is_strictly_guarded_to_pending_rows():
    sql = saq.CLOSE_QUESTION_SQL
    assert "status = 'closed'" in sql
    assert "WHERE issue_number = ? AND status = 'pending'" in sql, (
        "the update must never overwrite an answered row; the guard is part of the contract")


@pytest.mark.parametrize("label", saq.CLOSED_TERMINAL_LABELS)
def test_every_terminal_label_is_classified(label):
    issue = {"number": 10, "state": "closed", "labels": [{"name": label}]}
    assert saq.classify_closed_for_d1(issue) == label


def test_answered_wins_over_terminal_labels():
    issue = {"number": 11, "state": "closed",
             "labels": [{"name": "auto-rejected"}, {"name": "answered"}]}
    assert saq.classify_closed_for_d1(issue) is None, (
        "an answered-labeled issue must be excluded even with a terminal label; otherwise the "
        "closed pass races the answer sync and retires an answer")


def test_manual_close_is_withdrawn_and_open_or_pr_issues_are_ignored():
    human = {"number": 12, "state": "closed", "labels": [{"name": "question"}],
             "closed_by": {"login": "Ikalus1988", "type": "User"}}
    assert saq.classify_closed_for_d1(human) == "withdrawn"
    assert saq.classify_closed_for_d1({"number": 13, "state": "open",
                                       "labels": [{"name": "auto-rejected"}]}) is None
    pr = {"number": 14, "state": "closed", "labels": [{"name": "auto-rejected"}],
          "pull_request": {"url": "x"}}
    assert saq.classify_closed_for_d1(pr) is None


def test_plan_is_sorted_and_deduplicated():
    issues = [
        {"number": 21, "state": "closed", "labels": [{"name": "spam"}]},
        {"number": 20, "state": "closed", "labels": [{"name": "invalid"}]},
        {"number": 21, "state": "closed", "labels": [{"name": "spam"}]},
    ]
    plan = saq.build_close_sql_plan(issues)
    assert [item["issue_number"] for item in plan] == [20, 21]
    assert all(item["params"] == [item["issue_number"]] for item in plan)
