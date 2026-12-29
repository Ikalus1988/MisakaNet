#!/usr/bin/env python3
"""The public-surface rule: a lesson may not teach a command name the corpus has never seen.

Why a gate and not a guideline
------------------------------
`lesson_gate` is the only thing between a submission and a permanently public lesson. The intake side
already carries an advisory banner (`unknownCommandSurface` in the worker), but an advisory banner
cannot stop anything: #3983 was published with its employer's private CLI in the thread, and the same
text in a lesson would have been published with it *and* indexed.

The false-positive rate is the reason this file exists at all. Measured while building the rule, with
the extractor reading every fenced block and every inline span as a command: **182 of 651 lessons
(28%)** were flagged, overwhelmingly for writing *code* — `case1`, `normalizerow`, `conftest.py`,
`e1`, `e3`. A gate that red-lights a quarter of the corpus is a gate people route around, so the
extraction now demands evidence (shell fence, or arguments, or a flag), and the tests below pin that
in both directions: the shapes that must fire, and the shapes that must stay quiet.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import lesson_gate  # noqa: E402

VOCAB = {"pytest", "npm", "docker", "git", "node", "pip", "curl", "cat", "lessons"}


def test_a_repeated_private_command_is_caught():
    """The #3983 shape: no backticks anywhere, a name repeated in command position with a flag."""
    text = ("mico login 无效。\n"
            "mico issue rerun 会把错误原文打出来。\n"
            "mico im message history 看最后一条回复。\n"
            "mico wiki search --json 正常。\n")
    assert "mico" in lesson_gate.unknown_surface_names(text, VOCAB)


def test_a_quoted_command_with_arguments_is_caught():
    assert lesson_gate.unknown_surface_names("run `zetaqx deploy --prod` first", VOCAB) == ["zetaqx"]


def test_a_known_tool_is_not_flagged():
    assert lesson_gate.unknown_surface_names("`pytest -q tests/` then `npm run build`", VOCAB) == []


def test_code_in_a_javascript_fence_is_not_a_command():
    """The 182-lesson false positive: a fence with no shell dialect is code, not a command."""
    text = "```js\ncase1(service, 'fail');\nnormalizerow(sqlite_constraint_unique);\n```\n"
    assert lesson_gate.unknown_surface_names(text, VOCAB) == []


def test_a_shell_fence_is_a_command():
    assert lesson_gate.unknown_surface_names("```bash\nzetaqx deploy\n```", VOCAB) == ["zetaqx"]


def test_a_single_inline_identifier_is_not_a_command():
    """`e1` in prose is a label; a command has arguments. This is the line that keeps prose quiet."""
    assert lesson_gate.unknown_surface_names("见 `e1` 与 `current_dt` 两处", VOCAB) == []


def test_a_dollar_prompt_is_a_command():
    assert lesson_gate.unknown_surface_names("$ zetaqx status", VOCAB) == ["zetaqx"]


def test_the_corpus_prefix_is_tolerated():
    """`node.js` is known because `node` is; the token splits on the dot exactly as the worker does."""
    assert lesson_gate.unknown_surface_names("`node.js --version`", VOCAB) == []


def test_public_analogue_is_an_accepted_answer():
    fm = {"title": "t", "public_analogue": "an agent whose liveness signals stay green after revocation"}
    assert lesson_gate.validate_public_surface(fm, "```bash\nmico issue rerun\n```", REPO) == []


def test_an_unknown_name_fails_the_lesson():
    problems = lesson_gate.validate_public_surface({}, "```bash\nzetaqx deploy\n```", REPO)
    assert len(problems) == 1
    assert "zetaqx" in problems[0]
    assert "public_analogue" in problems[0], "the failure has to name an accepted answer"


def test_a_missing_vocabulary_is_a_warning_not_a_pass(tmp_path, monkeypatch):
    """No vocabulary means no judgement. Silence would render as 'clean' — the failure mode this
    whole gate is about — so it must say so."""
    monkeypatch.setattr(lesson_gate, "load_public_vocabulary", lambda *a, **k: None)
    problems = lesson_gate.validate_public_surface({}, "```bash\nzetaqx deploy\n```", tmp_path)
    assert problems and problems[0].startswith("[warn]")
    assert "cannot check" in problems[0]


