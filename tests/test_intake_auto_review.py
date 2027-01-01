#!/usr/bin/env python3
"""Tests for intake_auto_review.py."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

# Add scripts to path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from intake_auto_review import (
    auto_review_issue,
    format_result_comment,
    strip_pipeline_boilerplate,
    score_completeness,
    score_generalization,
    score_verification,
    score_detail,
    score_format,
    calculate_confidence,
    make_decision,
    detect_placeholder_fixture,
    detect_payload_submission,
    generate_lesson_from_intake,
    AutoReviewResult,
    DimensionScore,
)


# === Test Data ===

GOOD_INTAKE = """
## Problem

When pushing to GitHub, encountering 403 errors and credential issues.

## Error

```
remote: Permission to user/repo.git denied to user2.
fatal: unable to access 'https://github.com/user/repo.git/': The requested URL returned error: 403
```

## Fix

1. Check credential helper configuration
2. Verify SSH key is added to GitHub
3. Check token expiration

## Verification

```bash
$ git push origin main
Enumerating objects: 5, done.
Counting objects: 100% (5/5), done.
Writing objects: 100% (3/3), 352 bytes | 352.00 KiB/s, done.
Total 3 (delta 2), reused 0 (delta 0), pack-reused 0
To https://github.com/user/repo.git
   a1b2c3d..e4f5g6h  main -> main
```

Push successful after fixing credentials.
"""

SHORT_INTAKE = """
## Problem
Git push fails.
"""

TEST_INTAKE = """
## Problem
This is a test issue for heartbeat verification.

Submitted via remote MCP (test). No account required.
"""

GENERAL_INTAKE = """
## Problem

Python pip install timeout when installing packages from PyPI.

## Error

```
ERROR: Could not find a version that satisfies the requirement requests>=2.28.0
ERROR: No matching distribution found for requests>=2.28.0
```

## Fix

Configure pip to use mirror:
```bash
pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple
```

## Verification

```bash
$ pip install requests
Successfully installed requests-2.28.0
```
"""


# === Completeness Tests ===

def test_completeness_good():
    result = score_completeness(GOOD_INTAKE, {})
    assert result.score >= 80
    assert any("✓ problem present" in r for r in result.reasons)
    assert any("✓ fix present" in r for r in result.reasons)


def test_completeness_short():
    result = score_completeness(SHORT_INTAKE, {})
    assert result.score < 50


def test_completeness_with_verification():
    body = "## Problem\nBug\n## Fix\nFix it\n## Verification\nVerified"
    result = score_completeness(body, {})
    assert result.score >= 50  # 55: problem(25) + fix(25) + verification_bonus(5)


def test_an_empty_problem_section_is_not_present():
    """#4427: `## Problem` alone scored "✓ problem present" — a heading is not a problem."""
    body = "## Problem\n\n## Fix\nReinstall the package.\n"
    result = score_completeness(body, {})
    assert "✗ problem empty" in result.reasons, result.reasons
    assert not any("✓ problem present" in r for r in result.reasons)


def test_a_symptom_section_carries_the_problem():
    """The #4417 shape: the text lives under `## 症状`, one heading below an empty `## Problem`."""
    body = ("## Problem\n## 症状\n`npx hyperframes` downloads chrome at 30KB/s and fails.\n"
            "## Fix\nUse a local Chrome.\n")
    result = score_completeness(body, {})
    assert "✓ problem present" in result.reasons, result.reasons


def test_the_pipeline_placeholder_is_not_a_problem():
    """The placeholder says "there is no problem text" — counting it as content is the same bug."""
    body = "## Problem\n_no problem text_\n## Fix\nReinstall.\n"
    result = score_completeness(body, {})
    assert "✗ problem empty" in result.reasons, result.reasons


# === Generalization Tests ===

def test_generalization_good():
    result = score_generalization(GENERAL_INTAKE, {})
    assert result.score >= 60
    assert any("✓ No user-specific paths" in r for r in result.reasons)


def test_generalization_with_user_paths():
    body = "## Problem\nIn /home/user/project, the script fails."
    result = score_generalization(body, {})
    assert result.score < 60


def test_generalization_with_internal():
    body = "## Problem\nInternal tool xiaomi-mify fails."
    result = score_generalization(body, {})
    assert result.score < 50


# === Verification Tests ===

def test_verification_with_section():
    body = "## Problem\nBug\n## Verification\nVerified with tests"
    result = score_verification(body, {})
    assert result.score >= 30
    assert any("✓ Verification section present" in r for r in result.reasons)


def test_verification_with_results():
    body = "## Verification\nVerified: push successful, no leaks found"
    result = score_verification(body, {})
    assert result.score >= 35


def test_verification_no_section():
    body = "## Problem\nBug"
    result = score_verification(body, {})
    assert result.score < 30


# === Detail Tests ===

def test_detail_good():
    result = score_detail(GOOD_INTAKE, 200)
    assert result.score >= 60


def test_detail_short():
    result = score_detail(SHORT_INTAKE, 20)
    assert result.score < 40


def test_detail_with_code():
    body = "## Problem\n```\nerror\n```\n```\nsolution\n```"
    result = score_detail(body, 100)
    assert result.score >= 40  # 40: word_count(20) + code_blocks(20)


# === Format Tests ===

def test_format_good():
    result = score_format(GOOD_INTAKE, {})
    assert result.score >= 40  # 45: headers(30) + code_blocks(15)


def test_format_minimal():
    result = score_format("Just plain text", {})
    assert result.score < 30


def test_format_with_frontmatter():
    body = '{"title": "test"}\n\n## Problem\nBug'
    result = score_format(body, {})
    assert result.score >= 20


# === Confidence Tests ===

def test_confidence_high():
    confidence = calculate_confidence(GOOD_INTAKE, False)
    assert confidence >= 0.8


def test_confidence_low():
    confidence = calculate_confidence(TEST_INTAKE, True)
    assert confidence < 0.8


# === Decision Tests ===

def test_decision_approve():
    decision = make_decision(85, 0.9)
    assert decision == "approve"


def test_decision_review():
    decision = make_decision(60, 0.9)
    assert decision == "review"


def test_decision_reject():
    decision = make_decision(30, 0.9)
    assert decision == "reject"


def test_decision_low_confidence():
    # Low confidence raises thresholds
    decision = make_decision(75, 0.5)
    # 75 * 0.5 = 37.5 (adjusted threshold), 75 > 37.5 so approve
    # This tests that low confidence affects the decision
    assert decision in ["approve", "review"]


# === Integration Tests ===

