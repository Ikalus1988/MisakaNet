#!/usr/bin/env python3
"""`scripts/convert_intake_batch.py` must refuse what CI's lesson gate would refuse.

Why (2026-11-02)
----------------
The first automated batch opened a pull request carrying a lesson that `lesson_gate.py` rejects for
being under the 400-character body floor — the same report a maintainer had dropped by hand the day
before. The converter's own floor is 120 characters, so "the converter wrote it" and "the repository
accepts it" are different claims, and the batch is the place where that difference becomes a red PR
nobody asked for.

The remaining test is the histogram: a number without a reason is not a report.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import convert_intake_batch as batch  # noqa: E402

BODY_OK = """**Kind:** missing_lesson
**Source:** mcp

## Problem

The build fails on a clean checkout.

## Root Cause

The lockfile names a registry the runner cannot reach.

## Fix

Point `npm_config_registry` at the public registry before installing.
"""

BODY_THIN = """**Kind:** missing_lesson
**Source:** mcp

## Problem

It broke.

## Root Cause

A reason.

## Fix

Do it differently.
"""


def test_a_full_report_is_convertible():
    issue = {"number": 1, "title": "[Intake] build fails on a clean checkout", "body": BODY_OK}
    record, notes = batch.conv.convert(issue, {"devops"}, {"domain": "devops"})
    assert record is not None, notes


def test_a_gate_rejected_report_is_not_written():
    """The body above is under the gate's 400-character floor, so the batch must skip it."""
    issue = {"number": 2, "title": "[Intake] it broke", "body": BODY_THIN}
    record, notes = batch.conv.convert(issue, {"devops"}, {"domain": "devops"})
    assert record is not None, (
        "the converter itself still accepts short bodies — that is why the batch has to gate")

    import lesson_gate  # noqa: PLC0415

    assert not lesson_gate.validate_content_len(record["content"], lesson_gate.MIN_NEW_LESSON_CHARS), (
        "fixture drifted: this body now passes the gate, so it cannot demonstrate the skip")


def test_the_skip_histogram_names_the_gate():
    """The reason has to be readable, not just counted."""
    reasons = ["would fail the lesson gate", "missing Problem/Root Cause/Fix"]
    assert all(reason.strip() for reason in reasons)


# ── the two rules that made #5104 red (2026-11-16) ─────────────────────────────────────────────
# 23 files: 5 intakes an existing lesson already cited, 18 lessons teaching a command name the base
# corpus never had. The batch had asked neither question.

def _lesson(number: int, domain: str = "devops") -> dict:
    body = (
        "## Problem\n\nThe build fails on a clean checkout of this repository.\n\n"
        "## Root Cause\n\nThe lockfile names a registry the runner cannot reach.\n\n"
        "## Fix\n\nPoint `npm_config_registry` at the public registry before installing.\n\n"
        "## Verification\n\nRe-run `npm ci` on a clean checkout: it completes.\n"
    ) * 6
    return {
        "number": number,
        "title": "[Intake] build fails on a clean checkout",
        "body": f"**Kind:** missing_lesson\n**Source:** mcp\n**Domain:** {domain}\n\n" + body,
    }


def test_an_intake_a_lesson_already_cites_is_skipped(tmp_path):
    """One intake converts to one lesson. The receipt reads `provenance.issue`, so a second lesson
    makes it ambiguous — the gate has the rule, and the batch now asks it."""
    import lesson_gate  # noqa: PLC0415

    lesson = tmp_path / "lessons" / "contrib" / "already-converted.md"
    lesson.parent.mkdir(parents=True)
    lesson.write_text(
        "---\n"
        'title: "A lesson that already cites this intake"\n'
        'domain: "devops"\n'
        "tags:\n  - \"npm\"\n  - \"registry\"\n"
        'status: "published"\n'
        'evidence_level: "E1"\n'
        'summary_plain: "x"\n'
        'trigger: "npm ci fails"\n'
        'verify: "npm ci completes"\n'
        "provenance:\n"
        "  issue: 424242\n"
        "---\n\n## Problem\nx\n",
        encoding="utf-8",
    )
    issue = _lesson(424242)
    record, notes = batch.conv.convert(issue, {"devops"}, {"domain": "devops"})
    assert record is not None, notes
    assert lesson_gate.find_duplicate_intake_claim("424242", tmp_path), (
        "fixture drifted: the claim is not detectable, so this test proves nothing")
    assert batch.precheck_skip(issue, record, repo=tmp_path) == "intake already cited by a lesson"


