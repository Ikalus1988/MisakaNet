#!/usr/bin/env python3
"""The Pi extension ships inside the published root package `misakanet`.

The independent `@misaka-net/pi-misakanet` npm package is retired. `packages/pi-misakanet/`
remains the source/dev package identity (for `pi -e ./packages/pi-misakanet` and the Cindy
adapter sync), while the already-published root package carries the `pi-package` keyword,
an explicit `pi.extensions` manifest path, the nested extension files, and the Pi host as an
optional peer dependency. No separate release-please entry or publish workflow may come back.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROOT_PACKAGE = REPO / "package.json"
CONFIG = REPO / "release-please-config.json"
MANIFEST = REPO / ".release-please-manifest.json"
PACKAGE_DIR = REPO / "packages" / "pi-misakanet"
PACKAGE = PACKAGE_DIR / "package.json"
WORKFLOW = REPO / ".github" / "workflows" / "pi-misakanet-publish.yml"
PACKAGE_PATH = "packages/pi-misakanet"
PI_HOST = "@earendil-works/pi-coding-agent"
EXTENSION_ENTRY = "./packages/pi-misakanet/index.js"


def root_package() -> dict:
    return json.loads(ROOT_PACKAGE.read_text(encoding="utf-8"))


def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def package() -> dict:
    return json.loads(PACKAGE.read_text(encoding="utf-8"))


def test_root_package_is_discoverable_as_a_pi_package():
    pkg = root_package()
    assert pkg["name"] == "misakanet"
    assert "pi-package" in pkg["keywords"]
    assert pkg["pi"]["extensions"] == [EXTENSION_ENTRY]
    assert (PACKAGE_DIR / "index.js").is_file()
    assert "changelog" not in pkg["pi"], (
        "the root Pi manifest must keep the default root CHANGELOG.md, not point at the stale "
        "nested packages/pi-misakanet/CHANGELOG.md"
    )


def test_root_package_ships_the_nested_extension_files():
    files = root_package().get("files", [])
    for required in (
        "packages/pi-misakanet/index.js",
        "packages/pi-misakanet/lib/",
        "packages/pi-misakanet/README.md",
    ):
        assert required in files, f"root npm files whitelist is missing {required!r}"
    assert not any(
        item.startswith("packages/pi-misakanet/tests") for item in files
    ), "the extension tests must not be shipped in the root npm package"
    assert "packages/pi-misakanet/CHANGELOG.md" not in files
    assert "packages/pi-misakanet/package.json" not in files
    assert (PACKAGE_DIR / "lib" / "runtime.js").is_file()


def test_root_package_declares_the_pi_host_as_optional_peer():
    pkg = root_package()
    assert pkg["peerDependencies"][PI_HOST] == "*"
    assert pkg["peerDependenciesMeta"][PI_HOST]["optional"] is True
    assert PI_HOST not in pkg.get("dependencies", {})


def test_source_package_remains_a_dependency_free_dev_package():
    pkg = package()
    assert pkg["name"] == "@misaka-net/pi-misakanet"
    assert "pi-package" in pkg["keywords"]
    assert pkg["pi"]["extensions"] == ["./index.js"]
    assert (PACKAGE_DIR / "index.js").exists()
    assert pkg.get("dependencies", {}) == {}
    assert PI_HOST not in pkg.get("dependencies", {})


def test_release_please_no_longer_owns_a_separate_pi_package():
    packages = config()["packages"]
    assert PACKAGE_PATH not in packages
    assert "." in packages and "packages/misakanet-setup" in packages, (
        "the release-please config still declares the other release lines"
    )
    assert "@misaka-net/pi-misakanet" not in CONFIG.read_text(encoding="utf-8")
    assert PACKAGE_PATH not in manifest()
    assert manifest()["."] == root_package()["version"]


def test_the_independent_publish_workflow_is_gone():
    assert not WORKFLOW.exists(), "pi-misakanet-publish.yml is back; the package is retired"
    for path in sorted((REPO / ".github" / "workflows").glob("*.y*ml")):
        text = path.read_text(encoding="utf-8")
        assert not re.search(
            r"^\s*-\s*[\"']?pi-misakanet-v\*[\"']?\s*$", text, re.M
        ), f"{path.name} still triggers on the retired pi-misakanet-v* tag line"


def test_release_notes_has_no_separate_pi_package():
    sys.path.insert(0, str(REPO / "scripts"))
    import release_notes  # noqa: PLC0415

    assert {"root", "setup", "fatal-guard"} <= set(release_notes.PACKAGES)
    assert "pi-misakanet" not in release_notes.PACKAGES
    assert "pi-misakanet" not in getattr(release_notes, "ALIASES", {})
