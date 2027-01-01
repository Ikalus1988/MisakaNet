#!/usr/bin/env python3
"""The review-band relabel repair (2027-01-01): needs-info -> pending-review,pure and dry-run-first."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "migrations"))

import reclassify_review_band as rb  # noqa: E402


def _issue(number: int, *, labels=("intake", "mcp-intake", "needs-info"),
           title="[Intake] a complete robot report", body="body", **extra) -> dict:
    return {
        "number": number,
        "title": title,
        "body": body,
        "state": extra.pop("state", "open"),
        "labels": [{"name": name} for name in labels],
        **extra,
    }


def test_plan_selects_only_complete_review_band_intake_issues():
    rows = [
        _issue(1),  # eligible: review + convertible
        _issue(2, title="[Intake] missing cause"),  # review but not convertible -> stays needs-info
        _issue(3),  # auto-rejected guard
        _issue(4, labels=("intake", "mcp-intake", "needs-info", "question")),
        _issue(5, labels=("intake", "mcp-intake", "pending-review")),  # already migrated
        _issue(6, title="[Lesson] not intake"),
        _issue(7, pull_request={"url": "x"}),
        _issue(8, state="closed"),
        _issue(9, decision="reject"),
    ]
    rows[2]["labels"].append({"name": "auto-rejected"})
    decisions = {1: "review", 2: "review", 3: "review", 9: "reject"}
    convertible_numbers = {1, 9}
    result = rb.plan(
        rows,
        decision_for=lambda row: decisions.get(row["number"], "review"),
        convertible_for=lambda row: ({"number": row["number"]}, []) if row["number"] in convertible_numbers else (None, ["missing Root Cause"]),
    )
    assert [item["number"] for item in result["due"]] == [1]
    assert result["skipped"]["review_not_convertible"] == 1
    assert result["skipped"]["guard_or_other_queue"] == 2  # #3 auto-rejected, #4 question
    assert result["skipped"]["not_needs_info"] == 1
    assert result["skipped"]["not_intake_title"] == 1
    assert result["skipped"]["pull_request"] == 1
    assert result["skipped"]["closed"] == 1
    assert result["skipped"]["decision_reject"] == 1


def test_real_conversion_path_accepts_robot_forum_without_domain_header():
    body = (
        "**Kind:** missing_lesson\n**Source:** mimo\n"
        "**Title:** KUKA KR20 KRC4 limit error\n\n"
        "## Problem\n\nKUKA KR 20 R1810-2 on KRC4 hit a software limit A4.\n\n"
        "## Root Cause\n\nTool orientation wound A4 past its soft limit.\n\n"
        "## Fix\n\nChange TOOL_DATA[2].A and BASE_DATA[1].B.\n\n"
        "## Verification\n\nRun the full multi-circle program in iiQWorks.Sim.\n"
    )
    record, notes = rb.convertible(_issue(10, body=body, title="[Intake] KUKA KR20 KRC4 limit error"),
                                   rb.default_canonical())
    assert record is not None, notes
    assert record["domain"] == "automation"


def test_apply_edits_due_rows_only_and_is_idempotent_on_repeat():
    result = rb.plan([_issue(1)], decision_for=lambda row: "review",
                     convertible_for=lambda row: ({"number": 1}, []))
    calls: list[int] = []
    applied = rb.apply_plan(result["due"], editor=calls.append)
    assert applied == [1] and calls == [1]
    after = [_issue(1, labels=("intake", "mcp-intake", "pending-review"))]
    assert rb.plan(after, decision_for=lambda row: "review",
                   convertible_for=lambda row: ({"number": 1}, []))["due"] == []


def test_offline_cli_is_dry_run_by_default_and_writes_plan(tmp_path, monkeypatch, capsys):
    rows = [_issue(1)]
    path = tmp_path / "rows.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    out = tmp_path / "plan.json"
    monkeypatch.setattr(rb, "_gh_edit", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("dry-run must not edit")))
    monkeypatch.setattr(rb, "load_open_needs_info", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("--input must not call gh")))
    monkeypatch.setattr(rb, "plan", lambda rows, **kw: {
        "examined": 1, "due_count": 1, "due": [{"number": 1, "title": "t"}], "skipped": {},
    })
    rc = rb.main(["--input", str(path), "--json", "--output", str(out)])
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["due_count"] == 1
    assert json.loads(capsys.readouterr().out)["due_count"] == 1


def test_cli_apply_refuses_unreadable_input(tmp_path, capsys):
    rc = rb.main(["--input", str(tmp_path / "missing.json"), "--apply"])
    assert rc == 2
    assert "reclassify_review_band" in capsys.readouterr().err
