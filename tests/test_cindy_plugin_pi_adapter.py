#!/usr/bin/env python3
"""The Pi extension bundled inside the Cindy plugin is a generated adapter with drift guards.

The source of truth is `packages/pi-misakanet/`; `.cindy-plugin/adapters/pi/` and the community
copy must equal its npm-packed file set byte-for-byte. The manifests declare `bundledPiPackages`,
and older Cindy hosts get an honest manual-install fallback in the docs and shipped manual.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SOURCE = REPO / "packages" / "pi-misakanet"
OFFICIAL = REPO / ".cindy-plugin"
COMMUNITY = REPO / ".cindy-plugin-community"
ADAPTER = Path("adapters") / "pi"


def _excluded(relative: str) -> bool:
    return "tests" in relative.split("/") or relative.startswith("tests/")


def npm_packed_tree(source: Path) -> dict[str, bytes]:
    """Independent reference implementation of the npm-packed tree (minus tests/)."""
    package = json.loads((source / "package.json").read_text(encoding="utf-8"))
    selected = {"package.json"}
    for raw in package.get("files", []):
        pattern = raw.replace("\\", "/")
        if pattern.startswith("./"):
            pattern = pattern[2:]
        clean = pattern.rstrip("/")
        path = source / clean
        if pattern.endswith("/") or path.is_dir():
            for item in sorted(path.rglob("*")):
                if item.is_file():
                    rel = item.relative_to(source).as_posix()
                    if not _excluded(rel):
                        selected.add(rel)
        elif any(char in clean for char in "*?["):
            for item in sorted(source.glob(clean)):
                if item.is_file():
                    rel = item.relative_to(source).as_posix()
                    if not _excluded(rel):
                        selected.add(rel)
        else:
            assert path.is_file(), f"package.json files entry {raw!r} is missing"
            rel = path.relative_to(source).as_posix()
            if not _excluded(rel):
                selected.add(rel)
    return {rel: (source / rel).read_bytes() for rel in sorted(selected)}


def adapter_tree(base: Path) -> dict[str, bytes]:
    root = base / ADAPTER
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    } if root.exists() else {}


def manifest(base: Path) -> dict:
    return json.loads((base / "ghost.json").read_text(encoding="utf-8"))


def bundled_entries(base: Path) -> list[dict]:
    entries = manifest(base).get("bundledPiPackages")
    assert isinstance(entries, list) and entries, f"{base.name}: bundledPiPackages is missing"
    return entries


def test_adapter_exactly_matches_the_npm_packed_tree_for_both_channels():
    expected = npm_packed_tree(SOURCE)
    assert expected, "the source package has no packed files"
    for base in (OFFICIAL, COMMUNITY):
        assert adapter_tree(base) == expected, (
            f"{base.name}/adapters/pi drifted from packages/pi-misakanet — run "
            "`python scripts/sync_cindy_plugin_pi_adapter.py`"
        )


def test_adapter_contains_no_tests():
    for base in (OFFICIAL, COMMUNITY):
        tree = adapter_tree(base)
        assert tree, f"{base.name}: adapter is empty"
        offenders = [
            rel for rel in tree
            if "tests" in rel.split("/") or rel.endswith(".test.mjs")
        ]
        assert not offenders, f"{base.name}: tests leaked into the adapter: {offenders}"


def test_adapter_package_and_bundled_manifest_agree_with_the_source_package():
    source_package = json.loads((SOURCE / "package.json").read_text(encoding="utf-8"))
    for base in (OFFICIAL, COMMUNITY):
        adapter_package = json.loads(
            (base / ADAPTER / "package.json").read_text(encoding="utf-8")
        )
        assert adapter_package["name"] == source_package["name"]
        assert adapter_package["version"] == source_package["version"]
        for entry in bundled_entries(base):
            assert entry["name"] == source_package["name"]
            assert entry["version"] == source_package["version"]
            assert entry.get("disclosure", "").strip(), f"{base.name}: disclosure is empty"
            assert "dir" in entry and "source" not in entry, (
                f"{base.name}: bundledPiPackages must use dir (the manual[].dir precedent), not source"
            )


def test_bundled_package_dir_is_relative_inside_the_plugin_package():
    for base in (OFFICIAL, COMMUNITY):
        base_resolved = base.resolve()
        for entry in bundled_entries(base):
            directory = entry["dir"]
            assert isinstance(directory, str) and directory
            assert not directory.startswith(("/", "\\", "./"))
            assert "\\" not in directory
            relative = Path(directory)
            assert not relative.is_absolute()
            assert ".." not in relative.parts
            resolved = (base / relative).resolve()
            assert resolved.is_relative_to(base_resolved)
            assert resolved.is_dir(), f"{base.name}: bundled dir {directory} is missing"
            adapter_package = json.loads((resolved / "package.json").read_text(encoding="utf-8"))
            assert adapter_package["name"] == entry["name"]
            assert adapter_package["version"] == entry["version"]
            assert entry.get("disclosure", "").startswith("支持随包 Pi 扩展"), (
                f"{base.name}: ghost disclosure must be conditional on host support"
            )


def test_community_and_official_declare_the_same_bundled_packages():
    assert manifest(COMMUNITY)["bundledPiPackages"] == manifest(OFFICIAL)["bundledPiPackages"]
    assert adapter_tree(COMMUNITY) == adapter_tree(OFFICIAL)


@pytest.mark.skipif(shutil.which("node") is None, reason="node parses and imports the adapter")
def test_adapter_entry_point_parses_and_imports():
    node = shutil.which("node")
    for base in (OFFICIAL, COMMUNITY):
        index = base / ADAPTER / "index.js"
        checked = subprocess.run(
            [node, "--check", str(index)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert checked.returncode == 0, checked.stderr
        smoke = subprocess.run(
            [
                node, "--input-type=module", "-e",
                "const m = await import(process.argv[1]);"
                "if (typeof m.default !== 'function' || typeof m.createRuntime !== 'function') "
                "process.exit(1);",
                index.as_uri(),
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert smoke.returncode == 0, smoke.stderr


def test_docs_and_shipped_manuals_document_the_manual_fallback():
    cindy_doc = (REPO / "docs" / "integrations" / "cindy.md").read_text(encoding="utf-8")
    adapter_version = json.loads(
        (SOURCE / "package.json").read_text(encoding="utf-8")
    )["version"]
    assert "adapters/pi" in cindy_doc
    assert "packages/pi-misakanet" in cindy_doc
    assert adapter_version in cindy_doc
    assert "`dir: \"adapters/pi\"`" in cindy_doc
    assert "scripts/sync_cindy_plugin_pi_adapter.py" in cindy_doc
    assert "--check" in cindy_doc
    assert "设置 → Pi 扩展 → 管理扩展" in cindy_doc
    assert "npm:misakanet" in cindy_doc
    assert "npm:@misaka-net/pi-misakanet" not in cindy_doc
    assert "宿主侧支持" in cindy_doc

    for base in (OFFICIAL, COMMUNITY):
        manual = (base / "manual" / "misakanet" / "MANUAL.md").read_text(encoding="utf-8")
        assert "adapters/pi" in manual
        assert "支持随包 Pi 扩展" in manual
        assert "设置 → Pi 扩展" in manual
        assert "设置 → Pi 扩展 → 管理扩展" in manual
        assert "npm:misakanet" in manual
        assert "npm:@misaka-net/pi-misakanet" not in manual
        assert "普通命令不会产生任何网络请求" in manual


def test_release_script_runs_the_actual_sync_before_the_community_build():
    source = (REPO / "scripts" / "release_cindy_plugin.py").read_text(encoding="utf-8")
    assert "sync_cindy_plugin_pi_adapter.py" in source
    assert "def run_adapter_sync()" in source
    assert "[sys.executable, str(ADAPTER_SYNC)]" in source
    main_source = source[source.index("def main("):]
    assert main_source.index("run_adapter_sync()") < main_source.index("run_builder()")
