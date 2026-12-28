#!/usr/bin/env python3
"""A *held* run is not a missing DCO context — the dco-context-watch false positive (#6871).

`dco-context-watch.yml` opens "Required DCO context missing on a pull request" for every open pull
request whose head commit carries no `DCO / Signed-off-by` check run. That misses the fact that
GitHub can **hold** a `pull_request` run instead of running it:

* a first-time contributor's push waits for a maintainer's approval — `conclusion: action_required`;
* an environment-protected job waits as `status: waiting`/`pending` (its `pending_deployments` names
  the gate);
* a run queued behind such an approval is `status: requested`.

A held run publishes **no check run at all**, so the head looks empty while the DCO job is merely
waiting to be allowed to run. Measured on #6870 (2026-12-24): head `46424a2` carried **0** check runs
and **14** check suites — 12 `action_required` + 2 `startup_failure` — and its own `pr-checks.yml`
run (`Misaka Network Agent Auditor`) was `action_required`. The old watcher reported that as "missing
DCO"; it is not.

The fix scopes the decision to the DCO **producer's own** run (`pr-checks.yml`) so an unrelated held
workflow cannot mask a genuine gap. These tests replay the workflow's inline github-script body
against stubbed GitHub responses (`dco_context_watch_replay.cjs`) so both directions are pinned:

* held / action_required / waiting → **not** in `missing`, no tracking issue;
* a genuinely absent DCO conclusion (no held producer run) → **still** reported (negative control);
* an unrelated held workflow → does not suppress a real gap (detection power preserved);
* the happy path (DCO check run present) → not reported.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
WATCHER = REPO / ".github" / "workflows" / "dco-context-watch.yml"
HARNESS = Path(__file__).resolve().parent / "dco_context_watch_replay.cjs"
NODE = shutil.which("node")

#: A commit far older than the watcher's 60-minute threshold, so age never short-circuits the loop.
OLD_COMMIT = "2026-12-01T00:00:00Z"

#: #6870's real head, from the issue this fixes.
HEAD_6870 = "46424a2d5f2cb44ca3cd111eb1cf76881649105b"

#: The DCO producer workflow — the `DCO / Signed-off-by` job lives in `pr-checks.yml`, whose workflow
#: *name* is "Misaka Network Agent Auditor".
DCO_PRODUCER_PATH = ".github/workflows/pr-checks.yml"


def load_script() -> str:
    doc = yaml.safe_load(WATCHER.read_text(encoding="utf-8"))
    for job in (doc.get("jobs") or {}).values():
        for step in job.get("steps", []):
            if str(step.get("uses", "")).startswith("actions/github-script"):
                return str((step.get("with") or {}).get("script", ""))
    raise AssertionError(f"{WATCHER.name} has no actions/github-script step")


def code_only(script: str) -> str:
    """The script with `//` comments stripped, so prose cannot satisfy a text assertion."""
    return "\n".join(re.sub(r"//.*$", "", line) for line in script.splitlines())


def replay(tmp_path: Path, *, check_runs, workflow_runs, pulls=None, existing_issues=None, mergeable=True) -> dict:
    spec = {
        "pulls": pulls if pulls is not None else [
            {"number": 6870, "title": "Fix #6868: held PR", "head": {"sha": HEAD_6870}},
        ],
        "existingIssues": existing_issues or [],
        "checkRuns": check_runs,
        "workflowRuns": workflow_runs,
        "commitDate": OLD_COMMIT,
        "mergeable": mergeable,
    }
    script_file = tmp_path / "script.js"
    script_file.write_text(load_script(), encoding="utf-8")
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps(spec), encoding="utf-8")
    proc = subprocess.run(
        [NODE, str(HARNESS), str(script_file), str(spec_file)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    result = json.loads(proc.stdout)
    assert result["ok"], result.get("error")
    return result


requires_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


# ── behavioural replay (the fix, both directions) ────────────────────────────────────────────────

@requires_node
def test_action_required_run_is_held_not_missing(tmp_path: Path) -> None:
    """#6870's exact shape: no check run, the `pr-checks.yml` run held at `action_required`."""
    result = replay(
        tmp_path,
        check_runs=[],
        workflow_runs=[
            {"path": DCO_PRODUCER_PATH, "status": "completed", "conclusion": "action_required"},
        ],
    )
    assert result["missingCount"] == 0, result
    assert result["createdIssueCount"] == 0, result
    assert "held, not missing" in result["heldHeading"], result