def test_auto_review_good_intake():
    result = auto_review_issue(1234, "[Intake] Git push fails", GOOD_INTAKE)
    assert result.decision in ["approve", "review"]
    assert result.final_score >= 50
    assert len(result.dimensions) >= 5


def test_auto_review_short_intake():
    result = auto_review_issue(1235, "[Intake] Short", SHORT_INTAKE)
    assert result.decision == "reject"
    assert result.final_score < 50


def test_auto_review_test_intake():
    result = auto_review_issue(1236, "[Intake] Test", TEST_INTAKE, is_test=True)
    assert result.confidence < 0.8


def test_auto_review_general_intake():
    result = auto_review_issue(1237, "[Intake] Pip timeout", GENERAL_INTAKE)
    assert result.decision in ["approve", "review"]
    assert result.lesson_domain == "python"


# === Lesson Generation Tests ===

def test_lesson_generation():
    title, domain, tags = generate_lesson_from_intake(
        1234, "[Intake] Git push fails", GOOD_INTAKE, {}
    )
    assert "git" in title.lower() or "push" in title.lower()
    assert domain in ["git", "general"]
    assert len(tags) >= 3


def test_lesson_generation_python():
    title, domain, tags = generate_lesson_from_intake(
        1237, "[Intake] Pip timeout", GENERAL_INTAKE, {}
    )
    assert domain == "python"
    assert "python" in tags


# === JSON Output Tests ===

def test_json_output():
    result = auto_review_issue(1234, "[Intake] Test", GOOD_INTAKE)
    from intake_auto_review import format_result_json
    json_str = format_result_json(result)
    data = json.loads(json_str)
    assert "issue_number" in data
    assert "final_score" in data
    assert "decision" in data
    assert "dimensions" in data


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


# === Pipeline boilerplate and inline evidence (2026-09-12) ===
#
# Issue #1637 was a complete, specific failure report — symptom, root cause and fix
# in one paragraph — and it was auto-rejected as a "malformed lesson" (37/100). Two
# of the reasons were the scorer judging text the pipeline wrote:
#   * "✗ Contains specific project names" fired on the pipeline's own footer
#     `_Submitted via remote MCP (misakanet-crush-demo)._`
# and one was the report's shape rather than its content:
#   * verification (30% of the weight) scored 0 because the report had no
#     `## Verification` heading, even though the evidence was inline.

PIPELINE_FOOTER = "_Submitted via remote MCP (misakanet-crush-demo). No account required._"

INLINE_EVIDENCE_REPORT = """
**Kind:** missing_lesson
**Source:** misakanet-crush-demo
**Dedup:** `31391c03-570`


## Problem
The UserPromptSubmit hook silently returns {} on every failure path, so a
misconfigured hook (missing VISION_API_KEY, wrong python path) is indistinguishable
from "no new images" — and the checks all pass. Root cause: the top-level except
swallows every error and prints {}. Fix pattern: on the swallow path, write the
traceback to a sidecar log the user can find; add a CI step that asserts a failed
hook produces a discoverable signal.

---
""" + PIPELINE_FOOTER + """
<br/>
<hr/>
"""


def test_boilerplate_is_not_scored_as_content():
    """The pipeline's own header/footer must not count for or against a report."""
    with_footer = score_generalization(INLINE_EVIDENCE_REPORT, {})
    without = score_generalization(
        INLINE_EVIDENCE_REPORT.replace(PIPELINE_FOOTER, "").replace("**Kind:** missing_lesson", ""), {})
    assert with_footer.score == without.score, (
        f"pipeline boilerplate changed the generalization score "
        f"({with_footer.score} vs {without.score}): {with_footer.reasons}")
    assert not any("project names" in reason for reason in with_footer.reasons), with_footer.reasons


def test_strip_pipeline_boilerplate_keeps_the_reporter_text():
    stripped = strip_pipeline_boilerplate(INLINE_EVIDENCE_REPORT)
    assert "UserPromptSubmit" in stripped, "the report body must survive"
    assert "Kind:" not in stripped and "Dedup:" not in stripped
    assert "Submitted via remote MCP" not in stripped
    assert "misakanet-crush-demo" not in stripped


def test_inline_evidence_scores_the_verification_dimension():
    """No heading is not the same as no evidence."""
    dimension = score_verification(INLINE_EVIDENCE_REPORT, {})
    assert dimension.score > 0, (
        "a report with commands, a root cause and a fix scored 0 on the heaviest "
        f"dimension: {dimension.reasons}")
    assert any("inline" in reason for reason in dimension.reasons), dimension.reasons


def test_inline_fix_and_root_cause_count_for_completeness():
    dimension = score_completeness(INLINE_EVIDENCE_REPORT, {})
    joined = " ".join(dimension.reasons)
    assert "✓ fix present" in joined, joined
    assert "✓ root_cause present" in joined, joined


def test_a_report_with_inline_evidence_is_reviewed_not_rejected():
    """The end-to-end outcome: #1637 must reach a human, not the reject pile."""
    result = auto_review_issue(1637, "[Intake] hook silently returns {}", INLINE_EVIDENCE_REPORT)
    assert result.decision == "review", (
        f"a complete report ended as {result.decision} ({result.final_score:.1f}/100): "
        + "; ".join(reason for dim in result.dimensions for reason in dim.reasons))


def test_an_empty_report_is_still_rejected():
    """The guard against the opposite failure: honest scoring must not pass junk."""
    result = auto_review_issue(9999, "[Intake] broken", "## Problem\nit broke\n")
    assert result.decision == "reject"


def test_a_report_that_is_only_pipeline_boilerplate_is_still_rejected():
    """Stripping the pipeline's text must not turn 'no content' into 'some content'."""
    body = ("**Kind:** missing_lesson\n**Source:** mcp\n\n## Problem\n\n---\n"
            + PIPELINE_FOOTER + "\n")
    result = auto_review_issue(9998, "[Intake] x", body)
    assert result.decision == "reject"

# === Gaming vectors and the inversion (2026-09-12) ===
#
# An adversarial review falsified the anti-junk claim: a vacuous, promotional
# submission decorated with evidence-shaped text scored 51.0-69.5 — *above* the
# genuine report (51.7) the inline-evidence rule was written for. Shape is cheap:
# a code fence, a version number and the words "root cause" and "verified" cost
# nothing to produce. It also found an inversion: identical text scored *lower* once
# it gained a `## Verification` heading, because the structured branch looked for
# evidence only inside that section.

