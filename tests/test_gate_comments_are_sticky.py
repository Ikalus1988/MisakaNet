#!/usr/bin/env python3
"""A gate comment is a **status**, so it updates one comment instead of stacking a new one.

Measured 2026-12-14 on the bot PR #6492: **1,267** comments, 630 of them
`Lesson Quality Gate` and 631 `Provenance gate`. The PR had been pushed ~630 times, and each push
ran both gates; each run called `issues.createComment`. The comment count therefore tracked
**pushes**, not findings — the two numbers that matter (is the gate green, what did it say) were
buried in a scroll nobody can read, and every one of those comments fired a notification.

The fix is a marker + `updateComment`: a run that finds its own marker replaces it, only the first
run on a PR creates one. This test pins the shape, because the failure it prevents is silent —
a `createComment` reintroduced later looks correct in review and only shows up as a growing
comment count weeks later.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]

# `lesson-gate.yml`'s sticky comment was retired with the Git `lessons/` PR quality gate (Stage 4 /
# S4-3): the required `gate` check now only rejects Git `lessons/` PR entry and reports the
# no-lessons migration notice in its step summary/annotation instead of posting a PR comment.
CASES = [
    (".github/workflows/provenance-gate.yml", "<!-- gate-comment:provenance -->"),
]


def _comment_script(path: Path) -> str:
    """The `github-script` step that posts the gate verdict — found by what it calls, not by name."""
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            script = (step.get("with") or {}).get("script") or ""
            if "createComment" in script or "updateComment" in script:
                return script
    raise AssertionError(f"{path.name}: no step posts a comment any more — re-read this test")


@pytest.mark.parametrize("rel,marker", CASES, ids=[c[0].split("/")[-1] for c in CASES])
def test_the_gate_updates_one_marked_comment(rel, marker):
    script = _comment_script(REPO / rel)
    assert marker in script, (
        f"{rel}: the comment has no marker, so no later run can find it to update — "
        "each run will create another one")
    assert "github.paginate(github.rest.issues.listComments" in script, (
        f"{rel}: the existing comment is not looked up, so the marker can never be found on a "
        "thread longer than one page")
    assert "updateComment" in script, f"{rel}: nothing updates the existing comment"
    assert "createComment" in script, f"{rel}: the first run on a PR still has to create one"

    # `createComment` must be the `else` branch: a script that updates *and* also creates on every
    # run would keep the old growth while looking fixed.
    else_at = script.index("} else {")
    create_at = script.index("createComment")
    assert else_at < create_at, f"{rel}: createComment runs before the update branch — it is not the fallback"
    assert script.count("createComment") == 1, f"{rel}: more than one createComment call"