@requires_node
def test_waiting_deployment_run_is_held_not_missing(tmp_path: Path) -> None:
    """An environment-protected job waits as `status: waiting`/`pending` — also not missing."""
    for status in ("waiting", "pending", "requested"):
        result = replay(
            tmp_path,
            check_runs=[],
            workflow_runs=[{"path": DCO_PRODUCER_PATH, "status": status, "conclusion": None}],
        )
        assert result["missingCount"] == 0, (status, result)
        assert result["createdIssueCount"] == 0, (status, result)


@requires_node
def test_genuinely_missing_dco_is_still_reported(tmp_path: Path) -> None:
    """Negative control: the producer ran to completion but no `DCO / Signed-off-by` check exists.

    That is a real gap — the head is old, nothing is held — and the watcher must still open the
    tracking issue. This is the half a naive "ignore anything without a check run" fix would break.
    """
    result = replay(
        tmp_path,
        check_runs=[],
        workflow_runs=[
            {"path": DCO_PRODUCER_PATH, "status": "completed", "conclusion": "success"},
        ],
    )
    assert result["missingCount"] == 1, result
    assert result["createdIssueCount"] == 1, result
    assert "#6870" in result["createdIssueBodies"][0], result


@requires_node
def test_no_producer_run_at_all_is_reported(tmp_path: Path) -> None:
    """The producer never ran and nothing is held (e.g. branch predates the DCO job) — a real gap."""
    result = replay(tmp_path, check_runs=[], workflow_runs=[])
    assert result["missingCount"] == 1, result
    assert result["createdIssueCount"] == 1, result


@requires_node
def test_an_unrelated_held_workflow_does_not_mask_a_real_gap(tmp_path: Path) -> None:
    """Detection power: only the DCO *producer's* held run counts. A held `pr-shape.yml` must not
    hide a genuine missing DCO — otherwise any held workflow in the repo silences the watcher."""
    result = replay(
        tmp_path,
        check_runs=[],
        workflow_runs=[
            {"path": ".github/workflows/pr-shape.yml", "status": "completed", "conclusion": "action_required"},
        ],
    )
    assert result["missingCount"] == 1, result
    assert result["createdIssueCount"] == 1, result


@requires_node
def test_a_present_dco_check_run_is_not_reported(tmp_path: Path) -> None:
    """Positive control: the context is there (even if the run is red) — the watcher stays quiet."""
    result = replay(
        tmp_path,
        check_runs=[{"name": "DCO / Signed-off-by", "status": "completed", "conclusion": "failure"}],
        workflow_runs=[],
    )
    assert result["missingCount"] == 0, result
    assert result["createdIssueCount"] == 0, result


@requires_node
@pytest.mark.parametrize("mergeable, marked", [(False, True), (True, False), (None, False)])
def test_a_conflicted_pull_request_is_reported_with_its_cause(tmp_path: Path, mergeable, marked) -> None:
    """A conflicted head gets no `pull_request` run: still listed, and marked with the remedy."""
    result = replay(tmp_path, check_runs=[], workflow_runs=[], mergeable=mergeable)
    assert result["missingCount"] == 1, result
    body = result["createdIssueBodies"][0]
    entry = next(line for line in body.splitlines() if line.startswith("- **#6870**"))
    assert ("**merge conflict**" in entry) is marked, entry


# ── code shape: the fix is real, not merely commented ────────────────────────────────────────────

def test_watcher_reads_the_producers_workflow_runs() -> None:
    body = code_only(load_script())
    assert "actions.listWorkflowRunsForRepo" in body, (
        "the watcher no longer reads workflow runs, so it cannot tell a held run from a missing one")
    assert "actions.listWorkflowRuns(" not in body, (
        "the watcher calls `actions.listWorkflowRuns`, which requires a `workflow_id`; called with "
        "only `head_sha` octokit requests `/actions/workflows//runs` and every run fails 404")
    assert "pr-checks.yml" in body, (
        "the held-run check is not scoped to the DCO producer (`pr-checks.yml`); an unrelated held "
        "workflow could then mask a genuine missing context")


