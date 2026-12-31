#!/usr/bin/env python3
"""The two L1-267 arms must report buckets **identically** — the report quotes one table, not two.

Why a parity test rather than two independent unit tests
--------------------------------------------------------
The live arm is Python (`scripts/benchmarks/bench_live_267.py`) and the offline arm is Node
(`scripts/benchmarks/bench_local_267.mjs`). Both now split their rates by `lang` and `overlap_bucket` for the
2026-12-02 replay (#6139), because the original 2026-10-27 report published that split and dropping
it turned a two-population result into one average.

Once the same table exists in two languages, the failure mode is no longer "the formula is wrong"
— it is **"the two formulas disagree slightly"**, which shows up as two tables in one report that
cannot both be right. Nobody notices a 0.003 difference; they notice the report making no sense.

So this file feeds the *same* fixture through both implementations and demands byte-identical
output. The fixture deliberately contains every shape that has a wrong-looking-right version:

* a transport failure (must be excluded from every denominator, counted separately);
* a miss that returned something and a miss that returned nothing (only the second reaches the
  semantic fallback);
* a bucket whose every row failed (must be **absent**, not `0.000`);
* ranks 1/3/5 and one beyond the window, so R@3 and R@5 differ from R@1.

The Node side is the implementation; the Python side is reached by importing the script. Neither
assertion below is a restatement of the other — they compare two independent programs.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.benchmarks import bench_live_267 as live  # noqa: E402

NODE = shutil.which("node")

#: Every row shape that has a plausible wrong implementation, in one fixture.
FIXTURE = [
    {"lesson_id": "a", "lang": "en", "overlap_bucket": "high", "rank": 1, "no_match": False, "ids": ["a"], "ok": True},
    {"lesson_id": "b", "lang": "en", "overlap_bucket": "high", "rank": 3, "no_match": False, "ids": ["x", "y", "b"], "ok": True},
    {"lesson_id": "c", "lang": "en", "overlap_bucket": "low", "rank": 5, "no_match": False, "ids": ["x", "y", "z", "w", "c"], "ok": True},
    # a miss that returned the wrong lesson — never reaches the semantic fallback
    {"lesson_id": "d", "lang": "zh", "overlap_bucket": "low", "rank": None, "no_match": False, "ids": ["wrong"], "ok": True},
    # a miss that returned nothing — this is the one the fallback exists for
    {"lesson_id": "e", "lang": "zh", "overlap_bucket": "high", "rank": None, "no_match": True, "ids": [], "ok": True},
    # rank 7: inside top-5? no. It must not move R@5.
    {"lesson_id": "f", "lang": "en", "overlap_bucket": "low", "rank": 7, "no_match": False, "ids": ["1", "2", "3", "4", "5"] + ["6", "f"], "ok": True},
    # a call that never answered
    {"lesson_id": "g", "lang": "en", "overlap_bucket": "high", "rank": None, "no_match": False, "ids": [], "ok": False},
    # a bucket whose only row failed -> absent from the output, not present with zeros
    {"lesson_id": "h", "lang": "ko", "overlap_bucket": "low", "rank": None, "no_match": False, "ids": [], "ok": False},
]

NODE_SCRIPT = """
import { bucketRates } from './scripts/benchmarks/bench_267_buckets.mjs';
const rows = JSON.parse(process.argv[1]);
process.stdout.write(JSON.stringify(bucketRates(rows)));
"""


def _python_side() -> dict:
    return live.bucket_rates([dict(row) for row in FIXTURE])


def _node_side() -> dict:
    proc = subprocess.run(
        [NODE, "--input-type=module", "-e", NODE_SCRIPT, json.dumps(FIXTURE)],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    assert proc.returncode == 0, f"the node arm failed: {proc.stderr[-600:]}"
    return json.loads(proc.stdout)


@pytest.mark.skipif(NODE is None, reason="node is not installed, so the offline arm cannot be run")
def test_both_arms_report_the_same_buckets() -> None:
    py, js = _python_side(), _node_side()
    assert py["n_total"] == js["n_total"] == len(FIXTURE)
    assert py["transport_failures"] == js["transport_failures"] == 2, (
        "the two failed rows must be counted here and excluded everywhere else")
    assert py["buckets"] == js["buckets"], (
        "the two arms disagree, so the published table would depend on which script ran:\n"
        f"--- python only ---\n{json.dumps(_only(py['buckets'], js['buckets']), ensure_ascii=False, indent=1)}\n"
        f"--- node only ---\n{json.dumps(_only(js['buckets'], py['buckets']), ensure_ascii=False, indent=1)}")


def _only(a: dict, b: dict) -> dict:
    return {k: v for k, v in a.items() if b.get(k) != v}


def test_the_fixture_actually_exercises_the_traps() -> None:
    """A parity test over a fixture that misses a shape proves agreement about nothing."""
    summary = _python_side()
    buckets = summary["buckets"]
    assert "ko/low" not in buckets, "the all-failed bucket must be absent"
    assert "lang/ko" not in buckets
    # en/high holds a rank-1 and a rank-3 success plus one failed call: both successes are inside
    # top-3, so R@3 is 1.0 over n=2 — the failure is the only reason n is not 3.
    assert buckets["en/high"]["n"] == 2 and buckets["en/high"]["R@3"] == 1.0
    assert buckets["en/high"]["R@1"] == 0.5, "one of the two successes is a rank-1 hit"
    # en/low holds a rank-5 and a rank-7 success: only the rank-5 one is inside top-5.
    assert buckets["en/low"]["R@5"] == 0.5, "rank 5 counts, rank 7 does not"
    assert buckets["en/low"]["R@3"] == 0.0
    assert buckets["en/low"]["n"] == 2, "two successful rows in en/low, the failed one excluded"
    assert buckets["zh/low"]["miss_with_results"] == 1
    assert buckets["zh/high"]["miss_with_no_results"] == 1
    assert all("n" in b for b in buckets.values()), "every bucket carries its denominator"


def test_the_python_side_agrees_with_itself_on_ordering() -> None:
    """Bucket order is part of the rendered table; two runs must not shuffle it."""
    first, second = _python_side(), _python_side()
    assert list(first["buckets"]) == list(second["buckets"])
