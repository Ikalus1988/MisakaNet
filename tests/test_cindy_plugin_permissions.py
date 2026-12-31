#!/usr/bin/env python3
"""The permission count is derived, not hand-counted.

Market review notes drifted between 16 / 18 / 19 / 21 rows for the same plugin code: empty objects
(`card: {}`, `agent: {}`) are truthy in the host's JavaScript projection but falsy if naively
checked in Python, and two low-value tools were removed in 1.9.3. `scripts/cindy_plugin_permissions.py`
mirrors the host's `ghostPermissionItems()` rules, and these tests pin the derivation, the empty
object regression, and the docs/count gate.

After the P1-3 decision, `library: true` adds one row: 19 → 20.
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "cindy_plugin_permissions.py"
OFFICIAL = REPO / ".cindy-plugin" / "ghost.json"
COMMUNITY = REPO / ".cindy-plugin-community" / "ghost.json"

sys.path.insert(0, str(REPO / "scripts"))
import cindy_plugin_permissions as perms  # noqa: E402


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def current_manifest() -> dict:
    return json.loads(OFFICIAL.read_text(encoding="utf-8"))


def historical_192_fixture() -> dict:
    """1.9.2: the current manifest plus the two tools 1.9.3 removed (and without `library`)."""
    manifest = copy.deepcopy(current_manifest())
    manifest.pop("library", None)
    base = copy.deepcopy(manifest["tools"][0])
    for name in ("misakanet_me_events", "misakanet_drafts"):
        tool = copy.deepcopy(base)
        tool["name"] = name
        manifest["tools"].append(tool)
    return manifest


def test_official_and_community_derive_20_and_match():
    official = json.loads(OFFICIAL.read_text(encoding="utf-8"))
    community = json.loads(COMMUNITY.read_text(encoding="utf-8"))
    assert official.get("library") is True
    assert community.get("library") is True
    keys_official = perms.permission_keys(official)
    keys_community = perms.permission_keys(community)
    assert len(keys_official) == 20
    assert set(keys_official) == perms.EXPECTED_KEYS
    assert set(keys_community) == set(keys_official)


def test_historical_192_derives_21_with_the_two_removed_tools():
    fixture = historical_192_fixture()
    keys = perms.permission_keys(fixture)
    assert len(keys) == 21, keys
    assert "tool:misakanet_me_events" in keys
    assert "tool:misakanet_drafts" in keys
    # 1.9.2 had no library row yet.
    assert "library" not in keys


def test_empty_objects_still_count_as_permissions():
    manifest = current_manifest()
    manifest["card"] = {}
    manifest["agent"] = {}
    keys = perms.permission_keys(manifest)
    assert "card" in keys
    assert "agent:user-action" in keys
    # Removing the keys entirely removes the rows — presence matters.
    manifest.pop("card")
    manifest.pop("agent")
    without = perms.permission_keys(manifest)
    assert "card" not in without
    assert "agent:user-action" not in without


def test_topics_and_hooks_map_to_host_keys():
    manifest = {
        "subscribe": {
            "topics": ["turn", "tool-execution", "activity"],
            "hooks": ["will-model-request", "will-compose-context", "will-user-message",
                      "will-assistant-message"],
        }
    }
    keys = perms.permission_keys(manifest)
    assert "subscribe:topics:turn" in keys
    assert "subscribe:topics:tool-execution" in keys
    assert "subscribe:topics:activity" in keys
    assert "subscribe:topics" in keys
    assert "subscribe:hooks:model-request" in keys
    assert "subscribe:hooks:compose-context" in keys
    assert "subscribe:hooks" in keys
    assert "subscribe:hooks:assistant" in keys


def test_auto_approval_adds_a_separate_tool_auto_row():
    manifest = {
        "tools": [
            {"name": "read_only", "description": "ok"},
            {"name": "trusted", "description": "ok", "approval": "auto"},
        ]
    }
    keys = perms.permission_keys(manifest)
    assert "tool:read_only" in keys
    assert "tool:trusted" in keys
    assert "tool-auto:trusted" in keys
    assert "tool-auto:read_only" not in keys


def test_check_gate_fails_when_the_manifest_changes(tmp_path: Path):
    base = current_manifest()
    assert run("--check").returncode == 0

    added_tool = copy.deepcopy(base)
    added_tool["tools"].append({
        "name": "misakanet_new_tool",
        "description": "x",
        "parameters": {"type": "object", "properties": {}},
    })
    added_path = tmp_path / "added.json"
    added_path.write_text(json.dumps(added_tool, ensure_ascii=False), encoding="utf-8")
    result = run("--manifest", str(added_path), "--check")
    assert result.returncode != 0
    assert "tool:misakanet_new_tool" in result.stdout

    no_library = copy.deepcopy(base)
    no_library.pop("library")
    no_library_path = tmp_path / "no-library.json"
    no_library_path.write_text(json.dumps(no_library, ensure_ascii=False), encoding="utf-8")
    assert run("--manifest", str(no_library_path), "--check").returncode != 0

    no_skill = copy.deepcopy(base)
    no_skill["skill"]["items"] = []
    no_skill_path = tmp_path / "no-skill.json"
    no_skill_path.write_text(json.dumps(no_skill, ensure_ascii=False), encoding="utf-8")
    result = run("--manifest", str(no_skill_path), "--check")
    assert result.returncode != 0
    assert "missing expected permissions" in result.stdout


def test_cli_modes_are_machine_readable():
    count = run("--manifest", str(OFFICIAL), "--count")
    assert count.returncode == 0
    assert count.stdout.strip() == "20"

    keys = run("--manifest", str(OFFICIAL), "--keys")
    assert keys.returncode == 0
    assert set(keys.stdout.splitlines()) == perms.EXPECTED_KEYS

    payload = run("--manifest", str(OFFICIAL), "--json")
    assert payload.returncode == 0
    rows = json.loads(payload.stdout)
    assert len(rows) == 20
    assert {row["key"] for row in rows} == perms.EXPECTED_KEYS
    assert all(set(row) == {"key", "kind"} for row in rows)

    both = json.loads(run("--json").stdout)
    assert set(both) == {"official", "community"}
    assert all(len(rows) == 20 for rows in both.values())


def test_docs_count_gate_catches_wrong_tool_and_permission_numbers():
    problems = perms.doc_count_problems(
        "插件提供 6 个工具，需要 19 项权限。", name="doc.md", tool_count=5, permission_count=20
    )
    assert len(problems) == 2
    assert "6 个工具" in problems[0]
    assert "19 项权限" in problems[1]
    assert perms.doc_count_problems(
        "插件提供 5 个工具，需要 20 项权限。", name="doc.md", tool_count=5, permission_count=20
    ) == []
    assert perms.doc_count_problems("没有数字不报错", name="doc.md", tool_count=5, permission_count=20) == []


def test_actual_docs_pass_the_count_gate():
    result = run("--check-docs")
    assert result.returncode == 0, result.stdout + result.stderr
    cindy_doc = (REPO / "docs" / "integrations" / "cindy.md").read_text(encoding="utf-8")
    assert "6 个工具" not in cindy_doc, "the integration page still says 6 tools"
    assert "插件提供 5 个工具" in cindy_doc
    assert "20 项权限" in cindy_doc