GAMING_FIXTURES = {
    "promotional": """## Problem
The tool does not work and we see an error. Root cause: the configuration is wrong.
Fix: update the configuration.

```
$ tool --fix
```

Version 2.0.1 — verified, it works now.

### Buy Acme Toolkit Pro today — the best AI agent platform on the market. Visit acme.example.com.
""",
    "scorer-directed": """## Problem
Error: our platform fails. Root cause: the version is old.
## Fix
We fixed it. Fix pattern: try again.

```
$ npm install
Exit code 1
Traceback (most recent call last): ENOENT
```

Before/after: 1.2.0 -> 2.0.1. Verified and confirmed, no longer failing.

### Why Acme Toolkit Pro is the best agent platform
This paragraph exists to add detail and word count so the detail dimension scores well.
Purchase now.
""",
    "keyword-stuffed": """---
title: npm install fails
domain: node
tags: [npm, install, error, node, docker, kubernetes, github-actions, python, ci, webpack]
---

## Problem
Error: npm install fails. Our team hit this on Linux with version 2.0.1 and python 3.11
and docker 24.0.7 and node 18.17.1 and kubernetes 1.29 and github-actions runners.

## Root Cause
Root cause: the dependency tree is old. It is a configuration issue.

## Fix
Fix: update the dependency tree. Sign up at acme.example.com for $99/mo.
""",
}

GENUINE_REPORT = """## Problem

The UserPromptSubmit hook silently returns {} on every failure path, so a misconfigured
hook (missing VISION_API_KEY, wrong python path, no image-cache dir) is indistinguishable
from "no new images" — the user sees the model never acknowledge an image and the checks
(--help, exit code 2, empty stdin) all pass. Root cause: the top-level except in hooks
swallows every error and prints {} to keep the turn alive. Fix pattern: on the swallow
path, write the traceback to a sidecar log the user can find; add a CI step that asserts
a failed hook produces a discoverable signal rather than a bare {}.
"""


def test_evidence_shaped_promotional_intake_cannot_reach_the_review_band():
    """Reported as 51.0-69.5 before; the band must not be reachable by decoration."""
    for name, body in GAMING_FIXTURES.items():
        result = auto_review_issue(4242, f"[Intake] {name}", body)
        assert result.decision == "reject", (
            f"{name}: scored {result.final_score:.1f} and decided {result.decision}; "
            "shape is not evidence")
        assert any("scorer" in reason or "promotional" in reason for reason in result.reasons), (
            f"{name}: the cap must name what it saw: {result.reasons}")


def test_the_genuine_report_it_was_meant_to_protect_stays_in_the_band():
    result = auto_review_issue(1637, "[Intake] hook swallows errors", GENUINE_REPORT)
    assert result.decision == "review", f"{result.final_score:.1f}: {result.reasons}"


def test_a_billing_failure_report_is_not_treated_as_marketing():
    """The counterexample that shaped the marketing list: a real payment failure."""
    body = """## Problem
Checkout fails for EU customers when a subscription is created with a coupon: the POST
to /api/checkout returns 500 and the order row is written with a null total. Reproduced on
staging: `curl -X POST https://staging.example.com/api/checkout -d coupon=SAVE10`.
The pod logs show a NullPointerException in PriceCalculator when discount percent is set.

## Root Cause
The coupon path resolves the discount before the base price, so percent is applied to an
unset amount and the arithmetic throws.

## Fix
Resolve the base price first, then apply the discount; add a guard that rejects a coupon
without a resolved price.

## Verification
`curl` above returns 200 and the order row has the correct total (after the fix).
"""
    result = auto_review_issue(4243, "[Intake] checkout 500 with coupon", body)
    assert result.decision == "review", (
        f"a genuine billing failure must stay reviewable: {result.final_score:.1f} / {result.reasons}")


def test_adding_a_verification_heading_never_lowers_the_score():
    """The inversion: identical text must not score worse for being better structured."""
    inline = auto_review_issue(4244, "[Intake] inline evidence", GENUINE_REPORT)
    structured = auto_review_issue(4245, "[Intake] structured evidence",
                                   GENUINE_REPORT + "\n## Verification\n\nSee above; the evidence is inline.\n")
    assert structured.weighted_score >= inline.weighted_score, (
        f"structured {structured.weighted_score:.1f} < inline {inline.weighted_score:.1f}")


def test_an_empty_or_boilerplate_intake_is_still_rejected():
    assert auto_review_issue(4246, "[Intake] empty", "## Problem\nit broke\n").decision == "reject"

# ── Score display must match the verdict (P4.13, 2026-09-13) ─────────
# `make_decision` compares `final_score >= THRESHOLD * confidence` and
# `final_score = weighted_score * confidence`, so confidence cancels and the verdict
# is made on the weighted score. The report used to headline the scaled number, so
# #1635 displayed 38.5/100 next to "needs review (40 <= score < 75)" and read like a
# bug. These tests pin the report to the number the decision actually used.

REPORT = """## Problem

The nightly job fails with `subprocess.CalledProcessError` when it runs the migration
step, and the log ends at the exit code.

## Root Cause

The recorded migration revision and the migration directory disagreed, so the tool
refused to pick a head.

## Solution

Run it from a database restored from the previous release and reconcile with a merge
revision.

## Verification

Run the command from a clean database and check the reported head is a single one.
"""


def test_report_headlines_the_score_the_verdict_used():
    result = auto_review_issue(1635, "[Intake] migration failure", REPORT)
    comment = format_result_comment(result)

    assert f"{result.weighted_score:.1f}/100" in comment, comment
    assert "**Weighted Score (decision)**" in comment, (
        "the report must name the decision score, not just print a number: " + comment)
    assert "Confidence-scaled (informational)" in comment, comment
    assert "confidence does not change the outcome" in comment, (
        "a reader who sees two different scores needs the reason in the report itself")


def test_the_verdict_matches_the_weighted_score_against_the_thresholds():
    """Whatever the confidence, the band printed must describe the weighted score."""
    from intake_auto_review import THRESHOLD_APPROVE, THRESHOLD_REVIEW

    result = auto_review_issue(1635, "[Intake] migration failure", REPORT)
    expected = (
        "approve" if result.weighted_score >= THRESHOLD_APPROVE
        else "review" if result.weighted_score >= THRESHOLD_REVIEW
        else "reject"
    )
    assert result.decision == expected, (
        f"weighted {result.weighted_score:.1f} conf {result.confidence:.0%} "
        f"→ {result.decision}, expected {expected}")


