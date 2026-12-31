#!/usr/bin/env python3
"""Stage 3 G4 publication workflow: export D1 source -> R2 snapshots, verified over the public host."""
from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "publish-snapshots.yml"


def test_workflow_exports_from_d1_and_publishes_to_the_public_r2_host():
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    triggers = spec.get("on") or spec.get(True)
    assert "workflow_dispatch" in triggers and "schedule" in triggers
    job = spec["jobs"]["publish"]
    assert job["environment"] == "automation"
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "D1:Edit" in text and "Workers R2 Storage:Edit" in text
    assert "credentials-and-environments.md" in text
    runs = "\n".join(step.get("run", "") for step in job["steps"])
    assert "scripts/export_d1_snapshots.py" in runs
    assert "data/lessons.json" in runs and "data/lessons-lite.json" in runs
    assert "PUBLIC_HOST: data.misakanet.org" in text
    assert "r2 object put" in runs
    assert "dist/snapshots/lessons.json" in runs and "dist/snapshots/lessons-lite.json" in runs


def test_snapshot_export_is_not_guarded_by_the_git_write_freeze():
    # It reads D1 and writes only the public R2 snapshot bucket; it must keep refreshing during the
    # D1 sole-source switch freeze (unlike the six Git-corpus writers and the separate site publisher).
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "CORPUS_FREEZE" not in text
    assert "CORPUS_WRITE_FREEZE" not in text
    assert "SITE_PUBLISH_FREEZE" not in text
