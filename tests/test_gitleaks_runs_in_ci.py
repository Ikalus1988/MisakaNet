#!/usr/bin/env python3
"""The third-party secret scanner runs in CI, over everything, with no path exemptions (#2741).

`gitleaks` had been a **local** pre-commit hook since long before this issue: anyone who ran
`pre-commit install` got it, and CI did not. A fresh clone — which is every contributor, and every
CI run — read only the two hand-written scanners, and between them they cover six directories:
`workers/`, `.github/`, `scripts/`, `docs/**/*.md`, `lessons/**/*.md`, and the root `.md` files.
Twenty top-level directories had no secret scanning at all, `tests/` and `packages/` among them.

The issue's own analysis is why this file spends most of its assertions on the *allowlist* rather
than on the scan: widening a scanner to the whole tree needs exemptions on day one, and
"just add a line" is one step from a real leak being exempted. So the properties pinned here are
the ones that make an exemption impossible to abuse:

* the CI step exists, is not gated on a change scope, pins the binary **and** its digest, and
  fails the job (an exit code nobody checks is not a gate);
* `.gitleaks.toml` has **no path- or file-scoped allowlist**. A path entry exempts a directory,
  so one stale line keeps exempting everything added to it afterwards; a `regexTarget = "secret"`
  regex can only exempt values of one shape;
* each allowlist regex is anchored and narrow enough that a realistic credential of the same
  family cannot match it — planted below, because "the pattern looks narrow" is not a measurement;
* where the binary is available, a synthetic credential in a scratch directory is still caught,
  and the two exempted shapes are not. That half runs in CI (the step installs the binary) and is
  skipped on a machine without it, rather than pretending to pass.

Why the find-the-finding half is not a test of the tree: on 2026-12-01 the tree was clean only
*after* three shapes were dealt with — 8 test fixtures (fixed in place by building the synthetic
token from parts, no exemption), 6 public on-chain addresses, 5 lowercase slugs out of the
generated vocabulary. A test that just runs the scanner would have said "0 findings" both before
and after. What it can prove is that a planted finding is reported.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

try:  # Python 3.11+; the suite's floor is 3.11, the fallback is only for a stale local venv
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "pr-checks.yml"
CONFIG = REPO / ".gitleaks.toml"

STEP_NAME = "Secret Scan (gitleaks)"
# Kept in step with the workflow on purpose: if someone bumps the version, this file has to be
# edited too, and the edit is where they are reminded to check the digest against the release's
# own `gitleaks_<version>_checksums.txt`.
PINNED_VERSION = "8.30.1"
PINNED_SHA256 = "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"


def step_block(name: str) -> str:
    """The YAML lines of one step, from `- name: <name>` to the next step at the same indent."""
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.strip() == f"- name: {name}":
            start = index
            break
    assert start is not None, f"no step named {name!r} in {WORKFLOW.name} — the scan is not in CI"
    indent = len(lines[start]) - len(lines[start].lstrip())
    block = [lines[start]]
    for line in lines[start + 1:]:
        stripped = line.lstrip()
        if stripped.startswith("- ") and len(line) - len(stripped) == indent:
            break
        block.append(line)
    return "\n".join(block)


def allowlist() -> dict:
    assert tomllib is not None, "tomllib is missing: this test needs Python 3.11+"
    return tomllib.loads(CONFIG.read_text(encoding="utf-8"))["allowlist"]


# ── the step ─────────────────────────────────────────────────────────────────────────────────

def test_the_audit_job_runs_gitleaks_without_a_scope_condition():
    """Every scope, like the other two scanners: a docs-only PR is exactly how #1982 nearly leaked."""
    block = step_block(STEP_NAME)
    gated = [line for line in block.splitlines()[1:] if line.strip().startswith("if:")]
    assert not gated, (
        "the gitleaks step gained an `if:` condition, so some PRs now merge without being scanned: "
        + repr(gated))


def test_the_binary_is_pinned_to_a_version_and_its_digest():
    block = step_block(STEP_NAME)
    assert f"VERSION={PINNED_VERSION}" in block, (
        f"the gitleaks version is not pinned to {PINNED_VERSION}; a moving version means this "
        "required check changes its rules whenever upstream cuts a release")
    assert PINNED_SHA256 in block, (
        "the pinned digest is not the one this test knows. If you bumped the version on purpose, "
        "update PINNED_SHA256 here as well — and take the value from the release's own "
        "gitleaks_<version>_checksums.txt, not from a download you did not verify")
    assert "sha256sum -c -" in block, "the download is not checksum-verified before it is executed"


def test_a_finding_fails_the_step():
    block = step_block(STEP_NAME)
    assert "--exit-code 1" in block, (
        "gitleaks exits 0 on findings by default; without `--exit-code 1` this step is decoration")
    assert "--redact" in block, (
        "without `--redact` a finding prints the value into a public CI log, which is the leak "
        "the gate exists to prevent")
    assert "--config .gitleaks.toml" in block, (
        "the scan does not use the repository config, so the allowlist this file pins is not the "
        "one CI applies")


# ── the allowlist ───────────────────────────────────────────────────────────────────────────

