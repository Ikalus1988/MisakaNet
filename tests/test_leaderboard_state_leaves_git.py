#!/usr/bin/env python3
"""Leaderboard state lives in the store that owns it, not in `data/` (issue #1919).

`leaderboard-watch.yml` used a **git commit** to remember four mutable fields — "the last #1 I saw",
so it could tell when the board moved. Over its life that produced 1,026 commits, a quarter of the
repository's history, at up to 1,549 runs; it also collided with the release job's own commit
(#1916/#1917) and needed a `concurrency` group and then a "only write when it actually changed"
guard (#1918) to stop costing so much. The generalised diagnosis is in the issue: **"value changed
→ notify" is a state machine, not a document**, and git stores "a sequence of meaningful,
revertible changes". One store was being asked to be the other.

The workflow is gone (2026-10-15) and the contributor board is computed by the worker's daily cron
with its state in D1. What this file pins is the *shape*, so it cannot come back:

* no leaderboard state file exists under `data/`, and the generator does not write one. A
  generator writes artifacts; a state machine belongs to the process that owns the lifecycle
  (`workers/register-proxy-sw.js`, `LEADERBOARD_STATE_KEY`, read back at
  `GET /api/leaderboard/state` with nothing writing over HTTP);
* no workflow commits leaderboard files to `main`. A push-triggered job that commits a generated
  file to the branch it is triggered by is the exact race #1917 documented;
* the bench artifact is internally consistent. The acceptance criterion was "`leaderboard.json` and
  `leaderboard_meta.json` must agree", and the honest end state of that question is that only one
  answer is left — but a single answer can still be internally wrong, which is what the last test
  checks.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"
GENERATOR = REPO / "scripts" / "gen_leaderboard.py"
WORKER = REPO / "workers" / "register-proxy-sw.js"
WORKFLOWS = REPO / ".github" / "workflows"
BENCH = DATA / "bench_leaderboard.json"


def test_no_leaderboard_state_file_is_committed():
    """The state machine left git on 2026-10-15 (workflow) and 2026-12-01 (the meta file)."""
    stale = sorted(p.name for p in DATA.glob("leaderboard*meta*"))
    assert stale == [], (
        f"{stale} is back in data/ — that file is a `last_seen_value` cache, not an artifact: it "
        "changes on every write, which is what made a quarter of this repository's history "
        "leaderboard snapshots (#1919)")


def strip_docstrings(source: str) -> str:
    """The module's prose, minus its docstrings — where the *history* of a decision belongs.

    A test that forbids a filename anywhere in the file would forbid the sentence explaining why
    the file is gone, and that sentence is the reason the next reader does not put it back.
    """
    import ast

    tree = ast.parse(source)
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                constant = body[0].value
                if isinstance(constant.value, str):
                    spans.append((constant.lineno, constant.end_lineno))
    lines = source.splitlines()
    for start, end in spans:
        for index in range(start - 1, end):
            lines[index] = ""
    # Comments too: they carry the same explanations and cannot persist anything.
    return chr(10).join("" if line.lstrip().startswith("#") else line for line in lines)


def test_the_generator_writes_only_the_artifact():
    """Code, not prose: a docstring that explains the deletion is the signpost, not a regression."""
    code = strip_docstrings(GENERATOR.read_text(encoding="utf-8"))
    for forbidden in ("leaderboard_meta", "META_FILE", "save_meta", "load_meta"):
        assert forbidden not in code, (
            f"`{forbidden}` is back in scripts/gen_leaderboard.py's code: the generator is "
            "persisting state again, and every run of it now writes a new commit's worth of diff "
            "(#1919)")
    assert '"bench_leaderboard.json"' in code, (
        "the generator no longer names the artifact it produces")


def test_the_generator_points_at_where_the_state_went():
    """A deleted thing needs a signpost, or the next reader re-adds it."""
    source = GENERATOR.read_text(encoding="utf-8")
    assert "/api/leaderboard/state" in source, (
        "scripts/gen_leaderboard.py no longer says where the '#1 changed' state lives; without the "
        "pointer, the next person to want change detection adds the file back (that is how it came "
        "back once already)")
    assert "#1919" in source, "the reason this script has no notification is not recorded"


def test_no_workflow_commits_leaderboard_files():
    offenders = []
    for workflow in sorted(WORKFLOWS.glob("*.y*ml")):
        text = workflow.read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            # The two ways this came back before: a `git add`/`git commit` that names the file, and
            # a script step that runs the generator and then commits its output.
            if re.search(r"git (add|commit|push)", stripped) and "leaderboard" in stripped:
                offenders.append(f"{workflow.name}: {stripped}")
    assert offenders == [], (
        "a workflow commits a leaderboard file to the branch it runs on — the push-triggered "
        "write-back race (#1917), and 1,026 commits of history (#1919):\n  " + "\n  ".join(offenders))


def test_the_worker_owns_the_state_and_says_how_to_read_it():
    source = WORKER.read_text(encoding="utf-8")
    assert 'const LEADERBOARD_STATE_KEY = "contributor_leaderboard";' in source, (
        "the worker's state key moved or vanished; the D1 row is the only place 'last seen #1' lives")
    assert "async function readLeaderboardState(" in source, (
        "nothing reads the stored leaderboard state")
    assert "async function storePut(" in source, (
        "the worker stores the leaderboard state some other way — if that is no longer the D1/KV "
        "store, the state is somewhere a reader cannot reach")
    assert 'url.pathname === "/api/leaderboard/state"' in source, (
        "`GET /api/leaderboard/state` is the documented way to read the state; without it the state "
        "is write-only")
    assert re.search(r'const LEADERBOARD_CRON = "[\d*/,\- ]+";', source), (
        "the leaderboard cron constant is gone, so something else must be driving the comparison")


@pytest.mark.parametrize("field", ["total_agents", "leaderboard", "generated_at"])
def test_the_bench_artifact_still_has_its_fields(field: str):
    payload = json.loads(BENCH.read_text(encoding="utf-8"))
    assert field in payload, f"data/bench_leaderboard.json lost {field!r}; consumers read it"


def test_the_bench_artifact_agrees_with_itself():
    """The residue of the acceptance criterion: only one answer is left, so it has to be right.

    The deleted meta file said `total_agents: 0` while this file said 1. That could not have been
    caught by comparing the two (nobody knew which one was authoritative) — but it *is* catchable
    here: the count, the rows and the ranks are three statements about the same list.
    """
    payload = json.loads(BENCH.read_text(encoding="utf-8"))
    rows = payload.get("leaderboard") or []
    assert payload.get("total_agents") == len(rows), (
        f"total_agents={payload.get('total_agents')} but the leaderboard has {len(rows)} rows")
    assert [row.get("rank") for row in rows] == list(range(1, len(rows) + 1)), (
        "ranks are not 1..n in order: " + repr([row.get("rank") for row in rows]))
    for row in rows:
        total = row.get("total_tasks") or 0
        if total:
            expected = round(100 * (row.get("passed") or 0) / total, 1)
            assert abs((row.get("pass_rate") or 0) - expected) <= 0.1, (
                f"{row.get('agent')}: pass_rate {row.get('pass_rate')} != "
                f"{row.get('passed')}/{total} = {expected}")
