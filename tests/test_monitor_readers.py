"""A scheduled check with no reader is a check nobody runs.

`docs/maintainer/heartbeat.md` and the probes written after it (`d1-cost`, `seo-watch`,
`deploy-freshness`, `workers-builds-watch`, `registry-drift-watch`) share one shape: the job goes red
**and** reports through a single issue that the next clean run closes. Until 2026-11-30 two scheduled
monitors did only the first half — `external-asset-integrity` (weekly CDN/SRI) and
`nightly-mirror-consistency` (daily corpus mirror) — so a failure was a red row in a tab nobody has
a reason to open.

These tests pin the four things that make the reader real, each of them a way the shape can silently
degrade back:

1. the job still **fails** on a bad result (a reader is not a replacement for a verdict);
2. the verdict is captured **before** the step fails, or the reporter has nothing to branch on;
3. the reporter runs `always()` — a `success()` condition reports only when nothing is wrong;
4. "the check never produced a verdict" is **not** read as "the check passed" (`${EXIT:-2}`), which is
   the same distinction `d1-cost.yml` and `seo-watch.yml` make with their exit-2 branches.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"

#: Scheduled monitors that must report through an issue. Extending this list is the point of the
#: gate: a new monitor that only goes red belongs here with a reader added first.
MONITORS = {
    "external-asset-integrity.yml": "[asset-integrity]",
    "nightly-mirror-consistency.yml": "[nightly-mirror]",
}


def _workflow(name: str) -> tuple[str, dict]:
    path = WORKFLOWS / name
    assert path.is_file(), f"{name} no longer exists — update MONITORS with it"
    text = path.read_text(encoding="utf-8")
    return text, yaml.safe_load(text)


def _steps(data: dict) -> list[dict]:
    job = list(data["jobs"].values())[0]
    return job["steps"]


def _reporter_steps(data: dict) -> list[dict]:
    return [step for step in _steps(data)
            if "gh issue create" in step.get("run", "") or "gh issue close" in step.get("run", "")]


@pytest.mark.parametrize("name", sorted(MONITORS))
def test_the_monitor_can_actually_open_and_close_an_issue(name):
    text, data = _workflow(name)
    assert data["permissions"].get("issues") == "write", (
        f"{name}: reporting through an issue needs `issues: write`")
    assert "gh issue create" in text and "gh issue close" in text, (
        f"{name}: the one-issue shape needs both halves — open on a bad result, close on a clean one")
    assert MONITORS[name] in text, (
        f"{name}: the issue title tag {MONITORS[name]!r} is missing — the reporter finds its own "
        "issue by that tag, so a renamed tag opens a new issue every run")


@pytest.mark.parametrize("name", sorted(MONITORS))
def test_the_reporter_runs_even_when_the_check_failed(name):
    """`if: success()` reports only when nothing is wrong — the one case that needs no report."""
    _text, data = _workflow(name)
    reporters = _reporter_steps(data)
    assert reporters, f"{name}: no step opens or closes an issue"
    for step in reporters:
        condition = str(step.get("if", ""))
        assert "always()" in condition, (
            f"{name}: the reporting step is guarded by {condition!r}; on a failure it must still run")
        assert "success()" not in condition, (
            f"{name}: a `success()` guard would report only on the runs that need no report")


@pytest.mark.parametrize("name", sorted(MONITORS))
def test_the_verdict_is_recorded_before_the_step_fails(name):
    """A failing `run:` ends the step; a reporter that reads its output then has nothing to read."""
    _text, data = _workflow(name)
    checker_markers = ("check_mirror_consistency", "check_external_asset_integrity")
    checkers = [step for step in _steps(data)
                if step.get("id") and any(m in step.get("run", "") for m in checker_markers)]
    assert checkers, f"{name}: no step id marks the checker, so nothing can read its verdict"
    for step in checkers:
        body = step["run"]
        assert "GITHUB_OUTPUT" in body and "exit=$RC" in body, (
            f"{name}: the checker must write `exit=<code>` to $GITHUB_OUTPUT")
        assert body.index("exit=$RC") < body.index('exit "$RC"'), (
            f"{name}: the code has to be recorded *before* the step exits non-zero")
        assert 'exit "$RC"' in body, (
            f"{name}: the step must still fail — a reader is not a replacement for the verdict")


@pytest.mark.parametrize("name", sorted(MONITORS))
def test_a_missing_exit_code_is_not_read_as_success(name):
    """`${EXIT:-2}`: no verdict is 'unknown', not 'fine'. Same rule as the exit-2 branch elsewhere."""
    text, _data = _workflow(name)
    assert "${EXIT:-2}" in text, (
        f"{name}: the reporter must default a missing exit code to a *bad* value; `\"$EXIT\" = \"0\"` "
        "with an empty EXIT would take the close-issue branch for a run that never checked anything")
    assert 'steps.' in text and 'outputs.exit' in text, (
        f"{name}: the reporter should read the checker's recorded verdict from steps.<id>.outputs.exit")
