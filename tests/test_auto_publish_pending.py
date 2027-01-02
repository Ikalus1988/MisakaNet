#!/usr/bin/env python3
"""Auto-publish workflow/script wiring for gate-pass intakes (owner ruling 2027-01-02)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import auto_publish_pending as runner  # noqa: E402

WORKFLOW = REPO / ".github" / "workflows" / "intake-auto-publish.yml"


def test_workflow_is_unattended_automation_and_handles_the_pending_review_label():
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    triggers = spec.get("on") or spec.get(True)
    assert "issues" in triggers and "workflow_dispatch" in triggers and "schedule" in triggers
    assert triggers["issues"]["types"] == ["labeled"]
    job = spec["jobs"]["auto-publish"]
    assert job["environment"] == "automation"
    assert spec["permissions"] == {"contents": "read", "issues": "write"}
    condition = job["if"]
    assert "github.event.label.name == 'pending-review'" in condition
    runs = "\n".join(step.get("run", "") for step in job["steps"])
    assert "export_d1_snapshots.py" in runs and "--with-corpus" in runs
    assert "scripts/auto_publish_pending.py" in runs
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "D1:Edit" in text and "credentials-and-environments.md" in text
    assert "environment: release" not in text


def test_published_issue_leaves_pending_review_and_gets_auto_published_label(monkeypatch):
    calls = []
    monkeypatch.setattr(runner.review, "auto_publish_issue", lambda issue: {
        "status": "published", "issue": issue["number"], "auto": True,
        "reviewer": runner.review.AUTO_REVIEWER, "revision_id": "rev_x", "digest": "d" * 64,
        "d1_recorded": True, "queue_exit": "pending-review", "verdict": {"verdict": "pass"},
    })
    monkeypatch.setattr(runner, "_existing_comments", lambda repo, number: [])
    monkeypatch.setattr(runner, "_ensure_label",
                        lambda repo, name, description, color: calls.append(("label", name)))
    monkeypatch.setattr(runner, "_gh",
                        lambda args, check=True: calls.append(("gh", list(args))) or None)
    issue = {"number": 7728, "labels": [{"name": "pending-review"}]}
    result = runner.process_issue(issue, "Ikalus1988/MisakaNet")
    assert result["status"] == "published"
    gh_calls = [args for kind, args in calls if kind == "gh"]
    assert any(args[:2] == ["issue", "comment"] for args in gh_calls)
    edit = next(args for args in gh_calls if args[:2] == ["issue", "edit"])
    assert "--add-label" in edit and "auto-published" in edit
    assert "--remove-label" in edit and "pending-review" in edit


def test_needs_human_review_posts_comment_but_keeps_pending_review(monkeypatch):
    calls = []
    monkeypatch.setattr(runner.review, "auto_publish_issue", lambda issue: {
        "status": "needs_human_review", "issue": issue["number"], "auto": True,
        "reviewer": runner.review.AUTO_REVIEWER, "revision_id": "rev_y", "digest": "e" * 64,
        "d1_recorded": False, "refusal": "overrideable: structure: finding", "verdict": {},
    })
    monkeypatch.setattr(runner, "_existing_comments", lambda repo, number: [])
    monkeypatch.setattr(runner, "_gh",
                        lambda args, check=True: calls.append(list(args)) or None)
    issue = {"number": 7729, "labels": [{"name": "pending-review"}]}
    result = runner.process_issue(issue, "Ikalus1988/MisakaNet")
    assert result["status"] == "needs_human_review"
    assert any(args[:2] == ["issue", "comment"] for args in calls)
    assert not any(args[:2] == ["issue", "edit"] for args in calls), (
        "a flagged candidate must stay in pending-review; no label edit")
