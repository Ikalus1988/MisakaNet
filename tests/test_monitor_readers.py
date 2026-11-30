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

import re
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
    # The two daily probes of the live surface. Both had a job summary and an artifact — which is a
    # reader only for someone who already suspects something, i.e. not a reader.
    "site-health.yml": "[site-health]",
    "ttfb.yml": "[ttfb]",
}

#: Monitors whose two verdicts fail for different reasons, so only one of them may open an issue.
#: `ttfb.yml` states the split itself: a slow timing row is usually the runner's link ("re-run before
#: changing anything"), while a body that stops before its announced end is a defect (#5245).
PARTIAL_READERS = {
    "ttfb.yml": ("steps.body.outcome", "timing"),
}


def _workflow(name: str) -> tuple[str, dict]:
    path = WORKFLOWS / name
    assert path.is_file(), f"{name} no longer exists — update MONITORS with it"
    text = path.read_text(encoding="utf-8")
    return text, yaml.safe_load(text)


def _steps(data: dict) -> list[dict]:
    """Every step of every job.

    A monitor may split its measuring job from its reporting job — `site-health.yml` does, because
    `test_site_health_wiring.py` pins that the probe asks for no write permissions. So this walks all
    jobs rather than the first one.
    """
    return [step for job in data["jobs"].values() for step in job.get("steps", [])]


def _reporter_steps(data: dict) -> list[dict]:
    return [step for step in _steps(data)
            if "gh issue create" in step.get("run", "") or "gh issue close" in step.get("run", "")]


def _checker_steps(data: dict) -> list[dict]:
    markers = ("check_mirror_consistency", "check_external_asset_integrity",
               "site_health_check", "bench_ttfb", "probe_mcp_body")
    return [step for step in _steps(data)
            if step.get("id") and any(m in step.get("run", "") for m in markers)]


@pytest.mark.parametrize("name", sorted(MONITORS))
def test_the_monitor_can_actually_open_and_close_an_issue(name):
    text, data = _workflow(name)
    perms = [(data.get("permissions") or {})] + [(j.get("permissions") or {}) for j in data["jobs"].values()]
    assert any(p.get("issues") == "write" for p in perms), (
        f"{name}: reporting through an issue needs `issues: write` — on the workflow or on the job "
        "that reports")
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
    # Either the step itself always runs, or the job containing it does (`needs:` + `if: always()`).
    always = any("always()" in str(step.get("if", "")) or
                 any("always()" in str(job.get("if", "")) and step in job.get("steps", [])
                     for job in data["jobs"].values())
                 for step in reporters)
    assert always, f"{name}: no reporting path runs on a failed run"
    for step in reporters:
        condition = str(step.get("if", ""))
        assert "success()" not in condition and "success()" not in str(data), (
            f"{name}: a `success()` guard would report only on the runs that need no report")


#: Workflows whose verdict travels as an integer exit code. `ttfb.yml` instead reads
#: `steps.<id>.outcome`, because its two measurements must not mask each other.
EXIT_CODE_MONITORS = tuple(sorted(set(MONITORS) - {"ttfb.yml"}))


@pytest.mark.parametrize("name", EXIT_CODE_MONITORS)
def test_the_verdict_is_recorded_before_the_step_fails(name):
    """A failing `run:` ends the step; a reporter that reads its output then has nothing to read."""
    _text, data = _workflow(name)
    checkers = _checker_steps(data)
    assert checkers, f"{name}: no step id marks the checker, so nothing can read its verdict"
    for step in checkers:
        body = step["run"]
        recorded = re.search(r"exit=\$(\w+)", body)
        assert "GITHUB_OUTPUT" in body and recorded, (
            f"{name}: the checker must write `exit=<code>` to $GITHUB_OUTPUT")
        var = recorded.group(1)
        assert f'exit "${var}"' in body, (
            f"{name}: the step must still fail with the code it recorded — a reader is not a "
            f"replacement for the verdict")
        assert body.index(f"exit=${var}") < body.index(f'exit "${var}"'), (
            f"{name}: the code has to be recorded *before* the step exits non-zero")


def test_the_two_measurements_in_ttfb_are_independent():
    """In sequence, the first verdict masks the second: a slow day also skipped the body check."""
    _text, data = _workflow("ttfb.yml")
    by_id = {step.get("id"): step for step in _steps(data) if step.get("id")}
    assert "always()" in str(by_id["body"].get("if", "")), (
        "the body-integrity step must run even when the timing step failed, or a timing regression "
        "silently skips the check that finds truncated bodies")
    assert any("steps.body.outcome" in step.get("run", "") for step in _steps(data)), (
        "nothing reads `steps.body.outcome` — the body verdict has to be visible to the reader")
    assert any(step.get("name", "").startswith("Verdict") and "failure" in step.get("run", "")
               for step in _steps(data)), (
        "a verdict step has to fail the job for *either* half, since neither step aborts the other now")


@pytest.mark.parametrize("name", sorted(PARTIAL_READERS))
def test_a_partial_reader_keys_on_the_half_that_means_a_defect(name):
    """Reporting the noisy half through issues teaches people to ignore the one that matters."""
    key, noisy = PARTIAL_READERS[name]
    text, data = _workflow(name)
    reporters = _reporter_steps(data)
    assert reporters, f"{name}: no reporter"
    assert any(key in step.get("run", "") or key in str(step.get("env", {}))
               for step in reporters), (
        f"{name}: the reporter must key on `{key}`, not on the job's colour")
    # The noisy half still has to reach the job colour.
    assert "Verdict" in text, f"{name}: the {noisy} half must still fail the job"


@pytest.mark.parametrize("name", sorted(MONITORS))
def test_the_reporter_has_a_verdict_to_branch_on(name):
    """The reporter must read a *recorded verdict*, not the job's colour at that moment."""
    _text, data = _workflow(name)
    reporters = _reporter_steps(data)
    blob = "".join(step.get("run", "") + str(step.get("env", {})) for step in reporters)
    reads_a_verdict = (".outputs." in blob and ("steps." in blob or "needs." in blob))         or ".outcome" in blob
    assert reads_a_verdict, (
        f"{name}: the reporter branches on nothing it can read — it should read "
        "`steps.<id>.outputs.exit` / `needs.<job>.outputs.exit` (exit-code shape) or "
        "`steps.<id>.outcome` (Actions' own record)")


@pytest.mark.parametrize("name", sorted(MONITORS))
def test_an_unknown_verdict_is_not_read_as_fine(name):
    """A run that never produced a verdict must not take the "all clean, close the issue" branch."""
    text, _data = _workflow(name)
    defaults_to_bad = "${EXIT:-2}" in text or "${EXIT:-1}" in text
    # `!= "success"` is the same property for the outcome shape: `skipped`, `cancelled` and an empty
    # value are all "not success", so none of them can reach the close-issue branch.
    treats_non_success_as_bad = '!= "success"' in text
    assert defaults_to_bad or treats_non_success_as_bad, (
        f"{name}: nothing guards the 'never ran' case — either default the exit code to a non-zero "
        "value (`${EXIT:-2}`) or compare the outcome against `\"success\"`")
