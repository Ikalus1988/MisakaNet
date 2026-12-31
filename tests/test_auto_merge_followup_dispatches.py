#!/usr/bin/env python3
"""After Auto-Merge Lessons merges with GITHUB_TOKEN, its follow-up workflows must still run.

GitHub suppresses `push` workflow runs caused by `GITHUB_TOKEN`. `sync-d1.yml` has no `workflow_run`
backstop, so a bot merge of a lesson PR can land on `main` without updating D1. `update-lessons.yml`
has a `workflow_run` backstop for `pull_request`-triggered runs, but it did not fire when the sweeper
started `Auto-Merge Lessons` through `workflow_dispatch`: #7352 merged at 13:55:42Z on 2026-12-29 and
neither the receipt sweep nor the D1 sync ran. These tests pin the explicit post-merge dispatches.
"""
from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="PyYAML parses the workflow")

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "auto-merge-lessons.yml"


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _merge_script() -> str:
    steps = [s for job in _workflow()["jobs"].values() for s in job.get("steps", [])]
    return "\n".join(s.get("run") or "" for s in steps if "gh pr merge" in (s.get("run") or ""))


def test_a_bot_merge_is_allowed_to_dispatch_the_followup_workflows():
    permissions = _workflow()["permissions"]
    assert permissions.get("actions") == "write", (
        "the workflow dispatches update-lessons/sync-d1 after a bot merge, so it needs actions: write")


def test_a_bot_merge_of_lessons_dispatches_both_followups():
    script = _merge_script()
    assert "gh workflow run update-lessons.yml --repo \"$REPO\"" in script, (
        "a workflow_dispatch-started merge skips the update-lessons workflow_run backstop")
    assert "gh workflow run sync-d1.yml --repo \"$REPO\"" in script, (
        "sync-d1 only listens to push on lessons/** (and a daily cron); a GITHUB_TOKEN merge emits no push run")
    assert '"filename": *"lessons/' in script, (
        "the dispatches should match the push path filter and skip non-lesson merges")
    assert 'GITHUB_EVENT_NAME' in script, (
        "update-lessons already has a pull_request-triggered workflow_run backstop; dispatch it directly "
        "only when the sweeper started this run with workflow_dispatch")