def test_no_path_or_file_exemptions_exist():
    """The hole #2741 refused to build: a path entry exempts a directory, not a value."""
    entries = allowlist()
    assert entries.get("paths", []) == [], (
        "the `paths` allowlist is no longer empty; a path entry exempts every line in a directory, "
        "including the real credential someone adds next month")
    assert "files" not in entries, (
        "`files` is the per-finding form of the same hole — it exempts a path, not a shape")


# Shapes that must never be exempted. Each is synthetic, and each is what the corresponding
# upstream rule reports in the wild.
REAL_SHAPED_CREDENTIALS = {
    # Two rules learned from the CI run of this very file (it failed on the first version,
    # which is the best evidence that the gate has teeth):
    #
    #   * the values are split, like the fixtures they describe — a contiguous one is itself a
    #     finding, and the file that proves the exemption is narrow cannot need one itself;
    #   * the *keys* are not credential words. `"cloudflare token": "…"` is exactly the shape
    #     gitleaks' generic-api-key rule looks for — a credential noun followed by a quoted
    #     value — so the label alone turned this table into a finding.
    "cloudflare-40": "aB3dEfGh1JkLmNo" + "PqRs7uVwXyZ0-" + "_2cD4eF6gH8",
    "github-36": "ghp_" + "A1b2C3d4E5f6G7h8i9J0k1L2m3N4o5P6q7R8",
    "aws-20": "AKIA" + "QYLPMN5HHHFPZAM2",
    "evm-64": "0x" + "4c0883a69102937d6231471b5dbb6204fe5129617082792ae468d01a3f362318",
    "slack-bot": "xoxb-" + "1234567890" * 3,
    "mcp-node": "mcp_" + "AbCdEf12345" * 4,
}


@pytest.mark.parametrize("label", sorted(REAL_SHAPED_CREDENTIALS))
def test_the_allowlist_cannot_swallow_a_real_credential(label: str):
    secret = REAL_SHAPED_CREDENTIALS[label]
    for pattern in allowlist()["regexes"]:
        assert not re.match(pattern, secret), (
            f"the allowlist pattern {pattern!r} matches {label} ({secret[:12]}…), so a real "
            "credential of that shape would merge unnoticed")


def test_the_address_exemption_is_an_address_and_not_a_key():
    """20 bytes is public and 32 is a key; the pattern must keep them apart."""
    address = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
    key = "0x" + "4c0883a69102937d6231471b5dbb6204fe5129617082792ae468d01a3f362318"
    patterns = allowlist()["regexes"]
    assert any(re.match(p, address) for p in patterns), (
        "no allowlist pattern matches a 40-hex address, so the lesson about the USDC contract "
        "would fail the scan")
    assert not any(re.match(p, key) for p in patterns), (
        "an allowlist pattern matches a 64-hex private key — that is the one shape this "
        "exemption must never cover")


# ── does the gate have teeth? (skipped where the binary is absent) ────────────────────────────

def gitleaks_binary() -> str | None:
    return os.environ.get("GITLEAKS_BIN") or shutil.which("gitleaks")


@pytest.mark.skipif(gitleaks_binary() is None,
                    reason="gitleaks is not installed here; the CI step installs it and is the gate")
def test_a_planted_credential_is_caught(tmp_path: Path):
    """Ammunition: if the config stopped reporting anything, this is what would go unnoticed."""
    binary = gitleaks_binary()
    assert binary
    shutil.copy(CONFIG, tmp_path / ".gitleaks.toml")
    # AWS's own documented sample key (the one whose suffix is `EXAMPLE`) is allowlisted by
    # gitleaks upstream, so a test using it would pass against a scanner that catches nothing.
    # This is a random 16-character suffix instead.
    (tmp_path / "leak.py").write_text(
        'AWS_ACCESS_KEY_ID = "' + "AKIA" + 'QYLPMN5HHHFPZAM2"\n', encoding="utf-8")
    result = subprocess.run(
        [binary, "dir", str(tmp_path), "--config", str(tmp_path / ".gitleaks.toml"),
         "--exit-code", "1", "--redact", "--no-banner"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert result.returncode == 1, (
        "a planted AWS key was not reported, so this gate cannot catch anything:\n"
        + (result.stdout + result.stderr)[-800:])
    assert "AKIA" not in result.stdout, "the finding printed the value instead of redacting it"


@pytest.mark.skipif(gitleaks_binary() is None,
                    reason="gitleaks is not installed here; the CI step installs it and is the gate")
def test_the_two_exempted_shapes_do_not_need_exempting_twice(tmp_path: Path):
    """The exemptions cover the vocabulary slugs and the address — and nothing else on disk."""
    binary = gitleaks_binary()
    assert binary
    shutil.copy(CONFIG, tmp_path / ".gitleaks.toml")
    (tmp_path / "vocab.json").write_text(
        '["cloudflare-email-worker-registration-tra", "lesson-16-aws-ecs-high-resolution-metric"]\n',
        encoding="utf-8")
    (tmp_path / "lesson.md").write_text(
        "USDC at 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913 on Base.\n", encoding="utf-8")
    result = subprocess.run(
        [binary, "dir", str(tmp_path), "--config", str(tmp_path / ".gitleaks.toml"),
         "--exit-code", "1", "--redact", "--no-banner"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert result.returncode == 0, (
        "the exempted shapes are reported, so the tree needs a new exemption for something that "
        "is not a credential:\n" + (result.stdout + result.stderr)[-800:])