RENDERED = """---
title: "A checked-in skill can exist without being available to the client"
summary_plain: "A checked-in skill can exist without being available to the client."
trigger: "A checked-in skill can exist without being available to the client."
verify: "The client lists the skill."
---

## Problem

A checked-in skill can exist without being available to the client.

## Root Cause

The loader reads one directory.

## Fix

Reload it.

## Verification

The client lists the skill.
"""


def _gate(text: str, vocab=VOCAB) -> list[str]:
    """What the gate actually decides: prose for repetition, the whole document for code evidence."""
    fm, _ = lesson_gate.parse_frontmatter(text)
    return lesson_gate.validate_public_surface(fm, text, REPO)


def test_the_derived_fields_are_not_repetition():
    """One sentence copied into `title`/`summary_plain`/`trigger` is not three mentions.

    The bare-mention path exists so a name written in prose three times counts as evidence of a
    command. Counting the whole rendered file made the *converter's* copying look like the author's
    repetition: measured 2026-11-23, **18 of the 29** intake candidates the gate refused were refused
    only by this path — `checked-in`, `task-list`, `exhaust`, `arrival`, `vacancy` — each of which
    appears once in the prose and three times in the file.
    """
    assert _gate(RENDERED) == [], "prose, not a command name"
    # The raw counter still sees the body's own repetition; what changed is that the derived fields
    # are no longer counted. `checked-in` appears exactly once there.
    body = lesson_gate._lesson_body(RENDERED)
    assert body.count("checked-in") == 1


def test_a_units_row_is_not_a_command_named_after_its_first_unit():
    """`Tm [Nm],Nm [rpm],T0 [Nm]` is a table, not an invocation of `tm` (intake #5844).

    A FANUC report pastes a torque/life table into a code span. It has spaces, so `_is_command_span`
    read it as a command with arguments and the gate demanded `tm` be a public tool.
    """
    span = "Tm [Nm],Nm [rpm],T0 [Nm],L10 [h],L10 [year]"
    assert lesson_gate._is_command_span(span) is False
    assert lesson_gate.unknown_surface_names(span, VOCAB) == []


def test_a_sql_null_predicate_is_not_a_command_named_after_its_column():
    """`ship_weight IS NOT NULL AND ship_time IS NULL` is a predicate, not the command `ship_weight`."""
    span = "ship_weight IS NOT NULL AND ship_time IS NULL"
    assert lesson_gate._is_command_span(span) is False
    assert lesson_gate.unknown_surface_names(span, VOCAB) == []


def test_narrowing_for_those_two_shapes_did_not_stop_checking_real_names():
    """The trade this rule must not make: unblocking two intakes by widening the gate.

    A first attempt rejected any span containing `=`, `<`, `>`, `≈` or a bracketed run. Measured on
    the corpus, that changed what **70 of 1,207** lessons were checked for and stopped checking **87**
    names, most of them real private identifiers (`apisessionagenterror`, `authorizenaviappkey`).
    These four shapes carry genuine evidence and must keep it.
    """
    for span in ('curl -H "a=b"', "python - <<'EOF'", "UPDATE logs SET col = ?", "RUN <prog>"):
        assert lesson_gate._is_command_span(span) is True, span


def test_capitalised_robot_terms_in_prose_are_not_commands():
    """The 2026-12-28 robot-forum burst: vendors and signal names are capitalised, not CLIs.

    `yaskawa` / `pvar` used to be flagged from three sentences of plain prose, refusing 45 complete
    intakes at the batch precheck; these are names, not command invocations.
    """
    text = ("Yaskawa YRC1000 needs the shift-to motion.\n"
            "The Yaskawa controller stores a PVAR value.\n"
            "A Yaskawa user asked about PVAR offsets.\n")
    assert lesson_gate.unknown_surface_names(text, VOCAB) == []


def test_a_lowercase_word_repeated_mid_sentence_is_not_a_bare_command():
    """A lowercase adjective repeated mid-sentence is not command-position evidence either.

    Command prose starts a sentence (`mico login …`); `synchronised motion` inside three sentences
    is ordinary English and must stay quiet (the bare-mention path also requires lowercase).
    """
    text = ("The synchronised motion runs in one pass.\n"
            "The synchronised mode differs from relative.\n"
            "Use synchronised interpolation for arcs.\n")
    assert lesson_gate.unknown_surface_names(text, VOCAB) == []