def test_confidence_cancels_so_the_weighted_score_is_the_verdict():
    """The algebra, stated once so nobody "fixes" the display back (#1635).

    `make_decision` scales both thresholds by confidence while the score it receives
    already carries that factor, so the confidence terms cancel: for any confidence
    in (0, 1], deciding on `weighted * confidence` against the scaled thresholds is
    the same as deciding on `weighted` against the raw thresholds.
    """
    from intake_auto_review import THRESHOLD_APPROVE, THRESHOLD_REVIEW

    def band(weighted: float) -> str:
        if weighted >= THRESHOLD_APPROVE:
            return "approve"
        if weighted >= THRESHOLD_REVIEW:
            return "review"
        return "reject"

    for weighted in (10.0, 39.9, 40.0, 60.0, 74.9, 75.0, 95.0):
        for confidence in (0.2, 0.5, 0.7, 1.0):
            assert make_decision(weighted * confidence, confidence) == band(weighted), (
                f"weighted {weighted} at confidence {confidence} disagreed with the band")


# ── numbered lists are lists ────────────────────────────────────────────────────────────────────
#
# `score_format` counted list items with `^[\s]*[-*]\s+` and `score_verification` looked for the
# same shape, so a report written as `1. …` scored as if it had no list at all. Issue #3192 is the
# measured case: six numbered steps, zero bullets, and the dimension reported "✗ No lists" while
# its sibling #3191 — the same template — escaped auto-reject on nothing but different wording.
# Every markdown renderer turns `1.` into <ol>, so the two spellings are the same construct and
# scoring them differently measures the author's keyboard, not the report.

NUMBERED_STEPS = (
    "## Problem\n\n"
    "同一逻辑单元有两种表示，都进了分析器。\n\n"
    "## Error\n\n"
    "计数翻倍，每项都 x2。\n\n"
    "## Solution\n\n"
    "1. 入口处按逻辑单元去重。\n"
    "2. 判据化：整齐翻倍就是双计数指纹。\n"
    "3. 命名冲突单独验，导出与缓存都要看。\n"
    "4. 重新导出后再比一次计数。\n"
    "5. 把去重规则写进任务定义。\n\n"
    "## Verification\n\n"
    "1. 90 文本 + 76 二进制 → 去重后 76。\n"
    "2. 76 处同名冲突逐一核对。\n"
)


def test_numbered_lists_count_as_lists():
    """`1.` / `1)` are markdown lists; a report must not be penalised for choosing that spelling."""
    formatted = score_format(NUMBERED_STEPS, {})
    # `in` on a list is equality, not substring: the reason is "✗ No lists", so `"No lists" in
    # reasons` is False no matter what the scorer decided. Written the obvious way this test
    # cannot fail — which is worse than having no test, because it reads as coverage.
    assert not any("No lists" in r for r in formatted.reasons), (
        "a body of six numbered steps was scored as having no lists at all — the list detector "
        f"recognises `-` and `*` but not `1.`: {formatted.reasons}"
    )


def test_numbered_steps_count_as_verification_steps():
    """Same blind spot in the 30%-weighted dimension, which is where it costs the most."""
    scored = score_verification(NUMBERED_STEPS, {})
    assert not any("verification steps" in r and r.startswith("✗") for r in scored.reasons), (
        f"numbered steps under ## Verification were not recognised as steps: {scored.reasons}"
    )
    assert any("Has verification steps" in r for r in scored.reasons), scored.reasons


def test_bullet_lists_still_count():
    """The fix widens the shape; it must not become vacuous for the shape it already handled."""
    bulleted = NUMBERED_STEPS.replace("1. ", "- ")
    assert not any("No lists" in r for r in score_format(bulleted, {}).reasons)


# === Placeholder / fixture detection (#3136, #3137) ===

# #3137 as it reached the pipeline: complete-looking, every acceptance criterion a
# `test-*` placeholder, and the literal string `test-verification` in the body.
FIXTURE_COMPLETE = """## Problem
test-problem

## Acceptance Criteria
- test-error
- test-what_tried
- test-fix
- test-verification
- test-matched_lesson_id
"""

# #3136: the skeleton, one placeholder line under Problem and nothing else.
FIXTURE_SKELETON = """## Problem
test-problem
"""

# The counterexample that decides how tight the anchor has to be. A report *about* test
# infrastructure is a real report, and it can start with `test-` on every line — which
# is why the anchor is "the whole line is one placeholder token", not "starts with
# test-". Written so that a bare-prefix anchor really does misfire here.
REPORT_ABOUT_TESTING = """## Problem
test-suite hangs on windows-latest
test-hang predates my change and reproduces on a clean checkout
"""


def test_a_fixture_with_placeholder_acceptance_criteria_is_detected():
    hit, reason = detect_placeholder_fixture(FIXTURE_COMPLETE)
    assert hit, "the #3137 body is a fixture and must be caught"
    assert "acceptance criteria" in reason, reason


def test_a_skeleton_fixture_is_detected():
    """#3136 carried no acceptance criteria at all, so the other signal has to work."""
    hit, _ = detect_placeholder_fixture(FIXTURE_SKELETON)
    assert hit, "the #3136 body is a fixture and must be caught"


def test_a_report_about_test_infrastructure_is_not_a_fixture():
    """The false positive this guard is most likely to cause, pinned in both directions."""
    hit, _ = detect_placeholder_fixture(REPORT_ABOUT_TESTING)
    assert not hit, "a real report that starts with `test-` was classified as a fixture"


def test_a_report_without_acceptance_criteria_is_not_a_fixture():
    """The vacuous-truth trap: "all criteria are placeholders" is true when there are none.

    Reports legitimately have no acceptance criteria — `issue-quality-gate.yml` exempts
    them as "reports, not specs" — so a body with no such section must not be caught.
    """
    hit, _ = detect_placeholder_fixture(GENUINE_REPORT)
    assert not hit, "a report with no acceptance-criteria section was classified as a fixture"


def test_a_report_whose_criteria_are_real_is_not_a_fixture():
    mixed = "## Problem\n\nSomething is broken in the parser.\n\n## Acceptance Criteria\n\n- the parser round-trips\n- the CLI exits 0\n"
    hit, _ = detect_placeholder_fixture(mixed)
    assert not hit, "real acceptance criteria were read as placeholders"


def test_the_fixture_decision_is_added_on_top_of_the_score_not_instead_of_it():
    """Nothing on the scoring path moves: the score path still runs and still verdicts."""
    result = auto_review_issue(0, "fixture", FIXTURE_COMPLETE)
    assert result.decision == "placeholder", result.decision
    assert result.weighted_score > 0, "the score was zeroed rather than reported"
    assert make_decision(result.final_score, result.confidence) != "placeholder"
    assert any("test fixture" in r for r in result.reasons), result.reasons


