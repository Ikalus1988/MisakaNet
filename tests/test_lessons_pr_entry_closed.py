"""Git lessons/ PR entry is closed during the D1 sole-source switch freeze.

The guard lives inside the already-required `gate` check of lesson-gate.yml, so a new lessons PR
cannot merge while CORPUS_FREEZE=1; the message points contributors to the D1 review queue.
"""
from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "lesson-gate.yml"


def test_lessons_pr_guard_fails_the_required_gate_with_migration_guidance():
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = spec["jobs"]["gate"]["steps"]
    names = [step.get("name") for step in steps]
    assert "Reject Git lessons/ PR entry (D1 sole-source switch freeze)" in names
    step = next(s for s in steps if s.get("name") == "Reject Git lessons/ PR entry (D1 sole-source switch freeze)")
    assert "steps.changed.outputs.any_changed == 'true'" in step["if"]
    script = step["run"]
    assert "misakanet_write_lesson" in script
    assert "submit_intake" in script
    assert "CORPUS_FREEZE=1" in script
    assert "exit 1" in script
    guard_index = names.index(step["name"])
    changed_index = names.index("Get changed lesson files")
    assert guard_index > changed_index, "the guard needs the changed-files output it tests"
    assert guard_index < names.index("Classify added vs modified lesson files"), (
        "the PR must fail before the legacy Git gate tries to accept lesson files"
    )


def test_contribution_guide_points_contributors_away_from_git_lesson_prs():
    text = (REPO / "docs" / "agents" / "retrieval-and-contribution.md").read_text(encoding="utf-8")
    assert "Git `lessons/` PR 入口关闭" in text
    assert "misakanet_write_lesson" in text and "submit_intake" in text


def test_changed_lesson_files_detection_includes_top_level_lessons_md():
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = spec["jobs"]["gate"]["steps"]
    step = next(s for s in steps if s.get("name") == "Get changed lesson files")
    patterns = [line.strip() for line in step["with"]["files"].splitlines() if line.strip()]
    assert "lessons/**/*.md" in patterns
    assert "lessons/*.md" in patterns, (
        "top-level lessons/<name>.md must trigger the closed Git lessons/ PR entry guard"
    )
