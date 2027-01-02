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


def test_workflow_is_unattended_automation_and_batches_the_queue():
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    triggers = spec.get("on") or spec.get(True)
    assert "workflow_dispatch" in triggers and "schedule" in triggers
    assert triggers["issues"]["types"] == ["labeled"]
    assert triggers["schedule"][0]["cron"] == "*/5 * * * *"
    assert "github.event.label.name == 'pending-review'" in spec["jobs"]["auto-publish"]["if"]
    job = spec["jobs"]["auto-publish"]
    assert job["environment"] == "automation"
    assert spec["permissions"] == {"contents": "read", "issues": "write"}
    runs = "\n".join(step.get("run", "") for step in job["steps"])
    assert "export_d1_snapshots.py" in runs and "--with-corpus" in runs
    assert "scripts/auto_publish_pending.py" in runs and "--workers" in runs
    assert "--paginate" in runs and "auto-publish-flagged" in runs
    assert "--close-published-only" in runs and "Close already-published intakes" in WORKFLOW.read_text(encoding="utf-8")
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "D1:Edit" in text and "credentials-and-environments.md" in text
    assert "environment: release" not in text
    assert spec["concurrency"]["group"] == "intake-auto-publish-sweep"
    assert spec["concurrency"]["cancel-in-progress"] is False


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
    close = next(args for args in gh_calls if args[:2] == ["issue", "close"])
    assert close[2] == "7728" and "--reason" in close and "completed" in close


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
    edits = [args for args in calls if args[:2] == ["issue", "edit"]]
    assert edits, "flagged candidates need a skip label so later sweeps do not re-pick them"
    edit = edits[0]
    assert "--add-label" in edit and runner.FLAGGED_LABEL in edit
    assert "--remove-label" not in edit, "a flagged candidate stays in pending-review"


def test_list_pending_paginates_and_skips_flagged(monkeypatch):
    pages = [[
        {"number": 1, "labels": [{"name": "pending-review"}]},
        {"number": 2, "labels": [{"name": "pending-review"}, {"name": runner.FLAGGED_LABEL}]},
        {"number": 3, "labels": [], "pull_request": {"url": "x"}},
    ], [{"number": 4, "labels": [{"name": "pending-review"}]}]]
    seen = []
    monkeypatch.setattr(runner, "_gh_json", lambda args: seen.append(args) or pages)
    pending = runner._list_pending("Ikalus1988/MisakaNet", 10)
    assert [i["number"] for i in pending] == [1, 4]
    assert any("--paginate" in args and "--slurp" in args for args in seen)


def test_process_issue_passes_the_batch_snapshot_root(monkeypatch):
    captured = {}

    def fake_auto(issue, **kwargs):
        captured.update(kwargs)
        return {"status": "published", "issue": issue["number"], "auto": True,
                "reviewer": runner.review.AUTO_REVIEWER, "revision_id": "rev_z",
                "digest": "f" * 64, "d1_recorded": True, "verdict": {}}

    monkeypatch.setattr(runner.review, "auto_publish_issue", fake_auto)
    monkeypatch.setattr(runner, "_existing_comments", lambda repo, number: [])
    monkeypatch.setattr(runner, "_ensure_label", lambda *a: None)
    monkeypatch.setattr(runner, "_gh", lambda args, check=True: None)
    issue = {"number": 7730, "labels": [{"name": "pending-review"}]}
    runner.process_issue(issue, "Ikalus1988/MisakaNet", corpus_root="/tmp/snapshot")
    assert captured.get("verified_corpus_root") == "/tmp/snapshot"


def test_close_published_open_paginates_and_closes_only_issue_objects(monkeypatch):
    pages = [[
        {"number": 11}, {"number": 12}, {"number": 13, "pull_request": {"url": "x"}},
    ], [{"number": 14}]]
    seen = []
    monkeypatch.setattr(runner, "_gh_json", lambda args: seen.append(args) or pages)
    closed = []
    monkeypatch.setattr(runner, "_gh", lambda args, check=True: closed.append(list(args)))
    out = runner.close_published_open("Ikalus1988/MisakaNet", workers=1)
    assert out["closed"] == 3 and out["errors"] == 0
    assert [c[2] for c in closed] == ["11", "12", "14"]
    assert any("--paginate" in args for args in seen)