@requires_node
def test_the_held_check_uses_the_head_sha_route(tmp_path: Path) -> None:
    """The held-run read goes through the route that accepts `head_sha` without `workflow_id`.

    Regression for the 404 that broke every watcher run after #6960: the inline script called
    `github.rest.actions.listWorkflowRuns({...context.repo, head_sha: sha})`, omitting the
    required `workflow_id`. The stubbed replay now builds the same URL octokit does, so the old
    call fails every held-run test; this asserts the working route is the one actually taken.
    """
    result = replay(
        tmp_path,
        check_runs=[],
        workflow_runs=[
            {"path": DCO_PRODUCER_PATH, "status": "completed", "conclusion": "action_required"},
        ],
    )
    calls = [c for c in result["apiCalls"] if c["method"] == "actions.listWorkflowRunsForRepo"]
    assert calls, result["apiCalls"]
    assert calls[0]["args"].get("head_sha") == HEAD_6870, calls[0]
    assert not [c for c in result["apiCalls"] if c["method"] == "actions.listWorkflowRuns"], (
        "the held check still calls the workflow-scoped route that needs a workflow_id")


@requires_node
def test_replay_harness_rejects_the_buggy_workflow_run_call(tmp_path: Path) -> None:
    """Anti-false-green: the exact pre-fix call shape must make the harness fail.

    The old harness stubbed `listWorkflowRuns` as `async () => ({data: {workflow_runs}})` — it
    ignored its arguments, so a missing `workflow_id` looked fine locally while the live API
    answered 404. This drives the harness with a script that makes the old call and requires it
    to fail with that 404; if the harness ever goes back to ignoring route params, this test goes
    red and the held-run tests stop being able to catch the regression.
    """
    buggy = tmp_path / "buggy.js"
    buggy.write_text(
        "const { data } = await github.rest.actions.listWorkflowRuns({\n"
        "  ...context.repo, head_sha: '46424a2d5f2cb44ca3cd111eb1cf76881649105b', per_page: 100, page: 1,\n"
        "});\n"
        "core.info(JSON.stringify(data));\n",
        encoding="utf-8",
    )
    spec = tmp_path / "spec.json"
    spec.write_text(
        json.dumps({"pulls": [], "existingIssues": [], "checkRuns": [], "workflowRuns": []}),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [NODE, str(HARNESS), str(buggy), str(spec)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert proc.returncode != 0, (
        "the replay harness accepted `actions.listWorkflowRuns` without a `workflow_id` — that is "
        "the call that 404s on every live run")
    result = json.loads(proc.stdout)
    assert not result["ok"], result
    assert "404" in result["error"] or "Not Found" in result["error"], result["error"]


def test_watcher_treats_action_required_and_waiting_as_held() -> None:
    body = code_only(load_script())
    assert "action_required" in body, "the watcher does not recognise `action_required` (held) runs"
    for status in ("waiting", "pending", "requested"):
        assert f"'{status}'" in body, f"the watcher does not treat `{status}` runs as held"


def test_held_prs_are_not_pushed_into_missing() -> None:
    """The held branch must `continue` before `missing.push`, or the fix is cosmetic."""
    body = code_only(load_script())
    held_push = body.find("held.push(")
    missing_push = body.find("missing.push(")
    assert held_push != -1 and missing_push != -1, "expected both a held[] and a missing[] push"
    # The held check sits inside the loop, before the only `missing.push`.
    assert "dcoRunIsHeld" in body, "the watcher does not call the held-run detector"
    assert 0 <= body.find("dcoRunIsHeld(sha)") < missing_push, (
        "the held check must run before a pull request is added to `missing`")


def test_the_held_run_requires_actions_read_permission() -> None:
    doc = yaml.safe_load(WATCHER.read_text(encoding="utf-8"))
    assert doc["permissions"].get("actions") == "read", (
        "listing a pull request's workflow runs needs `actions: read`; without it the held check "
        "always sees an empty run list and every held run reads back as missing")
