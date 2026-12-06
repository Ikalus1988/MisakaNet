#!/usr/bin/env python3
"""The ablation harness must be able to say "prune" — and say it for the stated reason (#6266).

The protocol in `docs/maintainer/agent-text-ablation-2026-12-06.md` §4.4 is only a decision rule if
the code applies it the same way twice. Three things can silently make it not:

* the **arm split** drifts (arm B is "the consumer half", and a section renumbering would quietly
  make B equal to A, turning a comparison into a tautology);
* the **decision rule** is "median gap < 2", and an implementation that reports the gap but never
  reaches the verdict is a number nobody acts on;
* the **task-by-task guard** (a larger arm losing a task the smaller one solves) overrides the
  median, and an implementation that checks the median first would keep a net-harmful arm.

These are pure functions over text and score rows, so they are tested without calling a model.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import agent_text_ablation as ablation  # noqa: E402


# ── the arm split ────────────────────────────────────────────────────────────────────────────────

SAMPLE = """\
# Title

> preamble

## 1. one
body one

## 2. two
body two

## 3. three
body three

## 4. four
body four

## 5. five
body five

## 6. six (maintainer red lines)
body six

## 7. seven (doc index)
body seven
"""


def test_consumer_half_keeps_one_through_five():
    kept = ablation.consumer_half(SAMPLE)
    for heading in ("## 1.", "## 2.", "## 3.", "## 4.", "## 5."):
        assert heading in kept, f"{heading} should be in the consumer half"
    assert "## 6." not in kept and "## 7." not in kept


def test_consumer_half_is_strictly_smaller_than_the_whole():
    """The comparison is a tautology if arm B equals arm A."""
    assert len(ablation.consumer_half(SAMPLE)) < len(SAMPLE)


def test_consumer_half_keeps_the_preamble():
    """The preamble states the two-audience split; dropping it would change arm B's meaning."""
    assert "preamble" in ablation.consumer_half(SAMPLE)


def test_a_renumbered_section_is_not_mistaken_for_a_consumer_section():
    """§6 renamed to §2 would move a maintainer section into the consumer half silently."""
    renamed = SAMPLE.replace("## 6. six (maintainer red lines)", "## 2b. six (maintainer red lines)")
    # `2b.` does not match `## [1-5]\.`, so it stays out — the split is by heading shape.
    assert "six (maintainer red lines)" not in ablation.consumer_half(renamed)


# ── the decision rule ────────────────────────────────────────────────────────────────────────────

def _rows(**per_arm: list[bool]) -> list[dict]:
    """Build score rows from {arm: [solved_task, solved_task, ...]} per replicate."""
    rows = []
    tasks = ("encoding", "dco")
    for arm, cells in per_arm.items():
        for index, solved in enumerate(cells):
            rows.append({
                "arm": arm,
                "replicate": index // 2 + 1,
                "task": tasks[index % 2],
                "solved": solved,
            })
    return rows


def test_a_tie_at_the_ceiling_prunes_the_larger_set(capsys):
    """The result this repository actually measured: 2/2/2 for all three arms.

    **Read the ceiling before reading the verdict.** All 18 cells solved both tasks, so the measure
    has zero variance: `2/2/2` cannot distinguish "the text helped" from "the text was ignored".
    What this test pins is that the *pre-registered rule was applied as written* — not that the
    text is worthless. `docs/maintainer/agent-text-ablation-2026-12-06.md` §5.1 says the same thing
    at length, and a future reader who treats this verdict as evidence that `AGENTS.md` can be
    deleted would be misreading a tie at the top as a win at the bottom.
    """
    ablation.report(_rows(A=[True] * 6, B=[True] * 6, C=[True] * 6))
    out = capsys.readouterr().out
    assert "median(A) - median(C) = 0" in out
    assert "prune A to C's size" in out


def test_a_two_point_gap_keeps_the_larger_set(capsys):
    """The other side of the rule: if A really wins by 2, the text earned its context window."""
    # C solves nothing; A solves both tasks in every replicate.
    ablation.report(_rows(A=[True] * 6, C=[False] * 6))
    out = capsys.readouterr().out
    assert "keep A's extra text" in out, out


def test_a_lost_task_is_reported_as_a_regression_not_as_a_median_gap(capsys):
    """The guard: A losing a task C solves is a regression, whatever the medians say.

    A solves `encoding` only (score 1 per replicate), C solves both (score 2), so the median gap is
    -1 and the median rule would prune as well. The point of the test is that the *reason* names
    the guard — a smaller arm is not automatically the better one when a task was lost.

    (The previous name claimed "a winning median", which this fixture never builds: A's median is
    lower. A test whose name states a case it does not construct teaches the wrong thing.)
    """
    rows = []
    for replicate in (1, 2, 3):
        rows.append({"arm": "A", "replicate": replicate, "task": "encoding", "solved": True})
        rows.append({"arm": "A", "replicate": replicate, "task": "dco", "solved": False})
        rows.append({"arm": "C", "replicate": replicate, "task": "encoding", "solved": True})
        rows.append({"arm": "C", "replicate": replicate, "task": "dco", "solved": True})
    ablation.report(rows)
    out = capsys.readouterr().out
    assert "task-by-task guard" in out, out
    assert "regardless of the median" in out, out


def test_an_incomplete_run_does_not_invent_a_verdict(capsys):
    """Only C measured: the rule needs A and C, so it must decline rather than default."""
    ablation.report(_rows(C=[True] * 6))
    out = capsys.readouterr().out
    assert "incomplete" in out
    assert "DECISION" not in out


# ── the fixtures are the ones #1819 verified ────────────────────────────────────────────────────

def test_the_scored_tasks_are_the_verified_ones():
    """This harness delegates scoring; a task name it invents would have no verified fixture."""
    from bounty_tasks import TASKS  # noqa: PLC0415 — deliberately late, it is the source of truth

    assert ablation.TASKS, "the harness scores no tasks — a subset of anything is true of this"
    assert set(ablation.TASKS) <= set(TASKS), (
        f"{set(ablation.TASKS) - set(TASKS)} is scored here but has no fixture in bounty_tasks.py"
    )