def test_a_lowercase_command_repeated_at_sentence_start_is_still_caught():
    text = ("probequeue login 无效。\n"
            "probequeue issue rerun 打印原文。\n"
            "probequeue wiki search 是空的。\n")
    assert "probequeue" in lesson_gate.unknown_surface_names(text, VOCAB)


def test_real_repetition_in_the_prose_still_counts():
    """The other direction: the rule this replaced was not decoration.

    #3983 published an employer's private CLI written in plain prose. Three *different* sentences is
    still the evidence that a bare mention is a command, and reading the body does not touch it.
    """
    text = "mico login is refused.\nmico issue rerun prints the error.\nmico wiki search is empty.\n"
    assert lesson_gate.unknown_surface_names(text, VOCAB) == ["mico"]
    assert any("`mico`" in problem for problem in _gate(text))


def test_a_name_with_code_evidence_survives_the_derivation():
    """A private name does not become prose because it is also in the title.

    Code evidence (span, fence, prompt) is read from the whole document, frontmatter included — only
    the bare-mention *count* moved to the author's prose.
    """
    # The name must be unknown to **both** vocabularies this test touches, and it cannot be a fixed
    # literal: the fixture used `requires_openai_auth` until 2026-11-29, when that name was allowlisted
    # because it is a real key in the open-source `openai/codex` repository (#5525). An allowlist
    # entry is *supposed* to make such a name pass, so pinning the fixture to one turns a correct
    # allowlist decision into a red test — two correct changes cancelling out.
    #
    # Two vocabularies, because the two assertions below ask different questions: `VOCAB` is this
    # file's hand-written mini vocabulary (`unknown_surface_names` against it), and `_gate()` reads
    # the real `data/public-vocabulary.json`. A name that satisfies one can fail the other, which is
    # exactly what the first version of this fix did.
    import lesson_gate as _lg  # noqa: PLC0415
    production = (_lg.load_public_vocabulary(REPO, base=False) or set())
    private = next(n for n in ("mico", "zqx_private_probe", "qq_zz_unknown_probe")
                   if n not in VOCAB and n not in production)
    lesson = RENDERED.replace(
        "## Fix\n\nReload it.",
        f"## Fix\n\n```bash\n{private} --set\n```", 1)
    assert lesson != RENDERED, "fixture did not change"
    assert private in lesson_gate.unknown_surface_names(
        lesson, VOCAB, prose_source=lesson_gate._lesson_body(lesson))
    assert any(private in problem for problem in _gate(lesson))


# ── Four more data shapes (2026-11-28, #5860) ─────────────────────────────────────────────────────
#
# Each was measured over the corpus before being added, and the measurement is what decides whether a
# shape belongs here. `tests/test_public_surface_corpus_impact.py` re-runs it, so a future edit that
# quietly widens one of these patterns fails there rather than passing review.

def test_a_single_units_cell_is_not_a_command():
    """`Tm [Nm]` — the inline form of #5844's table. Measured: 0 lessons changed, 0 names lost."""
    assert lesson_gate._is_command_span("Tm [Nm]") is False
    assert lesson_gate._is_command_span("L10 [h]") is False
    # The comma form stays covered by the older rule; both must agree.
    assert lesson_gate._is_command_span("Tm [Nm],Nm [rpm]") is False


def test_a_comparison_is_not_a_command():
    """`total == 0`, `role === 'assistant'` — a predicate head, not a CLI (intake #4737)."""
    for span in ("total == 0", "role === 'assistant'", 'sys.platform == "win32"',
                 "row.entry_valid !== 1", "err != null"):
        assert lesson_gate._is_command_span(span) is False, span


def test_an_approximation_is_not_a_command():
    """`vy ≈ -190` — a measured value with a tolerance, not an invocation (intake #5893)."""
    assert lesson_gate._is_command_span("vy ≈ -190") is False
    assert lesson_gate._is_command_span("latency ⇒ 42ms") is False


