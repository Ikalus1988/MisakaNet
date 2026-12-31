#!/usr/bin/env python3
"""Truth guards for the LessonReuseBench public pages.

LessonReuseBench was a stub on 2026-09-25, and three public pages presented it as runnable.
The harness was implemented on 2027-01-01 (#2221). These guards keep the stub from coming
back and keep the old fabricated results retired.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "benchmarks" / "lesson_reuse_bench.py"
DESIGN = REPO / "docs" / "lesson-reuse-benchmark.md"
CHALLENGE = REPO / "docs" / "benchmark-challenge.md"
ARTICLE = REPO / "docs" / "articles" / "can-agents-learn-from-failures.md"
PAGES = (DESIGN, CHALLENGE, ARTICLE)

STUB_MARKERS = (
    "from agents import YourAgent",
    "Placeholder for actual score calculation",
)


def test_the_stub_markers_are_gone():
    code = SCRIPT.read_text(encoding="utf-8")
    present = [marker for marker in STUB_MARKERS if marker in code]
    assert not present, f"the LessonReuseBench stub markers came back: {present}"
    assert "from agents import" not in code


def test_the_public_pages_do_not_present_the_harness_as_unrunnable():
    for page in PAGES:
        text = page.read_text(encoding="utf-8").lower()
        for phrase in ("cannot run", "is a stub", "not open yet"):
            assert phrase not in text, f"{page.relative_to(REPO)} still says {phrase!r}"


def test_every_page_that_names_the_script_documents_the_real_command():
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        if "lesson_reuse_bench.py" in text:
            assert "--agent-cmd" in text, (
                f"{page.relative_to(REPO)} names lesson_reuse_bench.py without documenting "
                "--agent-cmd"
            )


FABRICATED = (
    "All 3 task pairs are structurally valid",
    "The scoring correctly rewards agents that retrieve and adapt lessons",
    "Task B always has a relevant lesson available in the pool",
    "The biggest differentiator is whether the agent *searches* before *debugging*",
)


def test_the_fabricated_results_are_gone():
    """The four bullets described a dry run that exited at import.

    They may appear **inside** the correction table (that is what a retraction looks like) and
    nowhere else — the first version of this rule accepted "the claim is somewhere in the file
    next to the table", which passed while the claim was restored as a bullet outside it. A rule
    with that escape hatch is decoration.
    """
    lines = ARTICLE.read_text(encoding="utf-8").splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.strip().startswith("| then | now |")), None
    )
    assert start is not None, (
        "the correction table is gone — these four claims were never measured, so the "
        "retraction has to stay"
    )
    end = next(
        (i for i in range(start + 1, len(lines)) if not lines[i].strip().startswith("|")),
        len(lines),
    )
    outside = "\n".join(lines[:start] + lines[end:])
    for claim in FABRICATED:
        assert claim not in outside, (
            f"{claim!r} is asserted outside the correction table; nothing ever measured it"
        )
    challenge = CHALLENGE.read_text(encoding="utf-8")
    for claim in FABRICATED:
        assert claim not in challenge, f"{claim!r} reappeared on the challenge page"


def test_the_example_output_is_labelled_as_an_illustration():
    text = DESIGN.read_text(encoding="utf-8")
    assert "illustration, not a measurement" in text, (
        "the design doc prints a `total_score`/`delta_vs_no_lesson` example; it must say it is "
        "not measured"
    )
