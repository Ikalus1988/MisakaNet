#!/usr/bin/env python3
"""`@misaka-net/pi-misakanet` must have a release/publish path, or the extension stays a local install.

Pins the same facts as test_fatal_guard_release_automation.py:
* release-please owns packages/pi-misakanet and the manifest matches package.json;
* its tag is `pi-misakanet-v<version>` and cannot collide with the PyPI `v*` line;
* pi-misakanet-publish.yml triggers on that tag, uses npm trusted publishing (OIDC, no token),
  and runs under the unattended `npm-release` environment;
* the package stays a `pi-package` with its extension entry declared.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CONFIG = REPO / "release-please-config.json"
MANIFEST = REPO / ".release-please-manifest.json"
PACKAGE_DIR = REPO / "packages" / "pi-misakanet"
PACKAGE = PACKAGE_DIR / "package.json"
WORKFLOW = REPO / ".github" / "workflows" / "pi-misakanet-publish.yml"
PACKAGE_PATH = "packages/pi-misakanet"


def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def package() -> dict:
    return json.loads(PACKAGE.read_text(encoding="utf-8"))


def test_release_please_owns_the_pi_package():
    block = config()["packages"].get(PACKAGE_PATH)
    assert block, "release-please does not declare packages/pi-misakanet"
    assert block["release-type"] == "node"
    assert block["package-name"] == "@misaka-net/pi-misakanet"
    assert block["component"] == "pi-misakanet"
    assert block.get("include-component-in-tag") is True
    assert block.get("tag-separator", "-") == "-"


def test_the_manifest_tracks_the_pi_package_version():
    assert manifest()[PACKAGE_PATH] == package()["version"]


def test_the_pi_tag_cannot_collide_with_the_pypi_line():
    block = config()["packages"][PACKAGE_PATH]
    tag = f"{block['component']}{block.get('tag-separator', '-')}v{package()['version']}"
    assert tag == "pi-misakanet-v" + package()["version"]
    assert not tag.startswith("v")


def test_the_publish_workflow_listens_for_the_pi_tag_and_uses_oidc():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert re.search(r"tags:\s*\n\s*-\s*\"pi-misakanet-v\*\"", text), (
        "the publish workflow must trigger on the tag release-please creates")
    assert re.search(r"^\s*id-token:\s*write\b", text, re.M)
    assert re.search(r"^\s*environment:\s*npm-release\s*$", text, re.M), (
        "unattended publish needs the reviewer-free npm-release environment")
    assert "npm publish --access public" in text
    assert "NODE_AUTH_TOKEN" in text and "NPM_TOKEN" in text, "must refuse token shadowing of OIDC"
    assert not re.search(r"^\s*env:\s*\n\s*NPM_TOKEN:", text, re.M)


def test_package_is_discoverable_as_a_pi_package():
    pkg = package()
    assert "pi-package" in pkg["keywords"]
    assert pkg["pi"]["extensions"] == ["./index.js"]
    assert (PACKAGE_DIR / "index.js").exists()
    assert pkg.get("dependencies", {}) == {}