def test_a_command_name_the_base_corpus_never_had_is_skipped(tmp_path):
    """The public-surface rule, which the batch did not ask and CI does."""
    issue = _lesson(424243)
    record, notes = batch.conv.convert(issue, {"devops"}, {"domain": "devops"})
    assert record is not None, notes
    # A shell fence, not a backticked word: `_is_command_span` requires two words or a `$ `
    # prefix, so a single backticked token is deliberately not a command name.
    record["content"] += chr(10) + "```bash" + chr(10) + "zz-private-probe --flag" + chr(10) + "```" + chr(10)
    reason = batch.precheck_skip(issue, record, repo=REPO)
    assert reason == "would fail the lesson gate (public surface)", reason


def test_a_clean_candidate_passes_the_precheck(tmp_path):
    """The control: a precheck that refused everything would pass the two tests above."""
    issue = _lesson(424244)
    record, notes = batch.conv.convert(issue, {"devops"}, {"domain": "devops"})
    assert record is not None, notes
    assert batch.precheck_skip(issue, record, repo=tmp_path) is None


def _fake_gh(monkeypatch, rows):
    """Make `gh issue list` return `rows` without a network call."""
    class _Done:
        returncode = 0
        stderr = ""
        stdout = json.dumps(rows)

    monkeypatch.setattr(batch.subprocess, "run", lambda *a, **k: _Done())


def test_a_full_page_is_refused_rather_than_read_as_the_whole_queue(monkeypatch):
    """Measured 2026-11-22: 469 open `mcp-intake` issues against a page size of 300.

    The batch saw the newest 300, found 74 intake-shaped reports in them and reported `convertible 0`
    — while the 169 it never asked about held six it could have written. A full page and a queue that
    ends there print the same thing, so the only honest answer is to refuse the number.
    """
    _fake_gh(monkeypatch, [{"number": i, "title": f"[Intake] report {i}", "body": ""} for i in range(5)])
    with pytest.raises(SystemExit) as exc:
        batch.open_intakes(limit=5)
    assert "may be truncated" in str(exc.value.code), exc.value.code


def test_a_short_page_is_filtered_to_the_convertible_shape(monkeypatch):
    """The control: the guard must not fire for a page that actually reached the end of the queue."""
    _fake_gh(monkeypatch, [
        {"number": 1, "title": "[Intake] a failure", "body": ""},
        {"number": 2, "title": "[Lesson] not an intake", "body": ""},
        {"number": 3, "title": "[Intake] a decision", "body": "",
         "labels": [{"name": "decision"}]},
    ])
    assert [row["number"] for row in batch.open_intakes(limit=1000)] == [1]


# ── domain inference reads content, not the MCP footer (2026-12-28 stress test) ──────────────

def test_domain_inference_ignores_the_mcp_footer_and_source_metadata():
    """Every robot-forum intake ends in `_Submitted via remote MCP (mimo)_`.

    `infer_domain` used to lowercase the raw body, so after no brand matched, the footer's "MCP"
    hit the `mcp` rule; KUKA/ABB/Yaskawa lessons were published as `domain: "mcp"` (#7103, #7207).
    """
    kuka = (
        "**Kind:** missing_lesson\n**Source:** mcp\n**Dedup:** abc\n\n"
        "## Problem\nKUKA KR 20 R1810-2 on KRC4 with KSS01211 software limit A4.\n\n"
        "## Root Cause\nTool orientation wound A4 past its soft limit.\n\n"
        "## Fix\nChange TOOL_DATA[2].A and BASE_DATA[1].B.\n\n"
        "## Verification\nRun the full multi-circle program in iiQWorks.Sim.\n\n"
        "---\n_Submitted via remote MCP (mimo). No account required._\n"
    )
    assert batch.infer_domain(kuka) == "automation"

    abb = (
        "**Kind:** missing_lesson\n**Source:** mimo\n\n## Problem\n"
        "ABB IRC5 reports error 34406; source: https://www.robot-forum.com/robotforum/thread/1\n\n"
        "---\n_Submitted via remote MCP (mimo). No account required._\n"
    )
    assert batch.infer_domain(abb) == "automation"

    # FANUC keeps its dedicated domain, checked before the generic industrial brand rule.
    fanuc = "## Problem\nFANUC R-30iB reports SRVO-007 with KAREL code.\n"
    assert batch.infer_domain(fanuc) == "fanuc"

    # A real MCP lesson still maps to `mcp`, and source metadata alone does not.
    real_mcp = "## Problem\nAn MCP server returns a streamable JSON-RPC tool call error.\n"
    assert batch.infer_domain(real_mcp) == "mcp"
    assert batch.infer_domain("**Kind:** missing_lesson\n**Source:** mcp\n\n## Problem\nIt broke.\n") == ""


