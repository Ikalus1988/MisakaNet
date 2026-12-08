"""The scrub matrix must stay green, and it must be the one the package ships.

`scripts/cindy_plugin_scrub_selftest.mjs` lifts the real rule tables and the real `scrubExit()` out of
`.cindy-plugin/main.js` and runs three credential shapes and three ordinary texts through the five
exits the plugin guards (search query, preflight field, intake field, model-bound memory, checkpoint
text). This wrapper is only here so a Python test run notices when that harness breaks or is deleted —
the assertions live in the harness, next to the source it reads.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HARNESS = REPO / "scripts" / "cindy_plugin_scrub_selftest.mjs"


def test_the_matrix_harness_exists():
    """Guards the guard: a deleted harness would make the run below vacuous."""
    assert HARNESS.exists(), f"{HARNESS.name} is gone — the scrub matrix stopped being measured"


def test_the_scrub_matrix_passes():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH here; CI runs this")
    result = subprocess.run(
        [node, str(HARNESS)], cwd=REPO, capture_output=True, text=True, encoding="utf-8", check=False,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "all pass" in result.stdout, result.stdout
