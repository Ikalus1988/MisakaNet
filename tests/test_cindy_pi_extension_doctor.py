#!/usr/bin/env python3
"""The Pi-extension doctor must classify the three real states without touching the real profile.

The plugin cannot inspect Pi's package configuration from its sandbox, so the honest product path
is guidance plus a manual outside-the-product diagnostics script. That script is only useful if its
three verdicts are real, so this test builds temporary profile directories shaped like Cindy's:

    stale local path (an old worktree)  -> STALE_LOCAL_SOURCE, exit 2
    valid package source                 -> OK, exit 0
    missing/empty configuration          -> NOT_INSTALLED, exit 3
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "cindy_pi_extension_doctor.py"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def make_profile(root: Path, *, packages=None, approved=None, run_tmp_packages=None) -> Path:
    home = root / "pi-package-home"
    home.mkdir(parents=True, exist_ok=True)
    if packages is not None:
        (home / "settings.json").write_text(json.dumps({"packages": packages}), encoding="utf-8")
    if approved is not None:
        (home / "cindy-package-state.json").write_text(
            json.dumps({"version": 3, "approvedExtensionSources": approved}), encoding="utf-8"
        )
    if run_tmp_packages is not None:
        tmp = home / "run-tmp" / "case-1"
        tmp.mkdir(parents=True, exist_ok=True)
        (tmp / "settings.json").write_text(json.dumps({"packages": run_tmp_packages}), encoding="utf-8")
    return root


def test_script_exists_and_help_runs():
    assert SCRIPT.is_file()
    assert run("--help").returncode == 0


def test_stale_local_source_points_at_removed_worktree(tmp_path: Path):
    profile = make_profile(
        tmp_path / "cindy-stale",
        packages=["..\\..\\..\\..\\MisakaNet\\.cindy-worktrees\\pi-extension\\packages\\pi-misakanet"],
        approved=["..\\..\\..\\..\\MisakaNet\\.cindy-worktrees\\pi-extension\\packages\\pi-misakanet"],
    )
    result = run("--profile-dir", str(profile))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "verdict: STALE_LOCAL_SOURCE" in result.stdout
    assert "设置 → Pi 扩展 → 管理扩展" in result.stdout
    assert "npm:misakanet" in result.stdout
    assert "missing" in result.stdout


def test_valid_npm_or_existing_local_source_is_ok(tmp_path: Path):
    npm_profile = make_profile(tmp_path / "cindy-ok-npm", packages=["npm:misakanet"], run_tmp_packages=None)
    result = run("--profile-dir", str(npm_profile))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "verdict: OK" in result.stdout
    assert "/misakanet" in result.stdout

    local_dir = tmp_path / "real-extension"
    local_dir.mkdir()
    local_profile = make_profile(
        tmp_path / "cindy-ok-local",
        packages=[str(local_dir)],
        run_tmp_packages=[str(local_dir)],
    )
    local = run("--profile-dir", str(local_profile))
    assert local.returncode == 0, local.stdout + local.stderr
    assert "verdict: OK" in local.stdout
    assert "1 with packages" in local.stdout


def test_missing_or_empty_configuration_is_not_installed(tmp_path: Path):
    empty_profile = tmp_path / "cindy-empty"
    empty_profile.mkdir()
    result = run("--profile-dir", str(empty_profile))
    assert result.returncode == 3, result.stdout + result.stderr
    assert "verdict: NOT_INSTALLED" in result.stdout
    assert "npm:misakanet" in result.stdout

    blank = make_profile(tmp_path / "cindy-blank", packages=[])
    blank_result = run("--profile-dir", str(blank))
    assert blank_result.returncode == 3
    assert "verdict: NOT_INSTALLED" in blank_result.stdout


def test_json_output_is_machine_readable(tmp_path: Path):
    profile = make_profile(tmp_path / "cindy-json", packages=["npm:misakanet"])
    result = run("--profile-dir", str(profile), "--json")
    assert result.returncode == 0
    doc = json.loads(result.stdout)
    assert doc["verdict"] == "OK"
    assert doc["exit_code"] == 0
    assert doc["sources"][0]["raw"] == "npm:misakanet"