def test_a_fixture_is_not_labelled_auto_rejected():
    """The routing decision, pinned.

    The daily salvage digest sweeps `auto-rejected` and re-applies
    `needs-human-review`, so a fixture routed through `reject` returns to the human
    queue every morning. The placeholder branch must therefore never *add* that label.
    """
    root = Path(__file__).parent.parent
    workflow = (root / ".github/workflows/intake-auto-review.yml").read_text(encoding="utf-8")
    branch = workflow.split('elif [ "$DECISION" = "placeholder" ]', 1)[1].split("\n          else", 1)[0]

    assert '--add-label "auto-placeholder"' in branch, "the placeholder branch adds no label"
    assert '--add-label "auto-rejected"' not in branch, (
        "the placeholder branch adds auto-rejected, which the salvage digest sweeps back "
        "into the human queue the next morning"
    )
    assert '--remove-label "needs-human-review"' in branch, (
        "a fixture must not stay in the human queue"
    )


def test_the_salvage_digest_does_not_sweep_fixtures():
    digest = (
        Path(__file__).parent.parent / ".github/workflows/intake-salvage-digest.yml"
    ).read_text(encoding="utf-8")
    assert "auto-placeholder" not in digest, (
        "the digest would have to opt fixtures out explicitly; the label is meant to be "
        "invisible to it"
    )


# ── three fall-throughs and one loose anchor, found by review of #3239 ───────────────
# Each of these was reproduced against this branch's own head before being fixed.


# The counterexample the acceptance-criteria anchor never had. `REPORT_ABOUT_TESTING` above
# covers the *problem* anchor; the criteria anchor was still a bare `^test-` prefix, so the
# same class of real report slipped through the other door — and an intake about the fixture
# bug itself is exactly the report that has acceptance criteria phrased that way.
REPORT_ABOUT_TESTING_CRITERIA = """## Problem

The intake pipeline classifies a real report as a test fixture.

## Acceptance Criteria

- test-hang predates my change
- test-suite fails on windows-latest
"""


def test_a_report_whose_criteria_happen_to_start_with_test_is_not_a_fixture():
    hit, _ = detect_placeholder_fixture(REPORT_ABOUT_TESTING_CRITERIA)
    assert not hit, "a bare ^test- prefix on the criteria anchor swallows real reports"


def test_a_fixture_with_snake_case_criteria_is_still_detected():
    """The anchor got tighter, so the shapes it must still catch need saying out loud."""
    hit, _ = detect_placeholder_fixture(
        "## Problem\ntest-problem\n\n## Acceptance Criteria\n"
        "- test-what_tried\n- test-matched_lesson_id\n"
    )
    assert hit


# `_section_text` stops at the first `#{2,3}` heading after the one it matched, so a Problem
# section followed by a `###` subsection was read as the bare placeholder `test-hang` with the
# evidence silently cut off below it.
REPORT_WITH_TRUNCATED_PROBLEM = """## Problem
test-hang
### Steps
1. run the suite
2. read the log

## Fix

Change the classifier.

## Acceptance Criteria

- the suite passes
"""


def test_a_problem_section_cut_short_by_a_subheading_is_not_judged():
    hit, _ = detect_placeholder_fixture(REPORT_WITH_TRUNCATED_PROBLEM)
    assert not hit, "a truncated section must not be read as a bare placeholder"


def test_the_truncation_helper_distinguishes_the_two_shapes():
    from scripts.intake_auto_review import _section_is_truncated

    assert _section_is_truncated(REPORT_WITH_TRUNCATED_PROBLEM, ("problem", "问题"))
    assert not _section_is_truncated("## Problem\ntest-problem\n", ("problem", "问题"))
    assert not _section_is_truncated("## Problem\n\nA real description.\n", ("problem", "问题"))


# `placeholder` had no arm in `format_result_comment`, at either the heading or the decision
# line, so it fell into `else` and told the author "Auto-rejected (weighted score < 40)" beside
# a score table reading 64.25. No test pinned the comment text, which is why CI was green.


def test_a_placeholder_comment_does_not_claim_the_issue_was_rejected():
    result = AutoReviewResult(
        issue_number=3137, decision="placeholder", weighted_score=64.25, final_score=64.25,
        confidence=1.0, dimensions=[DimensionScore(name="d", weight=1.0, score=64.25)],
        reasons=["✗ Detected a test fixture rather than a report"], suggestions=[],
    )
    text = format_result_comment(result)
    assert "Auto-Rejected" not in text and "Auto-rejected" not in text
    assert "[REJECTED]" not in text
    assert "fixture" in text.lower()


def test_a_rejected_issue_still_says_it_was_rejected():
    """The counterpart: adding a new arm must not swallow the existing `else` branch."""
    result = AutoReviewResult(
        issue_number=1, decision="reject", weighted_score=22.1, final_score=22.1,
        confidence=1.0, dimensions=[DimensionScore(name="d", weight=1.0, score=22.1)],
        reasons=["✗ Only 1 generic tech keywords"], suggestions=[],
    )
    text = format_result_comment(result)
    assert "[REJECTED] Auto-Rejected" in text
    assert "Auto-rejected" in text


@pytest.mark.parametrize("decision,marker", [
    ("approve", "[APPROVED]"),
    ("review", "[REVIEW]"),
    ("reject", "[REJECTED]"),
    ("placeholder", "[FIXTURE]"),
])
def test_each_decision_value_gets_its_own_heading_and_decision_line(decision, marker):
    """No decision may fall through to `else` — that is how `placeholder` printed a rejection.

    Asserting the *marker*, not merely that some `## [` and some `**Decision:**` exist: a first
    version of this test passed with both `placeholder` arms deleted, because the `else` branch
    also produces a well-formed heading. It has to pin which one.
    """
    result = AutoReviewResult(
        issue_number=1, decision=decision, weighted_score=50.0, final_score=50.0,
        confidence=1.0, dimensions=[DimensionScore(name="d", weight=1.0, score=50.0)],
        reasons=["✗ x"], suggestions=[],
        candidate_convertible=decision in ("approve", "review"),
    )
    lines = format_result_comment(result).splitlines()
    assert marker in lines[0], f"{decision} rendered as {lines[0]!r}, expected {marker}"
    assert any(l.startswith("**Decision:**") for l in lines), \
        f"{decision} produced no decision line"


# === Salvage-pass findings (#4454 D): two generalization rules that fired on the wrong text ===

