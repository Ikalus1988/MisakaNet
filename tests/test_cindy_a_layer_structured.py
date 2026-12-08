"""The A layer must store structured fields only, and that claim is about a pipeline.

`scripts/cindy_a_layer_selftest.mjs` drives the plugin's **real event handlers** with a stubbed host
(fail → edit → verify), then reads what was actually written: `memory/local.json`,
`checkpoint.json`, and the block handed to the model. 2026-12-08, the market's seventh review of
this plugin asked for
「自动采集只保留必要的结构化字段」 — a claim about a pipeline cannot be checked by testing its
functions one at a time, so the harness checks the pipeline.

The assertions live in the harness, next to the source it reads. This wrapper exists so a Python
test run notices when the harness breaks, exits non-zero, or is deleted — the shape
`tests/test_cindy_plugin_scrub_matrix.py` already uses for the scrub rules.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HARNESS = REPO / "scripts" / "cindy_a_layer_selftest.mjs"
SENTENCE = "no collected text"


def test_the_harness_exists():
    """Guards the guard: a deleted harness would make the run below vacuous."""
    assert HARNESS.exists(), f"{HARNESS.name} is gone — the A layer's shape stopped being measured"


@pytest.mark.parametrize(
    ("destination", "expected"),
    [
        # 默认：写本机一份结构化条目，什么都不上传。
        ("local", "wrote one structured entry"),
        # 用户选了「整理后上传公开仓库」：本机**不留**，改由 agent 走确认卡。
        ("repo", "left nothing on this machine"),
    ],
)
def test_the_a_layer_keeps_no_collected_text(destination: str, expected: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH here; CI runs this")
    env = dict(os.environ, MN_KV=f'{{"experienceDestination": "{destination}"}}')
    result = subprocess.run(
        [node, str(HARNESS)],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=180,
        env=env,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert SENTENCE in result.stdout, result.stdout
    assert expected in result.stdout, result.stdout
