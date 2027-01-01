#!/usr/bin/env python3
"""Read-only Cindy plugin efficiency report / compare snapshot tests."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "cindy_plugin_efficiency_report.py"
SOCIAL = "_ns__local__misakanet"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def make_profile(tmp_path: Path, *, label: str = "owner-secret") -> tuple[Path, Path]:
    profile = tmp_path / "Cindy"
    owner = profile / "owners" / label
    state = owner / "ghost-install-state" / "plugin-instances.v2.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({
        "schemaVersion": 2,
        "instances": {
            SOCIAL: {"instanceKey": SOCIAL, "active": True},
            "_ns__local__other": {"instanceKey": "_ns__local__other", "active": True},
            "_root__misakanet": {"instanceKey": "_root__misakanet", "active": False},
        },
    }), encoding="utf-8")
    now = int(time.time() * 1000)
    ghost = owner / "ghost-fs" / SOCIAL
    ghost.mkdir(parents=True, exist_ok=True)
    (ghost / "checkpoint.json").write_text(json.dumps({
        "sessions": {
            "s-recent": {
                "turns": 3, "toolEvents": 10, "hookCalls": 5, "hookInjects": 2,
                "failures": [{"text": "x"}, {"text": "y"}],
                "updatedAt": now - 1000, "autoLookupDelivered": True,
                "autoLookupSent": 2, "agentSearched": True,
            },
            "s-old": {
                "turns": 1, "toolEvents": 4, "hookCalls": 1, "hookInjects": 0,
                "failures": [], "updatedAt": now - 3 * 24 * 3600 * 1000,
                "autoLookupDelivered": False, "autoLookupSent": 1, "agentSearched": False,
            },
        },
    }), encoding="utf-8")
    # Stale legacy backup must never be read when Library exists.
    stale = {
        "version": 1, "updatedAt": now, "clearedAt": 0, "dropped": 0,
        "scopes": {"s1": {"dir": "C:/secret", "updatedAt": now, "entries": [
            {"id": "stale", "error_sig": "pytest stale", "working_approach": "x",
             "anti_pattern": "y", "verify_cmd": "pytest", "hits": 99, "injected": 99, "adopted": 99},
        ]}},
    }
    (ghost / "memory").mkdir(parents=True, exist_ok=True)
    (ghost / "memory" / "local.json").write_text(json.dumps(stale), encoding="utf-8")

    library = owner / "libraries" / SOCIAL
    library.mkdir(parents=True, exist_ok=True)
    lib_memory = library / "memory" / "local.json"
    lib_memory.parent.mkdir(parents=True, exist_ok=True)
    lib_memory.write_text(json.dumps({
        "version": 1, "updatedAt": now, "clearedAt": 0, "dropped": 0,
        "scopes": {"s1": {"dir": "C:/secret-proj", "updatedAt": now, "entries": [
            {"id": "good", "error_sig": "pytest failed tests/test_x.py",
             "working_approach": "fix", "anti_pattern": "old", "verify_cmd": "pytest",
             "hits": 2, "injected": 3, "adopted": 1},
            {"id": "old", "error_sig": "ModuleNotFoundError: No module named x",
             "working_approach": "install", "anti_pattern": "failed", "verify_cmd": "pytest"},
            {"id": "noise", "error_sig": "edit | failed | README.md",
             "working_approach": "README.md", "anti_pattern": "README.md", "verify_cmd": "pytest"},
        ]}},
    }), encoding="utf-8")
    return profile, owner


METRIC_KEYS = (
    "sessionsTracked", "sessionsActive24h", "turns", "toolEvents", "hookCalls", "hookInjects",
    "failures", "autoLookupDelivered", "autoLookupSent", "agentSearched",
    "aScopes", "aEntries", "aHits", "aInjected", "aAdopted", "aNoiseCandidates",
)


def snapshot(label: str, values: dict) -> dict:
    metrics = {key: int(values.get(key, 0)) for key in METRIC_KEYS}
    return {
        "schema": "misakanet-cindy-efficiency-report",
        "schemaVersion": 1,
        "label": label,
        "generatedAt": "2027-01-01T00:00:00Z",
        "metrics": metrics,
        "aNoiseReasons": {},
        "coverage": {},
        "preflightSearch": {"available": False, "reason": "none", "samples": None},
        "warnings": [],
    }


def test_snapshot_prefers_library_memory_and_reports_stable_metrics(tmp_path: Path):
    profile, _ = make_profile(tmp_path)
    result = run("--profile-dir", str(profile), "--json")
    assert result.returncode == 0, result.stderr
    doc = json.loads(result.stdout)
    assert doc["schema"] == "misakanet-cindy-efficiency-report"
    assert doc["schemaVersion"] == 1
    assert doc["label"] is None, "no machine name or label is invented by default"
    m = doc["metrics"]
    assert m == {
        "sessionsTracked": 2,
        "sessionsActive24h": 1,
        "turns": 4,
        "toolEvents": 14,
        "hookCalls": 6,
        "hookInjects": 2,
        "failures": 2,
        "autoLookupDelivered": 1,
        "autoLookupSent": 3,
        "agentSearched": 1,
        "aScopes": 1,
        "aEntries": 3,
        "aHits": 2,
        "aInjected": 3,
        "aAdopted": 1,
        "aNoiseCandidates": 1,
    }
    assert doc["aNoiseReasons"]["path_only"] == 1
    cov = doc["coverage"]
    assert cov["instancesFound"] == 1, "only active misakanet instances are reported"
    assert cov["checkpointsRead"] == 1
    assert cov["memoriesRead"] == 1
    assert cov["libraryStorageInstances"] == 1
    assert cov["dataStorageInstances"] == 0
    assert doc["preflightSearch"]["available"] is False
    assert doc["preflightSearch"]["samples"] is None
    wire = result.stdout
    for secret in ("owner-secret", "C:/secret", "C:/secret-proj", "pytest failed tests/test_x.py", "README.md"):
        assert secret not in wire, f"default snapshot leaked private/path text: {secret}"


def test_label_is_optional_and_human_summary_is_available(tmp_path: Path):
    profile, _ = make_profile(tmp_path)
    tagged = run("--profile-dir", str(profile), "--label", "experiment", "--json")
    assert tagged.returncode == 0, tagged.stderr
    assert json.loads(tagged.stdout)["label"] == "experiment"
    human = run("--profile-dir", str(profile), "--label", "experiment")
    assert human.returncode == 0, human.stderr
    assert "label=experiment" in human.stdout
    assert "hookCalls=6" in human.stdout
    assert "preflight/search 样例：不可得" in human.stdout


def test_library_authority_missing_memory_does_not_fall_back_to_ghost_fs(tmp_path: Path):
    profile, owner = make_profile(tmp_path)
    lib_memory = owner / "libraries" / SOCIAL / "memory" / "local.json"
    lib_memory.unlink()
    result = run("--profile-dir", str(profile), "--json")
    assert result.returncode == 0, result.stderr
    doc = json.loads(result.stdout)
    assert doc["metrics"]["aEntries"] == 0, "must not read stale ghost-fs memory when Library exists"
    assert doc["metrics"]["aHits"] == 0
    assert doc["coverage"]["libraryStorageInstances"] == 1
    assert doc["coverage"]["memoriesMissing"] == 1
    assert "memory-missing" in doc["warnings"]


def test_legacy_ghost_fs_memory_is_used_only_when_library_dir_is_absent(tmp_path: Path):
    profile, owner = make_profile(tmp_path)
    lib_dir = owner / "libraries" / SOCIAL
    for child in sorted(lib_dir.rglob("*"), reverse=True):
        if child.is_file():
            child.unlink()
        elif child.is_dir():
            child.rmdir()
    lib_dir.rmdir()
    result = run("--profile-dir", str(profile), "--json")
    assert result.returncode == 0, result.stderr
    doc = json.loads(result.stdout)
    assert doc["metrics"]["aEntries"] == 1
    assert doc["metrics"]["aHits"] == 99
    assert doc["coverage"]["dataStorageInstances"] == 1
    assert doc["coverage"]["libraryStorageInstances"] == 0


def test_empty_and_missing_data_are_reported_as_zero_without_fabricating(tmp_path: Path):
    empty_owner = tmp_path / "empty-owner"
    empty_owner.mkdir()
    empty = run("--owner", str(empty_owner), "--json")
    assert empty.returncode == 0, empty.stderr
    doc = json.loads(empty.stdout)
    assert all(doc["metrics"][key] == 0 for key in METRIC_KEYS)
    assert doc["coverage"]["instancesFound"] == 0
    assert "no-instance-found" in doc["warnings"]

    # Active instance exists, but checkpoint/memory are missing and malformed files are not invented.
    state = empty_owner / "ghost-install-state" / "plugin-instances.v2.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({
        "schemaVersion": 2, "instances": {SOCIAL: {"active": True}},
    }), encoding="utf-8")
    missing = run("--owner", str(empty_owner), "--instance", SOCIAL, "--json")
    assert missing.returncode == 0, missing.stderr
    mdoc = json.loads(missing.stdout)
    assert all(mdoc["metrics"][key] == 0 for key in METRIC_KEYS)
    assert mdoc["coverage"]["instancesFound"] == 1
    assert mdoc["coverage"]["checkpointsMissing"] == 1
    assert mdoc["coverage"]["memoriesMissing"] == 1
    assert {"checkpoint-missing", "memory-missing"} <= set(mdoc["warnings"])

    ghost = empty_owner / "ghost-fs" / SOCIAL
    ghost.mkdir(parents=True, exist_ok=True)
    (ghost / "checkpoint.json").write_text("{not json", encoding="utf-8")
    (ghost / "memory").mkdir(parents=True, exist_ok=True)
    (ghost / "memory" / "local.json").write_text("{also not json", encoding="utf-8")
    bad = run("--owner", str(empty_owner), "--json")
    assert bad.returncode == 0, bad.stderr
    bdoc = json.loads(bad.stdout)
    assert all(bdoc["metrics"][key] == 0 for key in METRIC_KEYS)
    assert bdoc["coverage"]["checkpointsInvalid"] == 1
    assert bdoc["coverage"]["memoriesInvalid"] == 1
    assert {"checkpoint-invalid", "memory-invalid"} <= set(bdoc["warnings"])


def test_compare_outputs_delta_and_sum_from_two_snapshots(tmp_path: Path):
    a_path = tmp_path / "a.json"
    b_path = tmp_path / "b.json"
    a = snapshot("control", {
        "sessionsTracked": 2, "sessionsActive24h": 1, "hookCalls": 10, "hookInjects": 2,
        "autoLookupDelivered": 1, "autoLookupSent": 2, "agentSearched": 1, "failures": 3,
        "aEntries": 5, "aInjected": 2, "aAdopted": 1, "aHits": 4, "aNoiseCandidates": 1,
    })
    b = snapshot("experiment", {
        "sessionsTracked": 4, "sessionsActive24h": 3, "hookCalls": 25, "hookInjects": 7,
        "autoLookupDelivered": 2, "autoLookupSent": 5, "agentSearched": 3, "failures": 1,
        "aEntries": 8, "aInjected": 5, "aAdopted": 2, "aHits": 9, "aNoiseCandidates": 3,
    })
    a_path.write_text(json.dumps(a), encoding="utf-8")
    b_path.write_text(json.dumps(b), encoding="utf-8")
    result = run("--compare", str(a_path), str(b_path), "--json")
    assert result.returncode == 0, result.stderr
    doc = json.loads(result.stdout)
    assert doc["schema"] == "misakanet-cindy-efficiency-compare"
    assert doc["schemaVersion"] == 1
    assert doc["labels"] == {"a": "control", "b": "experiment"}
    assert doc["a"]["metrics"]["hookCalls"] == 10
    assert doc["b"]["metrics"]["hookCalls"] == 25
    assert doc["delta"]["hookCalls"] == 15
    assert doc["delta"]["failures"] == -2
    assert doc["delta"]["aAdopted"] == 1
    assert doc["sum"]["hookCalls"] == 35
    assert doc["sum"]["aEntries"] == 13
    assert set(doc["delta"]) == set(METRIC_KEYS)
    assert set(doc["sum"]) == set(METRIC_KEYS)
    assert doc["preflightSearch"]["available"] is False
    assert doc["preflightSearch"]["a"] is None
    assert doc["preflightSearch"]["b"] is None

    human = run("--compare", str(a_path), str(b_path))
    assert human.returncode == 0, human.stderr
    assert "control (A) vs experiment (B)" in human.stdout
    assert "delta(B-A)" in human.stdout
    assert "hookCalls" in human.stdout


def test_compare_refuses_missing_or_incomplete_snapshots_without_filling_zeros(tmp_path: Path):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(snapshot("a", {})), encoding="utf-8")
    missing = run("--compare", str(tmp_path / "missing.json"), str(good), "--json")
    assert missing.returncode == 2
    assert "ERROR(2)" in missing.stderr
    assert missing.stdout == ""

    incomplete = snapshot("b", {})
    del incomplete["metrics"]["aAdopted"]
    bad_path = tmp_path / "incomplete.json"
    bad_path.write_text(json.dumps(incomplete), encoding="utf-8")
    bad = run("--compare", str(good), str(bad_path), "--json")
    assert bad.returncode == 3
    assert "aAdopted" in bad.stderr
    assert bad.stdout == "", "must not output fabricated deltas for a missing metric"

    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"schema": "other", "schemaVersion": 1, "metrics": {}}), encoding="utf-8")
    invalid = run("--compare", str(good), str(wrong), "--json")
    assert invalid.returncode == 3
    assert "ERROR(3)" in invalid.stderr


def test_missing_owner_path_is_exit_2(tmp_path: Path):
    result = run("--owner", str(tmp_path / "nope"), "--json")
    assert result.returncode == 2
    assert "ERROR(2)" in result.stderr


def test_noise_candidate_counts_match_the_filtered_legacy_entry_semantics(tmp_path: Path):
    profile, owner = make_profile(tmp_path)
    memory = owner / "libraries" / SOCIAL / "memory" / "local.json"
    entries = [
        {"id": "noise-empty", "error_sig": "", "anti_pattern": "", "working_approach": "x",
         "verify_cmd": "pytest", "updatedAt": 1001},
        {"id": "noise-edit", "error_sig": "edit | failed | <PATH>", "anti_pattern": "C:/proj/app.py",
         "working_approach": "x", "verify_cmd": "pytest", "updatedAt": 1002},
        {"id": "noise-tool", "error_sig": 'mcp:cindy_helper:call_tool | failed | {"name":"archive_sessions"}',
         "anti_pattern": '{"name":"archive_sessions"}', "working_approach": "x",
         "verify_cmd": "pytest", "updatedAt": 1003},
        {"id": "noise-generic", "error_sig": 'bash | failed | cd "<PATH>" && grep -n x README.md',
         "anti_pattern": 'cd "C:/proj" && grep -n x README.md', "working_approach": "x",
         "verify_cmd": "pytest", "updatedAt": 1004},
        {"id": "real-test", "error_sig": 'bash | exit code # | cd "<PATH>" && pytest -q tests/test_x.py',
         "anti_pattern": 'cd "C:/proj" && pytest -q tests/test_x.py', "working_approach": "x",
         "verify_cmd": "pytest", "updatedAt": 1005, "hits": 1, "injected": 2, "adopted": 1},
        {"id": "real-missing", "error_sig": "ModuleNotFoundError: No module named 'secretpkg'",
         "anti_pattern": "python -m pytest", "working_approach": "install", "verify_cmd": "pytest",
         "updatedAt": 1006, "hits": 0, "injected": 1, "adopted": 0},
    ]
    memory.write_text(json.dumps({
        "version": 1, "updatedAt": 2000, "clearedAt": 0, "dropped": 0,
        "scopes": {"s1": {"dir": "C:/proj", "updatedAt": 2000, "entries": entries}},
    }), encoding="utf-8")
    result = run("--profile-dir", str(profile), "--json")
    assert result.returncode == 0, result.stderr
    doc = json.loads(result.stdout)
    assert doc["metrics"]["aEntries"] == 6
    assert doc["metrics"]["aNoiseCandidates"] == 4
    assert doc["metrics"]["aHits"] == 1
    assert doc["metrics"]["aInjected"] == 3
    assert doc["metrics"]["aAdopted"] == 1
    assert doc["aNoiseReasons"] == {
        "empty_signature": 1,
        "tool_shape": 1,
        "path_only": 1,
        "argument_validation": 0,
        "generic_failure": 1,
        "low_information": 0,
    }