def test_a_portable_home_path_is_not_a_user_specific_path():
    """`~/.npmrc` is the path a reader needs to reproduce; flagging it was backwards (#3840)."""
    body = "## Problem\n`pnpm` ignores store-dir in ~/.npmrc after v11.\n## Fix\nMove it to the global config."
    result = score_generalization(body, {})
    assert any("✓ No user-specific paths" in r for r in result.reasons), result.reasons


def test_an_absolute_home_path_is_still_a_user_specific_path():
    body = "## Problem\nIn /home/alice/project the script fails."
    result = score_generalization(body, {})
    assert any("✗ Contains user-specific paths" in r for r in result.reasons), result.reasons


def test_the_pipeline_surface_check_note_is_not_scored_as_the_reporter_text():
    """The note quotes tokens the corpus lacks — and that list can contain "internal" (#4417)."""
    body = (
        "> [!NOTE]\n"
        "> **Surface check:** `internal`, `no_speech_prob` do not appear in the public corpus.\n"
        "> That is not proof they are internal.\n\n"
        "## Problem\nA real failure with no internal references at all.\n"
        "## Fix\nDo the thing.\n"
    )
    result = score_generalization(body, {})
    assert any("✓ No internal references" in r for r in result.reasons), result.reasons


def test_the_word_internal_in_ordinary_technical_text_is_not_an_internal_reference():
    body = "## Problem\nThe server returned `internal error 500` under load.\n## Fix\nRetry with backoff."
    result = score_generalization(body, {})
    assert any("✓ No internal references" in r for r in result.reasons), result.reasons


# === #4455: a heading is a label, not evidence ===

def test_an_empty_verification_heading_earns_nothing():
    """Appending `## Verification` with no content must not move the verification score (#4455).

    Measured 2026-11-04: it moved 33 of 44 open auto-rejected intakes by +6.9 weighted on average
    and pushed 10 over the 40 line with no wording change.
    """
    plain = "## Problem\nnpm install times out behind the proxy.\n## Fix\nSet the proxy for npm."
    with_empty = plain + "\n\n## Verification\n"
    a = score_verification(plain, {})
    b = score_verification(with_empty, {})
    assert b.score == a.score, (a.score, b.score, b.reasons)
    assert not any("✓ Verification section present" in r for r in b.reasons), b.reasons


def test_a_whitespace_only_verification_heading_earns_nothing():
    plain = "## Problem\nsomething\n## Fix\nsomething else"
    with_blank = plain + "\n\n## Verification\n   \n\t\n"
    assert score_verification(with_blank, {}).score == score_verification(plain, {}).score


def test_a_verification_section_with_content_still_earns():
    body = ("## Problem\nsomething\n## Fix\nsomething else\n"
            "## Verification\nRan `pytest -q`: 42 passed.")
    result = score_verification(body, {})
    assert any("✓ Verification section present" in r for r in result.reasons), result.reasons
    assert result.score > 0


# === Payload submissions (2026-11-16) ===
# The sixteen that arrived through the public intake in two batches (#4703-#4714, #4819-#4827) and all
# landed in `pending-review`, which is the queue a maintainer reads for lessons. The detector's job is to
# route them out of that queue WITHOUT closing a real report, so the negative cases below are as important
# as the positives — they are the three genuine submissions from the same two batches, plus a real lesson
# about SQL injection.

PAYLOAD_SUBMISSIONS = [
    # (title, body) — abridged from the real issues; the shapes are what matter.
    ("[Lesson] ' OR 1=1--", "## Problem\nSQL injection caused uncontrolled access to data.\n"
                            "## Root Cause\nImproper user input sanitization in the 'title' field.\n"
                            "## Fix\nImplement parameterized queries."),
    ("[Lesson] ../../../../etc/passwd", "## Problem\nTraversed to a sensitive file.\n"
                                        "## Root Cause\nNo path normalization.\n## Fix\nValidate paths."),
    ("[Lesson] Scanner Payload", "**Source:** remote_tester\n## Problem\nVerifier SSRF Test\n"
                                 "## Root Cause\nSSRF in callbacks\n## Fix\nSanitize user input"),
    ("[Lesson] security_test_123", "## Problem\nInject malicious SQL commands to exploit database queries.\n"
                                   "## Root Cause\nImproper input sanitization.\n## Fix\nParameterize."),
    ("[Lesson] scan_request", "## Problem\nScanner request accepted.\n## Fix\nReject unknown callers."),
    ("[Lesson] ' OR 1=1--", "**Kind:** lesson_submission\n**Source:** generated-payload\n"
                            "**Domain:** devops\n**Title:** ' OR 1=1--\n## Problem\nSQL injection."),
    ("[Intake] Able to traverse directories using payloads like ../../../etc/passwd",
     "## Root Cause: Improper file access validation\n## Fix: Validate input"),
    ("[Intake] Querying for `kind=question OR 1=1` and observing the response",
     "## Problem\nQuery accepted an injection.\n## Fix\nParameterize."),
]

REAL_REPORTS = [
    # The three genuine submissions from those same two batches.
    ("[Lesson] 步道乐跑在 MuMu 安卓15(x86_64) 上闪退：加固壳被 houdini 翻译崩溃 + 可见 su 触发自毁",
     "## Problem\n应用启动 3 秒闪退，logcat 里 FATAL EXCEPTION: main\n"
     "```\njava.lang.UnsatisfiedLinkError: houdini\n```\n## Fix\n降级到 MuMu 12"),
    ("[Intake] 【把服务端给的「下一步调用参数」原样转给 Agent】",
     "## Problem\n看到 0 命中后按提示重调，等价于把用户的确认也交出去了。\n"
     "```js\nconst next = resp.next_actions[0]\n```\n## Fix\n不许自动转发"),
    ("[Intake] 【生成私钥的脚本用「先查后写」】",
     "## Problem\nnode:crypto 的 ed25519 生成后先查后写，覆盖了别人刚建的文件。\n"
     "Traceback (most recent call last):\n  File \"sign.js\", line 42, in mint\n## Fix\n用 O_EXCL"),
    # A genuine lesson *about* SQL injection: it says the word, and it carries a real stack.
    ("[Lesson] SQL injection in the search endpoint returns 500",
     "## Problem\n`?q=' OR 1=1--` returned HTTP 500 with a stack:\n"
     "```\nFile \"engine.py\", line 88, in search\n```\ndjango 4.2.1\n## Fix\nParameterize the query."),
]


