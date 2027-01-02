#!/usr/bin/env python3
"""The security policy's "Supported Versions" table must track the real major version.

Found in the wild (2026-12-25, MIS-DOC-1)
-----------------------------------------
`SECURITY.md` still listed the supported line as:

    | v2.x    | ✅ Active development |
    | < 2.0   | ❌ Pre-release         |

while `pyproject.toml` was already at `3.38.0`. A reader of the security policy was
being told the project actively maintained a major line it had left two majors behind,
and told that every version below that stale line was merely "pre-release" rather than
out of support. The policy also offered no pointer to the place where advisories live,
so "what has actually been disclosed?" had no answer on the page.

The rule this file pins down
----------------------------
The single source of truth for the version is `pyproject.toml` (the PyPI package line —
see `tests/test_version_consistency.py`). From it we derive the current major. Then:

1. The supported ("active") row must name the current major (``v4.x``) — the table may
   not lag behind the released version.
2. No lower major line may be marked active. ``v2.x`` in particular must never reappear
   as an active development row; that is the exact stale text this change removed.
3. The document must point at the GitHub Security Advisories index so the published
   advisories are discoverable from the policy.

`test_the_gate_fails_when_v2x_creeps_back` re-runs the whole check against a mutated
copy of the document with the old ``v2.x`` row restored, and asserts it turns red — so
the gate is proven to catch the regression, not merely asserted to.

This is deliberately a wording gate, not a claim about disclosure. It does not, and must
not, assert that any advisory is closed or has a CVE assigned; those are owner/status
decisions outside this file. See the note at the bottom of `SECURITY.md`.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

SECURITY_MD = REPO / "SECURITY.md"
PYPROJECT = REPO / "pyproject.toml"

ADVISORIES_URL = "https://github.com/Ikalus1988/MisakaNet/security/advisories"

# A row like ``| v4.x | ✅ Active development |``. Captures the version token and the
# supported cell so we can classify without assuming exact emoji/wording.
_TABLE_ROW = re.compile(r"^\|\s*(?P<version>[^|]+?)\s*\|\s*(?P<supported>[^|]*?)\s*\|\s*$")
_VERSION_LINE = re.compile(r"^v(?P<major>\d+)\.x$", re.I)


def _current_major() -> int:
    """Read the major from pyproject.toml — the version single source for the package."""
    text = PYPROJECT.read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"(\d+)\.(\d+)\.(\d+)"', text, re.MULTILINE)
    assert match, "could not find `version = \"x.y.z\"` in pyproject.toml"
    return int(match.group(1))


def _supported_rows(text: str) -> list[tuple[str, str]]:
    """Return (version_cell, supported_cell) for every data row of the Supported Versions table."""
    rows: list[tuple[str, str]] = []
    in_table = False
    for line in text.splitlines():
        if line.strip().lower().startswith("## supported versions"):
            in_table = True
            continue
        if in_table and line.strip().startswith("#"):
            break  # next section
        if not in_table:
            continue
        match = _TABLE_ROW.match(line)
        if not match:
            continue
        version = match.group("version").strip()
        if version.lower() == "version" or set(version) <= {"-", ":| "}:
            continue  # header / separator row
        rows.append((version, match.group("supported").strip()))
    return rows


def _is_active(supported_cell: str) -> bool:
    lowered = supported_cell.lower()
    if "❌" in supported_cell or "unsupported" in lowered or "not supported" in lowered:
        return False
    return "✅" in supported_cell or "active" in lowered


def _policy_errors(text: str, current_major: int) -> list[str]:
    """Pure check against a given document body. Returns human-readable violations."""
    errors: list[str] = []
    rows = _supported_rows(text)
    if not rows:
        return ["SECURITY.md has no Supported Versions table rows"]

    active_majors: list[int] = []
    for version, supported in rows:
        m = _VERSION_LINE.match(version)
        if not m or not _is_active(supported):
            continue
        major = int(m.group("major"))
        active_majors.append(major)
        if major == 2:
            errors.append(
                f"`{version}` is still listed as active — the v2.x line was the stale text "
                "this policy must not regress to"
            )

    if current_major not in active_majors:
        errors.append(
            f"the current major v{current_major}.x is not listed as an active/supported line "
            f"(active majors: {sorted(active_majors) or 'none'})"
        )

    behind = [m for m in active_majors if m < current_major]
    if behind:
        errors.append(
            f"Supported Versions lags the release: active line(s) {sorted({'v%d.x' % m for m in behind})} "
            f"are below the current major v{current_major}.x"
        )

    if ADVISORIES_URL not in text:
        errors.append(f"the GitHub Security Advisories index is not linked ({ADVISORIES_URL})")

    return errors


def test_supported_versions_track_current_major():
    current_major = _current_major()
    text = SECURITY_MD.read_text(encoding="utf-8")
    errors = _policy_errors(text, current_major)
    assert not errors, (
        "SECURITY.md's Supported Versions table does not match the released version "
        f"(pyproject.toml major = {current_major}):\n  " + "\n  ".join(errors)
    )


def test_v2x_is_not_an_active_row():
    """The specific regression: v2.x must never again be advertised as active development."""
    text = SECURITY_MD.read_text(encoding="utf-8")
    active_v2 = [
        version
        for version, supported in _supported_rows(text)
        if _is_active(supported) and _VERSION_LINE.match(version)
        and int(_VERSION_LINE.match(version).group("major")) == 2
    ]
    current_major = _current_major()
    assert not active_v2, (
        f"SECURITY.md still marks {active_v2} as active; the current major is "
        f"v{current_major}.x and releases before {current_major}.0 are unsupported"
    )


def test_advisories_link_is_present():
    text = SECURITY_MD.read_text(encoding="utf-8")
    assert ADVISORIES_URL in text, (
        "SECURITY.md does not link the GitHub Security Advisories index "
        f"({ADVISORIES_URL}); readers have no entry point to published advisories"
    )


def test_the_gate_fails_when_v2x_creeps_back():
    """Mutation proof: restoring the old table must make the check fail.

    Without this, the assertions above could pass while silently no longer covering the
    stale-version case. Reverting SECURITY.md to its pre-fix table is the exact scenario,
    so we replay it here against an in-memory copy.
    """
    current_major = _current_major()
    fixed = SECURITY_MD.read_text(encoding="utf-8")

    regressed = re.sub(
        rf"^\|\s*v{current_major}\.x\s*\|\s*[^|]*\|\s*$",
        "| v2.x    | ✅ Active development |",
        fixed,
        count=1,
        flags=re.MULTILINE,
    )
    regressed = re.sub(
        rf"^\|\s*<\s*{current_major}\.0\s*\|\s*[^|]*\|\s*$",
        "| < 2.0   | ❌ Pre-release |",
        regressed,
        count=1,
        flags=re.MULTILINE,
    )
    assert regressed != fixed, (
        "could not construct the regressed document — the Supported Versions rows changed "
        "shape; update this mutation to match the current table"
    )

    errors = _policy_errors(regressed, current_major)
    assert errors, (
        "the version gate did NOT catch a reverted v2.x table — the check is no longer "
        "protecting against the stale-version regression"
    )
