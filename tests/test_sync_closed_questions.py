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

import json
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


# ── Offline `--sync-closed --dry-run --issues-json` preview ────────────────────────────────────

OFFLINE_ISSUES = [
    {"number": 31, "state": "closed", "labels": [{"name": "auto-rejected"}],
     "closed_by": {"login": "Ikalus1988", "type": "User"}},
    {"number": 32, "state": "closed", "labels": [{"name": "duplicate"}],
     "closed_by": {"login": "Ikalus1988", "type": "User"}},
    {"number": 33, "state": "closed", "labels": [{"name": "question"}],
     "closed_by": {"login": "Ikalus1988", "type": "User"}},
    {"number": 34, "state": "closed", "labels": [{"name": "auto-rejected"}, {"name": "answered"}],
     "closed_by": {"login": "Ikalus1988", "type": "User"}},
    {"number": 35, "state": "closed", "labels": [{"name": "question"}],
     "closed_by": {"login": "github-actions[bot]", "type": "Bot"}},
    {"number": 36, "state": "open", "labels": [{"name": "question"}]},
    {"number": 37, "state": "closed", "labels": [{"name": "auto-rejected"}],
     "pull_request": {"url": "x"}},
]


def _forbid_calls(monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise AssertionError(f"offline preview must not call network/D1: {args!r}")

    monkeypatch.setattr(saq, "d1_query", boom)
    monkeypatch.setattr(saq, "fetch_question_issues", boom)
    monkeypatch.setattr(saq, "gh_api", boom)


def test_offline_preview_json_is_zero_d1_zero_network_and_classifies(monkeypatch, tmp_path, capsys):
    _forbid_calls(monkeypatch)
    calls = []
    import scripts.console_utf8 as cu
    monkeypatch.setattr(cu, "force_utf8_streams", lambda *a, **k: calls.append("utf8"))
    f = tmp_path / "issues.json"
    f.write_text(json.dumps(OFFLINE_ISSUES, ensure_ascii=False), encoding="utf-8")

    rc = saq.main(["--sync-closed", "--dry-run", "--issues-json", str(f), "--json"])
    assert rc == 0
    assert calls == ["utf8"], "main() must force UTF-8 streams on entry"
    payload = json.loads(capsys.readouterr().out)
    assert payload["examined"] == len(OFFLINE_ISSUES)
    assert payload["would_close"] == 3
    assert payload["by_reason"] == {"auto-rejected": 1, "duplicate": 1, "withdrawn": 1}
    assert payload["preserved_answered"] == 1
    assert payload["preserved_automation_window"] == 1
    assert payload["skipped_other"] == 2
    assert [item["issue_number"] for item in payload["plan"]] == [31, 32, 33]
    assert [item["reason"] for item in payload["plan"]] == ["auto-rejected", "duplicate", "withdrawn"]


def test_offline_preview_default_text_reports_counts(monkeypatch, tmp_path, capsys):
    _forbid_calls(monkeypatch)
    f = tmp_path / "issues.json"
    f.write_text(json.dumps(OFFLINE_ISSUES), encoding="utf-8")
    rc = saq.main(["--sync-closed", "--dry-run", "--issues-json", str(f)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "examined 7 issue(s)" in out
    assert "would close 3 D1 question row(s)" in out
    assert "#33  withdrawn" in out


@pytest.mark.parametrize(
    "argv, content",
    [
        (["--sync-closed", "--issues-json"], None),          # missing --dry-run
        (["--dry-run", "--issues-json"], None),               # missing --sync-closed
        (["--sync-closed", "--dry-run", "--issues-json"], "{not json"),
        (["--sync-closed", "--dry-run", "--issues-json"], '{"number": 1}'),
        (["--sync-closed", "--dry-run", "--issues-json"], "null"),
    ],
)
def test_offline_preview_fail_closed_exits_2_without_d1(monkeypatch, tmp_path, capsys, argv, content):
    d1_calls = []

    def record_d1(*args, **kwargs):
        d1_calls.append(args)
        raise AssertionError("must not touch D1 on rejected offline arguments")

    monkeypatch.setattr(saq, "d1_query", record_d1)
    monkeypatch.setattr(saq, "fetch_question_issues",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    monkeypatch.setattr(saq, "gh_api",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    if content is None:
        f = tmp_path / "issues.json"
        f.write_text(json.dumps(OFFLINE_ISSUES), encoding="utf-8")
        args = argv + [str(f)]
    else:
        f = tmp_path / "issues.json"
        f.write_text(content, encoding="utf-8")
        args = argv + [str(f)]

    rc = saq.main(args)
    assert rc == 2
    assert d1_calls == []
    assert capsys.readouterr().err


def test_offline_preview_missing_file_exits_2(monkeypatch, tmp_path, capsys):
    _forbid_calls(monkeypatch)
    rc = saq.main(["--sync-closed", "--dry-run", "--issues-json",
                   str(tmp_path / "does-not-exist.json")])
    assert rc == 2
    assert "cannot read" in capsys.readouterr().err


def test_offline_preview_rejects_conflicting_modes(monkeypatch, tmp_path, capsys):
    _forbid_calls(monkeypatch)
    f = tmp_path / "issues.json"
    f.write_text(json.dumps(OFFLINE_ISSUES), encoding="utf-8")
    assert saq.main(["--sync-closed", "--dry-run", "--issues-json", str(f), "--digest"]) == 2
    assert saq.main(["--sync-closed", "--dry-run", "--issues-json", str(f), "--issue", "1"]) == 2
    assert saq.main(["--json"]) == 2
    assert capsys.readouterr().err