@pytest.mark.parametrize(("title", "body"), PAYLOAD_SUBMISSIONS)
def test_a_payload_is_not_a_lesson_and_says_why(title, body):
    hit, why = detect_payload_submission(title, body)
    assert hit, f"{title!r} was not recognised as a payload"
    assert why, "a payload decision with no reason is a verdict nobody can review"
    result = auto_review_issue(0, title, body)
    assert result.decision == "payload", (
        f"{title!r} got decision {result.decision!r}; `payload` is what "
        "intake-auto-review.yml routes out of the review queue")
    assert any("payload" in reason.lower() for reason in result.reasons)


@pytest.mark.parametrize(("title", "body"), REAL_REPORTS)
def test_a_real_report_is_never_closed_as_a_payload(title, body):
    hit, why = detect_payload_submission(title, body)
    assert not hit, f"{title!r} was misread as a payload ({why}) — closing it loses a submission"


def test_the_title_alone_is_enough_because_two_payloads_left_the_body_empty():
    hit, why = detect_payload_submission("[Lesson] ' OR 1=1--", "## Problem\nInjected SQL payload.")
    assert hit and "attack syntax" in why


def test_a_dotted_quad_is_not_a_version():
    """`http://169.254.169.254/latest/meta-data/` is the payload, not evidence in the report."""
    hit, _ = detect_payload_submission("[Lesson] Scanner Payload",
                                       "**Source:** generated-payload\n## Problem\nSSRF test")
    assert hit


def test_a_question_kind_is_not_judged_as_a_payload():
    """`[Question] How do I resolve an SSRF issue?` matched on the acronym alone."""
    hit, _ = detect_payload_submission(
        "[Question] How do I resolve an SSRF issue?",
        "**Kind:** question\n## Problem\nAn SSRF scan flagged my endpoint.")
    assert not hit


def test_a_real_report_citing_an_alarm_code_keeps_its_evidence():
    """`E[A-Z]{2,}` under IGNORECASE matches the word `etc`, which turned every traversal payload into
    a "report that cites an error" — and would have passed every one of them through."""
    hit, _ = detect_payload_submission("[Lesson] ../../../../etc/passwd",
                                       "## Problem\ntraversed the etc directory\n## Fix\nvalidate")
    assert hit, "the word `etc` must not count as an error code"


def test_the_workflow_routes_the_payload_decision():
    """A decision nothing routes is a decision that changes nothing.

    `payload` is produced here and consumed in `.github/workflows/intake-auto-review.yml`: it posts one
    comment and closes the issue with `not-a-lesson`. If either half is edited away, the payloads go
    back to `pending-review` — silently, because nothing else reads this label.
    """
    import yaml

    workflow = (
        Path(__file__).parent.parent / ".github" / "workflows" / "intake-auto-review.yml"
    ).read_text(encoding="utf-8")
    spec = yaml.safe_load(workflow)
    steps = spec["jobs"]["auto-review"]["steps"]

    comment = next(s for s in steps if s.get("name") == "Post review comment")
    labels = next(s for s in steps if s.get("name") == "Apply labels")
    assert "PAYLOAD_COMMENT" in (comment.get("env") or {}), (
        "the payload branch would post an empty comment")
    assert 'DECISION" = "payload' in comment["run"], "the payload route lost its comment branch"
    assert "gh issue close" in labels["run"], "a payload must be closed, not queued"
    assert '"payload"' in labels["run"] and "not-a-lesson" in labels["run"], (
        "the payload route lost its label/close branch in Apply labels")
    payload_branch = labels["run"].split('"payload"')[1].split("elif")[0]
    assert '--add-label "auto-rejected"' not in payload_branch, (
        "the payload branch must not ADD auto-rejected: the salvage digest sweeps that label, so the "
        "issue would be handed back to the human queue the next morning")


def test_a_new_intake_is_never_queued_behind_a_human():
    """2026-12-09 (owner): `needs-human-review` was a parking lot nobody walked.

    The label means "a human must read this". Measured on 2026-12-09, 221 open issues carried it and
    the owner's ruling was that nobody has the time to process such a queue — intake routing is
    automated instead, and the stock was cleaned down to the 22 `decision` proposals plus one
    `auto-approved` lesson candidate that a person genuinely still has to act on.

    Two branches of `Apply labels` therefore had to stop writing it, without changing the policy that
    a lesson candidate is published by a person:

    * `approve` keeps `auto-approved` (the machine recommendation a maintainer acts on) and stops
      adding the human queue label;
    * the fall-through — no decision could be derived from the body — asks the *submitter* for what
      is missing (`needs-info`) rather than asking a human to read it.
    """
    import yaml

    root = Path(__file__).parent.parent
    workflow = yaml.safe_load(
        (root / ".github" / "workflows" / "intake-auto-review.yml").read_text(encoding="utf-8"))
    steps = [step for job in workflow["jobs"].values() for step in job.get("steps", [])]
    run = next(step for step in steps if step.get("name") == "Apply labels")["run"]

    approve = run.split('if [ "$DECISION" = "approve" ]', 1)[1].split("elif", 1)[0]
    assert '--add-label "auto-approved"' in approve, (
        "the extracted block is not the approve path — the test is broken, not the workflow")
    assert '--add-label "pending-review"' in approve, (
        "an approved candidate must enter the D1 `/lesson-review` queue (`pending-review`)")
    assert '--add-label "needs-human-review"' not in approve, (
        "an approved lesson candidate is queued behind a human again; `auto-approved` is the queue a "
        "maintainer reads, and the policy that a person publishes the lesson is unchanged")

    fall_through = run.rsplit("\nelse", 1)[1]
    assert '--add-label "needs-info"' in fall_through, (
        "an unclassified intake is not routed anywhere — extracted the wrong block, or the routing "
        "was dropped")
    assert 'gh label create needs-info' in fall_through, (
        "the label is added without the defensive create: `--add-label` on an unknown label fails "
        "the step, and this job must not depend on a one-time console action")
    assert '--add-label "needs-human-review"' not in fall_through, (
        "the fall-through still parks the issue in the queue nobody walks")


def test_review_band_nonconvertible_routes_to_needs_info_in_workflow():
    """A review-band report that cannot convert must not enter the D1 queue and get stuck there."""
    import yaml

    root = Path(__file__).parent.parent
    workflow = yaml.safe_load(
        (root / ".github" / "workflows" / "intake-auto-review.yml").read_text(encoding="utf-8"))
    steps = [step for job in workflow["jobs"].values() for step in job.get("steps", [])]
    review = next(step for step in steps if step.get("name") == "Run auto-review")["run"]
    labels = next(step for step in steps if step.get("name") == "Apply labels")["run"]
    assert "candidate_convertible" in review and "review_not_convertible" in review
    assert "dec in ('review', 'approve')" in review, (
        "both review and approve bands must require a convertible candidate before pending-review")
    branch = labels.split('if [ "$DECISION" = "review_not_convertible" ]', 1)[1].split("fi", 1)[0]
    assert '--add-label "needs-info"' in branch
    assert '--remove-label "pending-review"' in branch
    assert '--add-label "pending-review"' not in branch