def test_an_alarm_code_is_not_a_command():
    """`MEMO-128 parameters are different` — a controller alarm, not the tool `memo` (#3943, #5036)."""
    assert lesson_gate._is_command_span("MEMO-128 parameters are different") is False
    assert lesson_gate._is_command_span("OPTN-007 Unauthorized: 'R507 Ascii Upload'") is False
    assert lesson_gate._is_command_span("HRTL-050 Network is down") is False


def test_the_four_new_shapes_do_not_swallow_real_command_evidence():
    """The trade this rule must not make, stated as the shapes a widening usually breaks.

    Every span here is a real invocation with an argument, and each one is one character away from a
    shape rejected above (`pytest -q` vs `total == 0`, `python -c 'x=1'` vs `role === 'assistant'`).
    """
    keep = (
        "pytest -q",                                   # plain two-word command
        'curl -H "a=b"',                               # `=` inside an argument
        "python - <<'EOF'",                            # redirect
        "python -c 'x = 1'",                           # assignment *inside* an argument
        "UPDATE logs SET col = ?",                     # SQL that really is a statement, not a predicate
        "RUN <prog>",                                  # FANUC TP
        "git log --oneline",                           # flags
        "pip install -q requests",                     # longer argc
    )
    for span in keep:
        assert lesson_gate._is_command_span(span) is True, span


def test_a_bare_enum_assignment_is_still_a_command():
    """A bare `KEY = value` rule is still rejected — and that is a measured decision (#5895).

    Rejecting *any* assignment changes 48 lessons and drops 51 names the allowlist does not cover —
    `apisessionagenterror`, `authorizenaviappkey`, … — i.e. exactly the private identifiers this check
    exists to find. `process_mode = Node.PROCESS_MODE_DISABLED` has a non-call right-hand side, so it
    keeps counting as a command until its span is rewritten; only the two *narrow* assignment shapes
    below (quoted string / single function call) are exempt.
    """
    assert lesson_gate._is_command_span("process_mode = Node.PROCESS_MODE_DISABLED") is True


def test_a_string_assignment_is_not_a_command():
    """`model_provider = "custom"` — a config key = string literal, not the command `model_provider`
    (intake #5525). Measured: 5 lessons / 4 names, every one a config key."""
    for span in ('model_provider = "custom"', "CACHE = 'bms-web-v1'", 'rename_all = "snake_case"'):
        assert lesson_gate._is_command_span(span) is False, span


def test_a_function_call_assignment_is_not_a_command():
    """`BS = chr(92)` — a code assignment whose RHS is a call, not the command `bs` (intake #5171).
    Measured: 4 lessons / 6 names, every one a code variable."""
    for span in ("BS = chr(92)", "slot_frames = ceil(slot_seconds * fps)", "client = OpenAI()"):
        assert lesson_gate._is_command_span(span) is False, span


def test_a_status_line_is_not_a_command():
    """A log/status message in backticks is data, not an invocation (intake #4774).

    `scheduled task auto-resume failed` / `Access is denied` / `GnuTLS recv error` are what an error
    field contains. A status word alone is not enough to relax the rule; the whole span must also be
    plain words with no flag and no shell metacharacter.
    """
    for span in ("scheduled task auto-resume failed", "auto-resume failed",
                 "Access is denied", "GnuTLS recv error"):
        assert lesson_gate._is_command_span(span) is False, span
    # A real two-word invocation that merely ends in a status-like word stays a command: there is no
    # flag/meta shape here either, so the compound-head guard is what keeps `rm failed` out of the rule.
    assert lesson_gate._is_command_span("rm failed") is True


# ── #5860 acceptance: the six reported spans and the four real commands, pinned together ──────────
@pytest.mark.parametrize("span", [
    "Tm [Nm],Nm [rpm],T0 [Nm],L10 [h],L10 [year]",
    "BS = chr(92)",
    "user_confirmed === true",
    "ship_weight IS NOT NULL AND ship_time IS NULL",
    "auto-resume failed",
    'model_provider = "custom"',
])
def test_issue_5860_reported_spans_are_not_commands(span):
    assert lesson_gate._is_command_span(span) is False


@pytest.mark.parametrize("span", ["pytest -q", "git status", "npm ci", "docker compose up -d"])
def test_issue_5860_real_commands_stay_commands(span):
    assert lesson_gate._is_command_span(span) is True
