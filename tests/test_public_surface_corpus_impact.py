#!/usr/bin/env python3
"""What a `_is_command_span` widening actually costs, measured over the whole corpus.

`lesson_gate` is a gate on 1,200+ published lessons, so "does this shape unblock the intake that
motivated it" is only half the question. The other half is "how many lessons start being checked for
different names", and that number is what decides whether a shape belongs in `_DATA_SPAN_PATTERNS`.

The 2026-11-28 additions were each measured this way before landing, and the numbers are recorded in
the gate's own comment block. A comment is not a gate though, so this file re-derives them: if a
future edit widens `_COMPARISON` to any `=` (which was rejected: 48 lessons changed, 51 allowlisted
names dropped), the assertion here goes red with the measured numbers rather than passing review
because the comment still says "measured".

Why a corpus test rather than fixtures: the fixtures pin the *shape* of each rule (that a units cell
is rejected and `pytest -q` is not), while this file pins the *size of the blast radius*. Both are
needed — the first catches "this rule is wrong", the second catches "this rule is right but much
bigger than the comment claims".
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import lesson_gate  # noqa: E402

pytestmark = pytest.mark.live_corpus

LESSONS = sorted((REPO / "lessons").rglob("*.md"))


def _identifiers(text: str, body: str) -> set[str]:
    return set(lesson_gate.command_surface_identifiers(text, prose_source=body))


@pytest.fixture(scope="module")
def corpus():
    if not LESSONS:
        pytest.skip("no lessons/ in this checkout")
    rows = []
    for path in LESSONS:
        text = path.read_text(encoding="utf-8")
        _fm, body = lesson_gate.parse_frontmatter(text)
        rows.append((path, text, body))
    return rows


#: The shapes as they were before 2026-11-28. Every number below is measured against this baseline,
#: never against whatever the module currently holds — otherwise a shape would be measured against
#: itself and the difference would always be empty.
BASELINE = (lesson_gate._UNITS_ROW, lesson_gate._SQL_NULL_PREDICATE)


def _impact(corpus, patterns) -> tuple[int, set[str]]:
    """How many lessons change, and which names stop being checked, relative to `BASELINE`."""
    original = lesson_gate._DATA_SPAN_PATTERNS
    try:
        rows = []
        for _path, text, body in corpus:
            lesson_gate._DATA_SPAN_PATTERNS = BASELINE
            before = _identifiers(text, body)
            lesson_gate._DATA_SPAN_PATTERNS = tuple(patterns)
            after = _identifiers(text, body)
            rows.append((before, after))
    finally:
        lesson_gate._DATA_SPAN_PATTERNS = original
    changed = sum(1 for before, after in rows if before != after)
    lost: set[str] = set()
    for before, after in rows:
        lost |= before - after
    return changed, lost


def test_the_units_cell_shape_is_free(corpus):
    """`Tm [Nm]` — 0 lessons at the time of writing, and a small ceiling rather than a hard zero.

    Measured 0 when the shape landed (2026-11-28). It is 1 on 2026-11-29, and the new lesson is the
    point: an intake about a CSV header containing `Tm [Nm]` was converted (#5844), so a lesson now
    contains the exact span the shape exists to reject. The shape **stopping** checking `tm` there is
    the intended behaviour, not a regression — a table cell is not a command called `tm`.

    A hard `== 0` would have turned every future conversion of this class red, so the assertion is a
    ceiling. What must not happen is the shape swallowing names that are not table cells; the
    `lost` set is what would show that, and it is allowed to grow only by names that appear inside a
    bracketed-unit span.
    """
    changed, lost = _impact(corpus, BASELINE + (lesson_gate._UNITS_CELL,))
    assert changed <= 3, (
        f"the units-cell shape changes {changed} lesson(s) and stops checking {sorted(lost)}")
    # Column headers and unit symbols, never a program name.
    assert lost <= {"tm", "t0", "n0", "nm", "l10"}, sorted(lost)


def test_the_approximation_shape_is_free(corpus):
    """`vy ≈ -190` — 0 lessons when it landed; 1 since a Godot lesson was converted (#5893).

    Same reasoning as the units-cell case above: the ceiling exists so that converting an intake
    which quotes a measured value does not fail this file. `vy` is a velocity component in the
    lesson's own GDScript, never a program.
    """
    changed, lost = _impact(corpus, BASELINE + (lesson_gate._APPROXIMATION,))
    assert changed <= 3, (
        f"the approximation shape changes {changed} lesson(s) and stops checking {sorted(lost)}")
    assert lost <= {"vy", "vx", "vz"}, sorted(lost)


def test_the_comparison_shape_stays_small(corpus):
    """`total == 0` — measured 14 lessons, 16 names, every one a predicate head.

    The bound is a ceiling rather than an equality: lessons keep being added, and a few more
    comparisons arriving is expected. What must not happen is the *class* widening — rejecting any
    `=` instead of a comparison against a literal changes 48 lessons and drops 51 names that are not
    allowlisted, and that is the number this assertion exists to separate.
    """
    changed, lost = _impact(corpus, BASELINE + (lesson_gate._COMPARISON,))
    assert changed <= 25, f"comparison shape changes {changed} lessons; measured 14 on 2026-11-28"
    assert len(lost) <= 30, f"comparison shape stops checking {len(lost)} names: {sorted(lost)}"


def test_the_alarm_code_shape_stays_small(corpus):
    """`MEMO-128 parameters are different` — measured 6 lessons, 6 names, all alarm codes."""
    changed, lost = _impact(corpus, BASELINE + (lesson_gate._ALARM_CODE,))
    assert changed <= 15, f"alarm-code shape changes {changed} lessons; measured 6 on 2026-11-28"
    assert len(lost) <= 15, f"alarm-code shape stops checking {len(lost)} names: {sorted(lost)}"
    # The names it stops checking should look like codes, not like programs.
    for name in lost:
        assert any(ch.isdigit() for ch in name), f"{name!r} is not an alarm code"


def test_the_string_assignment_shape_stays_small(corpus):
    """`model_provider = "custom"` — measured 5 lessons / 4 names, all config keys (#5525)."""
    changed, lost = _impact(corpus, BASELINE + (lesson_gate._STRING_ASSIGNMENT,))
    assert changed <= 10, (
        f"the string-assignment shape changes {changed} lesson(s) and stops checking {sorted(lost)}")
    # `p_str` is a KAREL module-level string variable (`p_str = "..."`), not a program name.
    # `erroractionpreference` is PowerShell's `$ErrorActionPreference = "Stop"` preference; the
    # 2026-12-29 Windows submission quotes it and is the first corpus lesson to exercise this shape.
    assert lost <= {"cache", "erroractionpreference", "model_provider", "output", "p_str", "rename_all"}, sorted(lost)


def test_the_function_call_assignment_shape_stays_small(corpus):
    """`BS = chr(92)` — measured 4 lessons / 6 names, all code variables (#5171)."""
    changed, lost = _impact(corpus, BASELINE + (lesson_gate._FUNCTION_CALL_ASSIGNMENT,))
    assert changed <= 10, (
        f"the call-assignment shape changes {changed} lesson(s) and stops checking {sorted(lost)}")
    # `client`/`guid` joined the set on 2026-12-28: tightening the bare-mention rule stopped
    # flagging them in prose, so these assignments are now the only place the shape sees them.
    # Both are local variable names (`client = Client("my-db-tools")`), never a program name.
    assert lost <= {"bs", "client", "details.reason", "expected_total", "feat", "guid",
                    "hmodel", "slot_frames"}, sorted(lost)


def test_the_status_line_shape_stays_small(corpus):
    """`scheduled task auto-resume failed` — measured 3 lessons / 3 names, all common words (#4774).

    A status line carries status words (`failed` / `error` / `denied` / …), so it measures like a log
    message: the heads it stops checking are words like `web`, `access`, `gnutls` (and one controller
    alarm code, `INTP-313`) — never a program.
    """
    changed, lost = _impact(
        corpus, BASELINE + (lesson_gate._STATUS_LINE, lesson_gate._COMPOUND_STATUS))
    assert changed <= 8, (
        f"the status-line shape changes {changed} lessons and stops checking {sorted(lost)}")
    assert lost <= {"web", "access", "gnutls", "intp-313"}, sorted(lost)


def test_an_assignment_rule_would_cost_too_much(corpus):
    """The shape that was measured and **rejected**, kept as a recorded decision (#5171, #5895).

    A bare `KEY = value` rule is the obvious next step and it is why those two intakes are still
    open. Re-running it here is the only way to keep that honest: if the cost ever drops (the corpus
    rewrites those spans), this assertion goes red and the decision is worth revisiting. Until then,
    `BS = chr(92)` is treated as a command and the intake needs its span rewritten — not the gate.
    """
    import re

    assignment = re.compile(r"^\$?\s*[A-Za-z_][\w.\[\]]*\s+=\s+\S")
    changed, lost = _impact(corpus, BASELINE + (assignment,))
    assert changed >= 30, (
        f"the assignment rule now changes only {changed} lessons — the recorded cost was 48; "
        f"revisit #5171 / #5895 if that is real")
    assert len(lost) >= 30, (
        f"the assignment rule now stops checking only {len(lost)} names — recorded 51; the trade "
        f"may be affordable now, so re-measure and update the gate's comment")