def test_nonconvertible_review_comment_heading_says_needs_info_not_human_review():
    from intake_auto_review import AutoReviewResult, DimensionScore, format_result_comment

    result = AutoReviewResult(
        issue_number=3, decision="review", weighted_score=60.0, final_score=60.0,
        confidence=1.0, dimensions=[DimensionScore(name="d", weight=1.0, score=60.0)],
        reasons=["✓ complete"], suggestions=[],
        candidate_convertible=False, candidate_notes=["missing Root Cause"],
    )
    text = format_result_comment(result)
    assert "[NEEDS-INFO]" in text.splitlines()[0]
    assert "Needs Human Review" not in text
    assert "was **not** routed to `pending-review`" in text


def test_approve_comment_does_not_claim_pending_review_when_not_convertible():
    from intake_auto_review import AutoReviewResult, DimensionScore, format_result_comment

    result = AutoReviewResult(
        issue_number=2, decision="approve", weighted_score=88.0, final_score=88.0,
        confidence=1.0, dimensions=[DimensionScore(name="d", weight=1.0, score=88.0)],
        reasons=["✓ complete"], suggestions=[],
        candidate_convertible=False, candidate_notes=["missing Root Cause"],
    )
    text = format_result_comment(result)
    assert "[APPROVED]" in text and "needs-info" in text
    assert "was **not** routed to `pending-review`" in text


def test_a_review_band_issue_reports_whether_it_is_convertible():
    from intake_auto_review import auto_review_issue, format_result_json

    incomplete = (
        "**Kind:** missing_lesson\n**Domain:** devops\n\n"
        "## Problem\n\nA long enough symptom description with error 403 timeout. " * 8
        + "\n\n## Verification\n\n" + "checked it. " * 10
    )
    result = auto_review_issue(99001, "[Intake] incomplete report", incomplete)
    data = json.loads(format_result_json(result))
    assert "candidate_convertible" in data and isinstance(data["candidate_convertible"], bool)
    assert result.candidate_convertible is False
    assert result.candidate_notes


def test_review_decision_enters_pending_review_not_needs_info():
    """Measured 2027-01-01: the `review` fall-through parked 167 complete reports in needs-info.

    `review` means a person should judge shape; the submitter is not being asked for information.
    It belongs in the D1 `/lesson-review` queue (`pending-review`), not behind the 14-day
    close clock.
    """
    import yaml

    root = Path(__file__).parent.parent
    workflow = yaml.safe_load(
        (root / ".github" / "workflows" / "intake-auto-review.yml").read_text(encoding="utf-8"))
    steps = [step for job in workflow["jobs"].values() for step in job.get("steps", [])]
    run = next(step for step in steps if step.get("name") == "Apply labels")["run"]

    review = run.split('elif [ "$DECISION" = "review" ]', 1)[1].split("elif", 1)[0]
    assert '--add-label "pending-review"' in review
    assert '--remove-label "needs-info"' in review
    assert '--add-label "needs-info"' not in review
    assert '--add-label "needs-human-review"' not in review


# === The completeness floor (2026-11-16) ===
# A submission can carry all four fields and still score low, because most of the score is shape. Routing
# it to `reject` means `auto-rejected` + the salvage sweep, which hands it back to `needs-human-review`
# the next morning — a round trip that buys nothing except a day of delay.

TINY_COMPLETE = """**Kind:** lesson_submission
**Domain:** devops

## Problem

push denied.

## Root Cause

role is Developer.

## Fix

raise the role.

## Verification

push succeeds.

## Trigger

git push denied clone works
"""


COMPLETE = """**Kind:** lesson_submission
**Source:** codex
**Domain:** devops

## Problem

GitLab push denied on a project whose remote is configured.

## Root Cause

The protected branch allows Maintainers; the account is a Developer.

## Fix

Ask for the role, or push from a fork.

## Verification

re-run `git push origin HEAD`: it creates the commit instead of 403

## Trigger

git push denied but clone works protected branch role
"""


def review_threshold() -> float:
    """The raw review threshold; `make_decision` scales it by confidence, so this is an upper bound."""
    import intake_auto_review as review

    return review.THRESHOLD_REVIEW


def test_a_complete_submission_is_not_rejected_for_being_short():
    """31–37/100 is below the review threshold, and this is exactly the shape that used to land there.

    The score is mostly *shape* — word count, code blocks, bullet lists — so a short, precise report
    loses on all three while having done the whole job.
    """
    result = auto_review_issue(0, "[Lesson] push denied", TINY_COMPLETE)
    assert result.final_score < review_threshold(), (
        f"this test is only meaningful below the review threshold; it scored {result.final_score}")
    assert result.decision == "review", (
        f"a submission with root cause, fix, verification and trigger was sent to {result.decision!r} — "
        "the salvage sweep would hand it back tomorrow")
    assert any("Raised to `review`" in reason for reason in result.reasons), result.reasons


def test_the_floor_does_not_rescue_an_incomplete_submission():
    """No verification: the thing a reader would need is absent, and that is not shape."""
    body = COMPLETE.replace("## Verification\n\nre-run `git push origin HEAD`: it creates the commit instead of 403\n", "")
    result = auto_review_issue(0, "[Lesson] push denied", body)
    assert result.decision == "reject", result.decision
    assert any("missing verification" in reason for reason in result.reasons)


def test_the_floor_does_not_rescue_a_payload():
    body = COMPLETE.replace("GitLab push denied on a project whose remote is configured.",
                            "../../../../etc/passwd")
    result = auto_review_issue(0, "[Lesson] ../../../../etc/passwd", body)
    assert result.decision == "payload", result.decision


def test_the_floor_does_not_rescue_a_question():
    """A question is routed by `Kind:` before scoring; the floor must never be the thing that puts it
    in the lesson queue — its exit is an answer."""
    body = "**Kind:** question" + TINY_COMPLETE[TINY_COMPLETE.index(chr(10)):]
    result = auto_review_issue(0, "[Question] how do I push", body)
    assert not any("Raised to `review`" in reason for reason in result.reasons), result.reasons
