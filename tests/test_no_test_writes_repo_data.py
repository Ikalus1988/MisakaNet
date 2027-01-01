#!/usr/bin/env python3
"""The test suite must not write into the checkout's data files."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

QUEUE = REPO / "data" / "contribution_queue.jsonl"
INDEX = REPO / "data" / "lessons.json"
ENV_VARS = ("MISAKANET_CONTRIBUTION_QUEUE", "MISAKANET_LESSONS_INDEX")


def digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def _resolve_in_subprocess(import_stmt: str, env_overrides: dict[str, str]) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ENV_VARS}
    env.update(env_overrides)
    code = "import sys; sys.path.insert(0, %r)\n%s\nprint(path)\n" % (str(REPO), import_stmt)
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO, env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    assert result.returncode == 0, result.stderr[-500:]
    return result.stdout.strip().splitlines()[-1]


def test_the_contribution_queue_honours_its_override(tmp_path):
    target = tmp_path / "queue.jsonl"
    got = _resolve_in_subprocess(
        "from scripts.contribution_queue import QUEUE_FILE as path",
        {"MISAKANET_CONTRIBUTION_QUEUE": str(target)})
    assert got == str(target)


def test_the_index_honours_its_override(tmp_path):
    target = tmp_path / "lessons.json"
    got = _resolve_in_subprocess(
        "from scripts.update_lessons_json import OUTPUT as path",
        {"MISAKANET_LESSONS_INDEX": str(target)})
    assert got == str(target)


def test_this_test_session_redirected_the_index():
    from scripts import update_lessons_json
    assert REPO not in update_lessons_json.OUTPUT.parents
    assert Path(os.environ["MISAKANET_LESSONS_INDEX"]) == update_lessons_json.OUTPUT


def test_search_handler_has_no_local_gap_log_or_fallback():
    from misakanet.server.handlers import search
    assert not hasattr(search, "_GAPS_FILE")
    assert not hasattr(search, "_log_search_gap")
    assert not hasattr(search, "_fallback_search")


def test_a_contribution_does_not_append_to_the_repository():
    from scripts.contribution_queue import submit_contribution
    before = digest(QUEUE)
    submit_contribution(
        "lesson", user="test:preflight",
        title="preflight sentinel — must not reach the repository",
        problem="p", root_cause="r", fix="f", source="preflight-sentinel",
    )
    assert digest(QUEUE) == before


def test_the_redirected_queue_is_actually_written_to(tmp_path):
    from scripts.contribution_queue import submit_contribution
    import scripts.contribution_queue as queue_mod
    target = tmp_path / "queue.jsonl"
    old = queue_mod.QUEUE_FILE
    queue_mod.QUEUE_FILE = target
    try:
        submit_contribution("lesson", user="t", title="t", problem="p",
                            root_cause="r", fix="f", source="s")
    finally:
        queue_mod.QUEUE_FILE = old
    assert target.exists()
    assert json.loads(target.read_text(encoding="utf-8").splitlines()[0])["title"] == "t"
