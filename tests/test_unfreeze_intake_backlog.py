#!/usr/bin/env python3
"""Unfreeze intake backlog helper tests (stage 2 legacy verification).

All fixtures are one-shot dictionaries; no GitHub calls, no network. The live/apply path is
exercised through injectable functions / monkeypatched module editor.
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.migrations import unfreeze_intake_backlog as ub  # noqa: E402

NOW = datetime(2026, 12, 30, 7, 0, 0, tzinfo=UTC)


def _issue(number: int, *, age_days: float, labels=("intake", "mcp-intake", "pending-review"),
           title="[Intake] fixture report", state="open") -> dict:
    created = datetime.fromtimestamp(NOW.timestamp() - age_days * 86400, tz=UTC)
    return {
        "number": number,
        "title": title,
        "state": state,
        "createdAt": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "labels": [{"name": name} for name in labels],
    }


def test_plan_moves_pending_review_issues_older_than_seven_days_oldest_first():
    issues = [
        _issue(11, age_days=8.0),
        _issue(12, age_days=12.5),
        _issue(13, age_days=7.0),   # exactly at the boundary: still inside the window
        _issue(14, age_days=3.0),
    ]
    plan = ub.plan_backlog(issues, now=NOW)
    assert [row["number"] for row in plan["due"]] == [12, 11]
    assert plan["due_count"] == 2
    assert plan["within_window"] == 2
    assert plan["pending_review_total"] == 4
    assert plan["due"][0]["action"] == "add needs-human-review; remove pending-review"


def test_questions_already_escalated_closed_and_non_pending_issues_are_never_selected():
    issues = [
        _issue(21, age_days=30, labels=("intake", "mcp-intake", "pending-review", "question")),
        _issue(22, age_days=30, labels=("intake", "mcp-intake", "pending-review",
                                        "needs-human-review")),
        _issue(23, age_days=30, state="closed"),
        _issue(24, age_days=30, labels=("intake", "mcp-intake", "needs-info")),
        {**_issue(25, age_days=30), "pull_request": {"url": "https://example.invalid/pr/25"}},
        _issue(26, age_days=0),  # fresh, not due, stays pending
    ]
    plan = ub.plan_backlog(issues, now=NOW)
    assert plan["due"] == []
    skipped = plan["skipped"]
    assert skipped["question_family"] == 1
    assert skipped["already_human_review"] == 1
    assert skipped["closed"] == 1
    assert skipped["not_pending_review"] == 1
    assert skipped["pull_request"] == 1
    assert plan["within_window"] == 1


def test_limit_is_a_budget_paid_to_oldest_and_deferred_rows_are_reported_not_dropped():
    issues = [_issue(n, age_days=age) for n, age in ((31, 10), (32, 30), (33, 20), (34, 15))]
    plan = ub.plan_backlog(issues, now=NOW, limit=2)
    assert [row["number"] for row in plan["due"]] == [32, 33]
    assert [row["number"] for row in plan["deferred_over_limit"]] == [34, 31]
    assert plan["due_count"] == 4
    assert plan["applied_count"] == 2


def test_injected_label_age_overrides_created_at_when_caller_has_the_timeline():
    issue = _issue(41, age_days=30)
    issue["_pending_review_label_age_days"] = 2
    plan = ub.plan_backlog([issue], now=NOW)
    assert plan["due"] == []
    assert plan["within_window"] == 1


def test_unknown_created_at_is_skipped_not_treated_as_old_or_young():
    issue = _issue(51, age_days=10)
    issue["createdAt"] = "not-a-timestamp"
    plan = ub.plan_backlog([issue], now=NOW)
    assert plan["due"] == []
    assert plan["skipped"]["unknown_age"] == 1


def test_apply_refuses_while_corpus_freeze_is_active():
    plan = ub.plan_backlog([_issue(61, age_days=10)], now=NOW)
    calls = []
    with pytest.raises(ub.ReadError, match="CORPUS_FREEZE=1"):
        ub.apply_plan(plan, freeze_value="1", editor=lambda *a: calls.append(a))
    assert calls == []


def test_apply_refuses_while_corpus_write_freeze_is_active():
    plan = ub.plan_backlog([_issue(62, age_days=10)], now=NOW)
    calls = []
    with pytest.raises(ub.ReadError, match="CORPUS_WRITE_FREEZE=1"):
        ub.apply_plan(plan, freeze_value=None, write_freeze_value="1",
                      editor=lambda *a: calls.append(a))
    assert calls == []


def test_apply_edits_only_due_rows_and_is_idempotent_on_repeat():
    issues = [_issue(71, age_days=10), _issue(72, age_days=2)]
    plan = ub.plan_backlog(issues, now=NOW)
    calls = []
    applied = ub.apply_plan(plan, freeze_value=None,
                            editor=lambda number, add, remove: calls.append((number, add, remove)))
    assert applied == [{"number": 71, "action": "add needs-human-review; remove pending-review"}]
    assert calls == [(71, "needs-human-review", "pending-review")]
    # Simulate the resulting issue: it is now already escalated -> second plan is empty.
    after = [
        {**issues[0], "labels": [{"name": n} for n in
                                 ("intake", "mcp-intake", "needs-human-review")]},
        issues[1],
    ]
    assert ub.plan_backlog(after, now=NOW)["due"] == []


def test_offline_cli_produces_machine_readable_plan_with_zero_gh_calls(tmp_path, monkeypatch):
    rows = [_issue(81, age_days=9), _issue(82, age_days=1)]
    path = tmp_path / "issues.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    monkeypatch.setattr(ub, "_gh_edit", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("offline plan must not edit issues")))
    monkeypatch.setattr(ub, "load_live_issues", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("--input must not call gh")))
    rc = ub.main(["--input", str(path), "--json", "--now", "2026-12-30T07:00:00Z"])
    assert rc == 0


def test_apply_cli_refuses_when_env_freeze_is_one(tmp_path, monkeypatch, capsys):
    path = tmp_path / "issues.json"
    path.write_text(json.dumps([_issue(91, age_days=9)]), encoding="utf-8")
    monkeypatch.setenv("CORPUS_FREEZE", "1")
    monkeypatch.setattr(ub, "_gh_edit", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("must not apply while frozen")))
    rc = ub.main(["--input", str(path), "--apply", "--now", "2026-12-30T07:00:00Z"])
    assert rc == 2
    assert "CORPUS_FREEZE=1" in capsys.readouterr().err


def test_apply_cli_refuses_when_env_write_freeze_is_one(tmp_path, monkeypatch, capsys):
    path = tmp_path / "issues.json"
    path.write_text(json.dumps([_issue(92, age_days=9)]), encoding="utf-8")
    monkeypatch.delenv("CORPUS_FREEZE", raising=False)
    monkeypatch.setenv("CORPUS_WRITE_FREEZE", "1")
    monkeypatch.setattr(ub, "_gh_edit", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("must not apply while write-frozen")))
    rc = ub.main(["--input", str(path), "--apply", "--now", "2026-12-30T07:00:00Z"])
    assert rc == 2
    assert "CORPUS_WRITE_FREEZE=1" in capsys.readouterr().err
