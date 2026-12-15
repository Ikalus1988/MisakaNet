#!/usr/bin/env python3
"""Dispatch behaviour of `auto-accept-answers.yml` (#6686 B).

The daily promotion pass was schedule-only, so the live quarantined rows could not even be
dry-run by hand. The workflow now accepts `mode=quarantine|promote|recheck|promote_recheck` and
keeps the two safety rules:

* `issue_comment` never reaches the promotion step;
* a manual promote/recheck is a dry run unless `promote_apply=true`, while the schedule keeps
  its unconditional `--apply`.

These tests run the actual step shell with a stub `python3` that records its argv.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import yaml

from posix_shell import require_posix_shell

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "auto-accept-answers.yml"
SPEC = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
ON = SPEC.get("on") or SPEC.get(True) or {}
STEPS = {step.get("name"): step for step in SPEC["jobs"]["quarantine"]["steps"]}


def _run(step_name: str, tmp_path: Path, **env: str) -> list[str]:
    """Execute one step's shell with a stub `python3`; return the recorded argv."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    record = tmp_path / f"{step_name.replace(' ', '_')}.argv"
    stub = bin_dir / "python3"
    stub.write_text(
        "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$RECORD\"\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    step_env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "RECORD": str(record),
        "EVENT_NAME": "workflow_dispatch",
        "ISSUE": "",
        "COMMENT_ID": "",
        "APPLY_INPUT": "",
        "MODE": "",
        "PROMOTE_APPLY": "false",
        **env,
    }
    proc = subprocess.run(
        [require_posix_shell(), "-c", STEPS[step_name]["run"]],
        cwd=tmp_path,
        env=step_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    return record.read_text(encoding="utf-8").splitlines()


def test_dispatch_modes_exist_and_promotion_defaults_to_dry_run():
    inputs = ON["workflow_dispatch"]["inputs"]
    assert inputs["mode"]["type"] == "choice"
    assert inputs["mode"]["default"] == "quarantine"
    assert inputs["mode"]["options"] == [
        "quarantine", "promote", "recheck", "promote_recheck"]
    assert inputs["promote_apply"]["type"] == "boolean"
    assert inputs["promote_apply"]["default"] is False
    assert SPEC["permissions"] == {"contents": "read", "issues": "read"}


def test_issue_comment_can_never_reach_promotion():
    promote_if = STEPS["Promote and recheck answers (schedule or manual dispatch)"]["if"]
    assert "github.event_name == 'schedule'" in promote_if
    assert "github.event_name == 'workflow_dispatch'" in promote_if
    assert "issue_comment" not in promote_if
    quarantine_if = STEPS["Quarantine the candidate answer"]["if"]
    assert "github.event_name != 'workflow_dispatch'" in quarantine_if
    assert "inputs.mode == 'quarantine'" in quarantine_if


def test_dispatch_inputs_are_passed_through_env_not_script_text():
    for step in STEPS.values():
        run = step.get("run") or ""
        assert "${{ inputs." not in run, step.get("name")


def test_schedule_keeps_quarantine_apply_and_promotion_apply(tmp_path):
    assert _run("Quarantine the candidate answer", tmp_path, EVENT_NAME="schedule",
                APPLY_INPUT="") == [
        "scripts/auto_accept_answers.py", "--scan", "--limit", "20", "--apply"]
    assert _run("Promote and recheck answers (schedule or manual dispatch)", tmp_path,
                EVENT_NAME="schedule") == [
        "scripts/auto_accept_answers.py", "--promote", "--recheck", "--apply"]


def test_manual_promote_recheck_is_dry_run_unless_promote_apply_true(tmp_path):
    step = "Promote and recheck answers (schedule or manual dispatch)"
    cases = [
        ("promote", "false", ["--promote"]),
        ("promote", "true", ["--promote", "--apply"]),
        ("recheck", "false", ["--recheck"]),
        ("recheck", "true", ["--recheck", "--apply"]),
        ("promote_recheck", "false", ["--promote", "--recheck"]),
        ("promote_recheck", "true", ["--promote", "--recheck", "--apply"]),
    ]
    for mode, apply, expected in cases:
        assert _run(step, tmp_path, MODE=mode, PROMOTE_APPLY=apply) == [
            "scripts/auto_accept_answers.py", *expected], (mode, apply)


def test_manual_quarantine_keeps_its_apply_switch(tmp_path):
    step = "Quarantine the candidate answer"
    base = {"EVENT_NAME": "workflow_dispatch", "MODE": "quarantine",
            "ISSUE": "123", "COMMENT_ID": "456"}
    assert _run(step, tmp_path, **base, APPLY_INPUT="false") == [
        "scripts/auto_accept_answers.py", "--issue", "123", "--comment-id", "456"]
    assert _run(step, tmp_path, **base, APPLY_INPUT="true") == [
        "scripts/auto_accept_answers.py", "--issue", "123", "--comment-id", "456", "--apply"]


def test_unknown_dispatch_mode_fails_closed(tmp_path):
    proc = subprocess.run(
        [require_posix_shell(), "-c", STEPS["Validate dispatch mode"]["run"]],
        env={"PATH": os.environ.get("PATH", ""), "MODE": "bogus"},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )
    assert proc.returncode != 0
    assert "unknown dispatch mode" in proc.stderr
    ok = subprocess.run(
        [require_posix_shell(), "-c", STEPS["Validate dispatch mode"]["run"]],
        env={"PATH": os.environ.get("PATH", ""), "MODE": "promote_recheck"},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )
    assert ok.returncode == 0, ok.stderr