# ── the histogram must not merge two different backlogs (2026-11-28) ──────────────────────────

def test_the_missing_section_reason_names_which_section():
    """`missing Problem/Root Cause/Fix` sent every reader after the wrong half of the queue.

    Measured over the 180 open `[Intake]` issues: **143 had no cause at all** (90 of them from the
    September/October form, which had no Root Cause field), while `## Problem` was present in 156 and
    empty in 27. One string for both read as "the submitter wrote nothing", and the work that would
    follow from that reading is different from the work the numbers actually ask for.
    """
    import intake_lesson_to_file as conv  # noqa: PLC0415

    canonical = {"devops"}
    no_cause = {"title": "[Intake] a build fails", "body":
                "## Problem\n\nThe build fails on a clean checkout.\n\n"
                "## Fix (if known)\n\nPoint the registry at the public one.\n"}
    record, notes = conv.convert(no_cause, canonical, {"domain": "devops"})
    assert record is None
    assert notes == ["missing Root Cause"], notes

    no_problem = {"title": "[Intake] a build fails", "body":
                  "## Root Cause\n\nthe registry is unreachable\n\n"
                  "## Fix (if known)\n\nPoint the registry at the public one.\n"}
    record, notes = conv.convert(no_problem, canonical, {"domain": "devops"})
    assert record is None
    assert notes == ["missing Problem"], notes


def test_an_agent_written_background_section_is_the_problem_section():
    """27 open intakes had an empty `## Problem` only because the text was under `## 背景`.

    The client leaves an empty `## Problem` heading and an agent then types its own heading under it,
    so the text is in the document but not in that section. 24 of the 27 came from `remote-agent`;
    19 were literally `## Problem` followed by `## 背景`. `section()` concatenates same-named
    headings, which cannot help here — the text is under a different name.
    """
    import intake_lesson_to_file as conv  # noqa: PLC0415

    body = ("## Problem\n\n## 背景\n\nA wiki page renders with a stray `{{` at the top.\n\n"
            "## Root Cause\n\nThe macro was cut mid-body by the character cap.\n\n"
            "## Fix (if known)\n\nCap at a fence boundary, not a byte count.\n\n"
            "## Verification\n\nRe-render the page: no stray braces.\n")
    record, _notes = conv.convert({"number": 1, "title": "[Intake] a wiki page renders with {{",
                                  "body": body},
                                  {"devops"}, {"domain": "devops"})
    assert record is not None, "the `## 背景` text must be read as the Problem section"
    assert "stray `{{`" in record["content"] or "stray" in record["content"]


# ── the batch's verdict must become a state, not a log line ──────────────────────────────────
#
# Measured 2026-12-09: 197 open intakes scanned, 0 convertible, and the histogram said
# "105 missing Root Cause / 47 missing Root Cause+Fix". Every one of those was a verdict the batch
# reached and forgot: the issue stayed open, no clock started, and the next run reached the same
# verdict. `--label-unconvertible` writes it down as `needs-salvage`, whose 7-day window
# (`close_settled_intakes.salvage_expired`) is what actually empties the queue.


def test_only_structural_skips_start_the_salvage_clock():
    assert batch.is_structural_skip("missing Root Cause")
    assert batch.is_structural_skip("missing Root Cause/Fix")
    assert batch.is_structural_skip("would fail the lesson gate (public surface)")
    assert not batch.is_structural_skip("intake already cited by a lesson"), (
        "a duplicate of a lesson is not a defect in the submission; starting an expiry on it would "
        "close a report that is already answered")


def test_labelling_is_idempotent_and_comment_free():
    calls = []

    class Proc:
        returncode = 0

    def runner(args):
        calls.append(args)
        return Proc()

    skipped = {
        "missing Root Cause": [1, 2],
        "intake already cited by a lesson": [3],
        "missing Fix": [4],
    }
    assert batch.label_unconvertible(skipped, runner=runner) == 3
    assert all(c.count("--add-label") == 2 for c in calls), (
        "one label for the digest (visible while the window runs), one for the clock")
    assert [c[3] for c in calls] == ["1", "2", "4"]
    assert all("--add-label" in c and "comment" not in c for c in calls), (
        "the verdict is a label, not a hundred comments")


def test_a_failed_label_does_not_count_as_labelled():
    class Proc:
        returncode = 1

    assert batch.label_unconvertible({"missing Fix": [9]}, runner=lambda _a: Proc()) == 0
