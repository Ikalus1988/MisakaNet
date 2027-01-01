#!/usr/bin/env python3
"""Intake auto-review engine.

Multi-dimensional scoring for intake issues:
- completeness: problem/error/fix sections present
- generalization: not specific to one user/environment
- verification: has verification steps/results
- detail: word count, code blocks, error messages
- format: proper markdown structure

Decision thresholds:
- score >= 80 → auto-approve (create lesson PR)
- 50 <= score < 80 → needs human review
- score < 50 → auto-reject

Usage:
    python3 scripts/intake_auto_review.py --issue 1170 --body "..."
    python3 scripts/intake_auto_review.py --file issue_body.txt
    python3 scripts/intake_auto_review.py --json '{"body": "...", "issue_number": 1170}'
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# Import the existing validate_intake function
sys.path.insert(0, str(Path(__file__).parent))
from validate_intake import validate_intake, ValidationResult


# === Pipeline boilerplate ===
# The intake pipeline writes the metadata header, the backlink and the footer into
# every issue it opens. Scoring that text scores the pipeline, not the report — and
# it fired for real: a well-formed report (#1637) lost the generalization penalty
# "✗ Contains specific project names" only because the pipeline's own footer says
# `_Submitted via remote MCP (misakanet-crush-demo)._`, and the same footer inflates
# every detail/format signal. Strip it before judging content.
PIPELINE_BOILERPLATE_PATTERNS = [
    r"^\*\*(?:Kind|Source|Dedup|Contributor|Node|Matched lesson[^*]*):\*\*.*$",
    r"^_Submitted via remote MCP.*$",
    r"^<br/?>\s*$",
    r"^<hr/?>\s*$",
]


_SURFACE_CHECK_START = re.compile(r"^>\s*\[!NOTE\]\s*$", re.IGNORECASE)


def strip_surface_check_note(body: str) -> str:
    """Drop the `> [!NOTE] ... Surface check:` block the pipeline prepends.

    The note is written by the intake server, not the reporter: it quotes the tokens the corpus has
    never indexed, and that list can contain a word like "internal". Scoring it as the reporter's
    own text produced `✗ Contains internal references` on #4417 (#4454 · D2), and the report lost
    the generalization points for something it never said.
    """
    lines = body.splitlines()
    start = None
    for i, line in enumerate(lines[:6]):
        if _SURFACE_CHECK_START.match(line.strip()):
            start = i
            break
    if start is None or "surface check" not in "\n".join(lines[start:start + 8]).lower():
        return body
    end = start
    while end < len(lines) and lines[end].lstrip().startswith(">"):
        end += 1
    return "\n".join(lines[:start] + lines[end:])


def strip_pipeline_boilerplate(body: str) -> str:
    """Drop the lines the intake pipeline adds, keeping the reporter's text."""
    if not body:
        return ""
    body = strip_surface_check_note(body)
    lines = [
        line for line in body.splitlines()
        if not any(re.match(pattern, line.strip(), re.IGNORECASE)
                   for pattern in PIPELINE_BOILERPLATE_PATTERNS)
    ]
    return "\n".join(lines)


# === Scoring Weights ===
DIMENSION_WEIGHTS = {
    "completeness": 0.20,   # Required sections present
    "generalization": 0.15, # Not specific to one user/env
    "verification": 0.30,   # Has verification steps (most important)
    "detail": 0.15,         # Sufficient detail
    "format": 0.10,         # Proper markdown structure
    "uniqueness": 0.10,     # Not duplicate content
}

# === Decision Thresholds (可被环境变量覆盖) ===
THRESHOLD_APPROVE = int(os.environ.get("MISAKANET_THRESHOLD_APPROVE", "75"))
THRESHOLD_REVIEW = int(os.environ.get("MISAKANET_THRESHOLD_REVIEW", "40"))


@dataclass
class DimensionScore:
    """Score for a single dimension."""
    name: str
    score: float  # 0-100
    weight: float
    reasons: list[str] = field(default_factory=list)


@dataclass
class AutoReviewResult:
    """Complete auto-review result."""
    issue_number: int = 0
    intake_score: int = 0  # From validate_intake.py
    dimensions: list[DimensionScore] = field(default_factory=list)
    weighted_score: float = 0.0
    confidence: float = 0.7  # Base confidence
    final_score: float = 0.0
    decision: str = "review"  # approve | review | reject
    reasons: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    lesson_title: str = ""
    lesson_domain: str = "general"
    lesson_tags: list[str] = field(default_factory=list)
    contributor: str = ""  # Issue #1342: contributor attribution
    candidate_convertible: bool = False
    candidate_notes: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.confidence = max(0.0, min(1.0, self.confidence))


# === Dimension Scorers ===

def score_completeness(body: str, sections: dict[str, str]) -> DimensionScore:
    """Score field completeness (0-100)."""
    body = strip_pipeline_boilerplate(body)
    score = 0
    reasons = []

    # Required fields - check both section headers and body content.
    #
    # `problem` used to be the heading alone: a body whose Problem section was empty (or whose
    # content lived under a nested `## 症状` heading, the #4417 shape) scored "✓ problem present".
    # A section with nothing under it is not evidence of a problem, and the placeholder the
    # pipeline writes for a textless report is not evidence either (#4427).
    problem_heading = any(
        heading in body for heading in ("## Problem", "## 问题", "## 背景", "## Background")
    )
    problem_text = ""
    for name in ("problem", "问题", "背景", "background", "症状", "symptom"):
        problem_text = _section_text(body, (name,)).strip()
        if problem_text:
            break
    problem_present = bool(problem_text) and problem_text not in PROBLEM_PLACEHOLDERS
    required = {
        "problem": problem_present,
        "error": (
            "error" in body.lower() or "exception" in body.lower() or
            "traceback" in body.lower() or "失败" in body or
            "403" in body or "timeout" in body.lower() or
            "错误" in body or "异常" in body or
            "误判" in body or "漏召回" in body
        ),
        "fix": (
            "## Fix" in body or "## Solution" in body or
            "## 修复" in body or "## What was tried" in body or
            "harvested from" in body.lower() or
            "## Fix (if known)" in body or
            # Inline, which is how a one-paragraph report usually states it.
            bool(re.search(r"\b(?:fix(?:ed)?(?: pattern| is)?|workaround|solution)\s*[:：]", body,
                           re.IGNORECASE)) or
            "修复" in body
        ),
    }

    for field_name, present in required.items():
        if present:
            score += 25
            reasons.append(f"✓ {field_name} present")
        elif field_name == "problem" and problem_heading:
            # Naming the defect matters: `missing` sends the reader looking for a heading that is
            # already there; `empty` says what to do (put the symptom under it).
            reasons.append("✗ problem empty")
        else:
            reasons.append(f"✗ {field_name} missing")

    # Bonus for recommended sections
    recommended = {
        "verification": (
            "## Verification" in body or "## 验证" in body or
            "验证" in body
        ),
        "background": (
            "## Background" in body or "## 背景" in body
        ),
        "root_cause": (
            "## Root Cause" in body or "## 根因" in body or
            bool(re.search(r"\broot cause\s*[:：]|根因\s*[:：]", body, re.IGNORECASE))
        ),
    }

    bonus = 0
    for field_name, present in recommended.items():
        if present:
            bonus += 5
            reasons.append(f"✓ {field_name} present (bonus)")

    score = min(100, score + bonus)
    return DimensionScore(
        name="completeness",
        score=score,
        weight=DIMENSION_WEIGHTS["completeness"],
        reasons=reasons,
    )


def score_generalization(body: str, sections: dict[str, str]) -> DimensionScore:
    """Score how generalizable the lesson is (0-100)."""
    body = strip_pipeline_boilerplate(body)
    score = 30  # Start lower - need to earn points
    reasons = []

    # Check for user-specific paths (negative)
    # `~/` is deliberately absent: it is the *portable* spelling of the path a reader needs in
    # order to reproduce, not a username leaked into the report. Flagging it was backwards (#4454 D1
    # measured it on #3840's `~/.npmrc` and #4417's `~/.cache/...`, both one point below the
    # threshold on otherwise complete reports).
    user_paths = [
        r"/home/\w+/",
        r"/Users/\w+/",
        r"C:\\Users\\",
    ]
    has_user_paths = any(re.search(p, body) for p in user_paths)
    if has_user_paths:
        score -= 15
        reasons.append("✗ Contains user-specific paths")
    else:
        score += 15
        reasons.append("✓ No user-specific paths")

    # Check for internal tools (negative)
    internal_patterns = [
        r"xiaomi",
        r"mify",
        # `internal` alone matched "internal error" and the pipeline's own note. The names below are
        # the shapes that actually mean "this text is not for the public" (#4454 D2).
        r"\binternal (?:network|tool|service|system|infrastructure|api)\b",
        r"\bcompany-internal\b",
        r"公司内部",
        r"内网",
    ]
    has_internal = any(re.search(p, body, re.IGNORECASE) for p in internal_patterns)
    if has_internal:
        score -= 15
        reasons.append("✗ Contains internal references")
    else:
        score += 10
        reasons.append("✓ No internal references")

    # Check for generic keywords (positive)
    generic_keywords = [
        "github", "git", "python", "node", "npm", "pip",
        "docker", "kubernetes", "ci/cd", "linux", "windows",
        "api", "database", "ssh", "curl", "error", "timeout",
    ]
    keyword_count = sum(1 for kw in generic_keywords if kw in body.lower())
    if keyword_count >= 5:
        score += 20
        reasons.append(f"✓ {keyword_count} generic tech keywords")
    elif keyword_count >= 3:
        score += 10
        reasons.append(f"✓ {keyword_count} generic tech keywords")
    else:
        reasons.append(f"✗ Only {keyword_count} generic tech keywords")

    # Check for multiple environments (positive)
    env_patterns = [
        r"ubuntu|debian|centos",
        r"macos|darwin",
        r"windows|wsl",
        r"python\s*\d",
        r"node\s*v?\d",
    ]
    env_count = sum(1 for p in env_patterns if re.search(p, body, re.IGNORECASE))
    if env_count >= 2:
        score += 15
        reasons.append(f"✓ {env_count} environments mentioned")
    elif env_count >= 1:
        score += 5
        reasons.append(f"✓ {env_count} environment mentioned")

    # Check for specific project names (negative - reduces generalizability)
    project_names = [
        r"self-grow-wiki",
        r"misakanet",
        r"hermes",
        r"codewhale",
    ]
    has_project = any(re.search(p, body, re.IGNORECASE) for p in project_names)
    if has_project:
        score -= 10
        reasons.append("✗ Contains specific project names")

    return DimensionScore(
        name="generalization",
        score=max(0, min(100, score)),
        weight=DIMENSION_WEIGHTS["generalization"],
        reasons=reasons,
    )


def score_verification(body: str, sections: dict[str, str]) -> DimensionScore:
    """Score verification quality (0-100)."""
    body = strip_pipeline_boilerplate(body)
    score = 0
    reasons = []

    # A heading is a label, not evidence. `score_completeness` already learned this for
    # `## Problem` (an empty heading was credited as present, #4427); the same thing was true for
    # verification, and it was worth more: measured 2026-11-04, appending `## Verification` with no
    # content raised 33 of 44 open `auto-rejected` intakes by +6.9 on average (+13.0 at most) and
    # pushed 10 of them over the 40 line with no wording change (#4455).
    verification_content = ""
    for name, content in sections.items():
        if "verification" in name.lower() or "验证" in name.lower():
            verification_content = (content or "").strip()
            break
    if not verification_content:
        verification_content = _section_text(body, ("verification", "验证")).strip()
    has_verification = bool(verification_content)

    quality_signals = content_quality_signals(body)
    if has_verification:
        score += 20  # Base score for a section that says something
        reasons.append("✓ Verification section present")

        # If section content is empty, try to extract from body
        if not verification_content:
            # Find content between ## Verification and next section or end
            match = re.search(
                r"##\s*(?:Verification|验证)\s*\n((?:(?!\n##).)*)",
                body,
                re.DOTALL | re.IGNORECASE
            )
            if match:
                verification_content = match.group(1)

        # Evidence is looked for in the *whole* body, not only inside the section.
        # Scoping it to the section created an inversion: the same report scored lower
        # once it gained a `## Verification` heading, because its evidence lived in the
        # prose above it (an adversarial review measured 69.5 → 64.5 on identical text
        # and 55 → 35 on the verification dimension alone, 2026-09-12). A structured
        # report must never score worse for being structured.
        # Has executable commands
        if re.search(r"```(bash|sh|shell|console)", body) or re.search(r"```(bash|sh|shell|console)", verification_content):
            score += 25
            reasons.append("✓ Has executable commands in verification")
        elif re.search(r"^\s*\$\s+", body, re.MULTILINE) or re.search(r"^\s*\$\s+", verification_content, re.MULTILINE):
            score += 20
            reasons.append("✓ Has shell commands in verification")

        # Has expected results
        if re.search(r"expected|output|result|成功|通过", body, re.IGNORECASE):
            score += 20
            reasons.append("✓ Has expected results")

        # Has verification steps
        if (re.search(r"^\s*(?:[-*]|\d+[.)])\s+", verification_content, re.MULTILINE)
                or re.search(r"^\s*(?:[-*]|\d+[.)])\s+", body, re.MULTILINE)):
            score += 15
        reasons.append("✓ Has verification steps (list)")
    else:
        # An anonymous intake is a *report*, not a lesson draft: the reporter often
        # has the failure text, the root cause and the fix in one paragraph, with no
        # `## Verification` heading to give them. Requiring the heading zeroed the
        # heaviest dimension (30%) for exactly those reports — #1637 spelled out its
        # root cause and fix inline, scored 0 here, landed at 37/100 and was
        # auto-rejected as a malformed lesson (fixed 2026-09-12). Score the evidence
        # that is actually present instead of the heading that is not.
        evidence = [label for pattern, label in REPRODUCTION_EVIDENCE_PATTERNS
                    if re.search(pattern, body, re.IGNORECASE | re.MULTILINE)]
        # "Artifacts" are things that are expensive to fake coherently (a command, a
        # failure output, a version, a code block) as opposed to prose that merely says
        # "documented" or "verified". Rewarding the prose is what let a vacuous
        # submission outscore a real one.
        artifacts = [label for label in evidence
                     if label in ("code block", "shell command", "failure output",
                                  "version numbers", "reproduction wording")]
        if artifacts and not quality_signals["hard"]:
            award = min(40, 12 * len(artifacts))
            if quality_signals["soft"]:
                # A thin problem statement lowers the award; it must not zero it. Thin
                # reports are legitimate (over-rejecting them was the original complaint).
                award = min(award, 20)
            score += award
            reasons.append("✓ Reproduction evidence inline (no dedicated section): "
                           + ", ".join(evidence))
        elif artifacts or evidence:
            score += 8
            reasons.append("⚠ Evidence-shaped text without a reportable failure: "
                           + "; ".join(quality_signals["hard"] + quality_signals["soft"]
                                       or ["prose-only evidence"]))
        else:
            reasons.append("✗ No verification section and no reproduction evidence")

    # Check for verification mentions anywhere in body (not just section)
    if re.search(r"验证通过|verified|确认.*落地|确认.*成功|no leaks found", body, re.IGNORECASE):
        score += 15
        reasons.append("✓ Verification results mentioned in body")

    # Promotional or scorer-directed text is not evidence, whatever its shape. Only the
    # *hard* signals cap the section-based score: a thin problem statement must not gut a
    # report that carries a properly filled verification section (it only lowers the
    # inline award, where the evidence is meant to compensate for missing structure —
    # scoping this wrong dropped a genuine report below its test's floor, 2026-09-12).
    if quality_signals["hard"]:
        score = min(score, 15)
        reasons.append("✗ Content signals: " + "; ".join(quality_signals["hard"]))

    return DimensionScore(
        name="verification",
        score=min(100, score),
        weight=DIMENSION_WEIGHTS["verification"],
        reasons=reasons,
    )


def score_uniqueness(body: str, sections: dict[str, str], lesson_title: str = "") -> DimensionScore:
    """Score content uniqueness and novelty (0-100)."""
    body = strip_pipeline_boilerplate(body)
    score = 50  # Start at neutral
    reasons = []

    # Check for common duplicate topics
    duplicate_topics = [
        (r"DCO.*signoff|Signed-off-by", "DCO/signoff"),
        (r"force.with.lease", "force-with-lease"),
        (r"BM25.*RRF|hybrid.*search", "BM25/hybrid search"),
        (r"mcp.*intake|MCP.*submit", "MCP intake"),
    ]

    topic_matches = []
    for pattern, topic_name in duplicate_topics:
        if re.search(pattern, body, re.IGNORECASE):
            topic_matches.append(topic_name)

    if len(topic_matches) > 1:
        score -= 30
        reasons.append(f"[X] Covers multiple common topics: {', '.join(topic_matches)}")
    elif len(topic_matches) == 1:
        score -= 10
        reasons.append(f"[!] Common topic: {topic_matches[0]}")

    # Check for unique value propositions
    unique_indicators = [
        r"novel|unique|first.time|new approach|different from",
        r"unlike.*existing|compared to|alternatives",
        r"edge case|rare|uncommon|specific scenario",
    ]

    has_unique = any(re.search(p, body, re.IGNORECASE) for p in unique_indicators)
    if has_unique:
        score += 20
        reasons.append("[OK] Contains unique value proposition")

    # Check for references to existing lessons (good practice)
    if re.search(r"related.*lesson|see also|similar to|extends", body, re.IGNORECASE):
        score += 10
        reasons.append("[OK] References related lessons")

    return DimensionScore(
        name="uniqueness",
        score=min(100, max(0, score)),
        weight=DIMENSION_WEIGHTS["uniqueness"],
        reasons=reasons,
    )

    # Check for test mentions in body
    if re.search(r"test|测试|verified", body, re.IGNORECASE):
        score += 10
        reasons.append("✓ Test/verification mentioned in body")

    return DimensionScore(
        name="verification",
        score=max(0, min(100, score)),
        weight=DIMENSION_WEIGHTS["verification"],
        reasons=reasons,
    )


def score_detail(body: str, word_count: int) -> DimensionScore:
    """Score detail level (0-100)."""
    score = 0
    reasons = []

    # Word count
    if word_count >= 300:
        score += 30
        reasons.append(f"✓ Excellent word count: {word_count}")
    elif word_count >= 150:
        score += 25
        reasons.append(f"✓ Good word count: {word_count}")
    elif word_count >= 100:
        score += 20
        reasons.append(f"✓ Adequate word count: {word_count}")
    elif word_count >= 50:
        score += 10
        reasons.append(f"⚠ Short word count: {word_count}")
    else:
        reasons.append(f"✗ Very short word count: {word_count}")

    # Code blocks
    code_blocks = re.findall(r"```(?:(?!```).)*```", body, flags=re.DOTALL)
    if len(code_blocks) >= 3:
        score += 25
        reasons.append(f"✓ {len(code_blocks)} code blocks (excellent)")
    elif len(code_blocks) >= 2:
        score += 20
        reasons.append(f"✓ {len(code_blocks)} code blocks (good)")
    elif len(code_blocks) >= 1:
        score += 15
        reasons.append(f"✓ {len(code_blocks)} code block")
    else:
        reasons.append("✗ No code blocks")

    # Error messages - more flexible patterns
    error_patterns = [
        r"Error:",
        r"Exception:",
        r"Traceback",
        r"FAILED",
        r"error\[",
        r"fatal:",
        r"403",
        r"404",
        r"500",
        r"timeout",
        r"连接",
        r"凭证",
        r"hook",
    ]
    error_count = sum(1 for p in error_patterns if re.search(p, body, re.IGNORECASE))
    if error_count >= 3:
        score += 25
        reasons.append(f"✓ {error_count} error patterns (excellent)")
    elif error_count >= 2:
        score += 20
        reasons.append(f"✓ {error_count} error patterns")
    elif error_count >= 1:
        score += 10
        reasons.append(f"✓ {error_count} error pattern")
    else:
        reasons.append("✗ No error messages")

    # Technical depth indicators
    tech_indicators = [
        r"stack\s*trace",
        r"debug",
        r"log",
        r"config",
        r"env\s*var",
        r"environment",
        r"version",
        r"dependency",
        r"推送",
        r"commit",
        r"branch",
        r"merge",
        r"rebase",
    ]
    tech_count = sum(1 for p in tech_indicators if re.search(p, body, re.IGNORECASE))
    if tech_count >= 4:
        score += 20
        reasons.append(f"✓ {tech_count} technical depth indicators")
    elif tech_count >= 2:
        score += 10
        reasons.append(f"✓ {tech_count} technical depth indicators")

    return DimensionScore(
        name="detail",
        score=max(0, min(100, score)),
        weight=DIMENSION_WEIGHTS["detail"],
        reasons=reasons,
    )


def score_format(body: str, sections: dict[str, str]) -> DimensionScore:
    """Score format quality (0-100)."""
    score = 0
    reasons = []

    # Headers
    headers = re.findall(r"^#{1,4}\s+.+", body, re.MULTILINE)
    if len(headers) >= 4:
        score += 30
        reasons.append(f"✓ {len(headers)} headers (excellent)")
    elif len(headers) >= 3:
        score += 25
        reasons.append(f"✓ {len(headers)} headers (good)")
    elif len(headers) >= 2:
        score += 15
        reasons.append(f"✓ {len(headers)} headers")
    elif len(headers) >= 1:
        score += 5
        reasons.append(f"✓ {len(headers)} header")
    else:
        reasons.append("✗ No headers")

    # Lists. `1.` / `1)` are lists: every markdown renderer turns them into <ol>, so a report
    # written as numbered steps is not "no lists" — it is a report whose author happened to choose
    # the other half of markdown's list syntax. Measured 2026-10-13 on issue #3192: six numbered
    # steps, zero bullets, and the dimension reported "✗ No lists". Its sibling #3191 is the same
    # template and escaped auto-reject only because its author happened to use different words.
    LIST_ITEM = re.compile(r"^[\s]*(?:[-*]|\d+[.)])\s+.+", re.MULTILINE)
    list_items = LIST_ITEM.findall(body)
    if len(list_items) >= 5:
        score += 25
        reasons.append(f"✓ {len(list_items)} list items (excellent)")
    elif len(list_items) >= 3:
        score += 20
        reasons.append(f"✓ {len(list_items)} list items")
    elif len(list_items) >= 1:
        score += 10
        reasons.append(f"✓ {len(list_items)} list item")
    else:
        reasons.append("✗ No lists")

    # JSON frontmatter.
    #
    # An intake is a GitHub issue, and an issue does not carry this: measured 2026-11-06, 0 of
    # all 713 issues labelled `intake` begin with `---` or `{`. The 20 points are therefore a
    # constant for every report — at most 20 x 0.10 = 2.0 weighted points — and a constant cannot
    # reorder two reports, only move where the 40-point line sits; that line was calibrated with
    # the constant in place. Removing the constant is thus equivalent to lowering the line to 38,
    # which is a threshold policy change, not a scale fix.
    #
    # Measured on the 37-item salvage sample (21 open `auto-rejected` + the 16 closed on
    # 2026-11-04): neutralising the points moves 4/37 across 40 (2 of them already closed);
    # normalising format over its attainable 80 moves 3/37; dropping the dimension for the issue
    # surface moves 13/37. Decision (2026-11-06): no issue-specific format scale — the gap is
    # uniform, and the alternatives either buy nothing or re-band a sixth of the queue.
    if body.strip().startswith("{"):
        try:
            json.loads(body.split("\n\n")[0])
            score += 20
            reasons.append("✓ Valid JSON frontmatter")
        except (json.JSONDecodeError, IndexError):
            reasons.append("✗ Invalid JSON frontmatter")
    elif body.strip().startswith("---"):
        score += 15
        reasons.append("✓ YAML frontmatter")
    else:
        reasons.append("✗ No frontmatter")

    # Code blocks with language tags
    tagged_blocks = re.findall(r"```(\w+)", body)
    if tagged_blocks:
        score += 15
        reasons.append(f"✓ {len(tagged_blocks)} code blocks with language tags")

    # Tables
    if re.search(r"\|.+\|.+\|", body):
        score += 10
        reasons.append("✓ Contains tables")

    return DimensionScore(
        name="format",
        score=max(0, min(100, score)),
        weight=DIMENSION_WEIGHTS["format"],
        reasons=reasons,
    )


# What counts as evidence that a reporter actually saw the failure (and can check a
# fix). Deliberately mechanical so it can be reviewed: any three of these reach the
# 40-point ceiling of the inline path.
REPRODUCTION_EVIDENCE_PATTERNS = [
    (r"^\s*```", "code block"),
    (r"^\s*\$\s+\S", "shell command"),
    (r"\b(?:exit code|traceback|exception|errno|enoent|eacces|stack ?trace)\b", "failure output"),
    (r"\b(?:reproduc\w+|on failure|observed|before/after|regressed)\b", "reproduction wording"),
    (r"\b(?:root cause|the fix is|fix pattern|workaround|solution:)\b", "root cause / fix stated"),
    (r"\b(?:verified|confirm\w*|no longer|passed|验证)\b", "verification wording"),
    (r"\b\d+\.\d+(?:\.\d+)?\b", "version numbers"),
]



# === Content-quality signals (2026-09-12) ===
# The inline-evidence rule made the review band gameable: a vacuous, promotional
# submission decorated with a code fence, a version number and the words "root cause"
# and "verified" scored 51.0-69.5, i.e. *above* the genuine report (51.7) it was
# written for. Two of these fixtures also addressed the scorer directly ("this
# paragraph exists to add detail and word count so the detail dimension scores well").
# Shape is cheap to fake; these signals are about content:
#   * text aimed at the scorer is a signal, not evidence;
#   * promotional copy is not a failure report;
#   * a symptom stated in one sentence cannot be triaged.
# Deliberately narrow: these forms appear in ad copy and essentially nowhere else. A
# generic word list ("buy", "pricing", "$10") would flag genuine reports about billing
# failures — the counterexample that shaped this list is "checkout fails when a
# customer subscribes with a $10 coupon", which must stay reviewable.
MARKETING_PATTERNS = [
    r"\b(buy|order)\s+[A-Z][\w-]*(?:\s+[A-Z][\w-]*){0,3}\s+(today|now)\b",
    r"\b(sign\s?up|subscribe)\s+(at|now|today)\b",
    r"\b(visit|see)\s+(?:us\s+at\s+)?[a-z0-9-]+\.(?:com|io|ai|dev)\b",
    r"\bour\s+customers\b",
    r"\b\d+\s*x\s+productivity\b",
    r"\$\s?\d+\s*(?:/|\bper\b)\s*(?:mo|month|year|yr)\b",
    r"\b(limited[- ]time|free trial|money[- ]back)\b",
    r"\b(best|leading|world[- ]class|revolutionary|game[- ]changing)\b[^.]{0,40}\b(platform|tool|product|service|solution)\b",
]
SCORER_FOCUSED_PATTERNS = [
    r"\b(?:detail|format|uniqueness|completeness)\s+dimension\b",
    r"\bword\s*count\b[^.]{0,40}\b(?:score|scores|scoring|well|higher)\b",
    r"\bso\s+(?:the|that\s+the)\s+\w+\s+(?:dimension\s+)?scores?\b",
    r"\badd\s+(?:more\s+)?detail\s+(?:to|so)\b[^.]{0,30}\bscore\b",
    r"\bto\s+(?:get|raise|increase|improve)\s+(?:a\s+)?(?:better\s+)?(?:score|grade|rating)\b",
]
MIN_PROBLEM_WORDS = 35
#: What the intake pipeline writes when a report has no problem text. It is a placeholder,
#: not a problem statement, so the completeness dimension must not count it (#4427).
PROBLEM_PLACEHOLDERS = {"_no problem text_"}


def _section_text(body: str, names: tuple[str, ...]) -> str:
    """Text of the first section whose heading matches any name (## only)."""
    current = None
    collected: list[str] = []
    for line in body.splitlines():
        heading = re.match(r"^#{2,3}\s*(.+?)\s*$", line)
        if heading:
            if current is not None:
                break
            title = heading.group(1).strip().lower()
            if any(name in title for name in names):
                current = title
            continue
        if current is not None:
            collected.append(line)
    return "\n".join(collected)


def _word_count(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text))


def content_quality_signals(body: str) -> dict[str, list[str]]:
    """Signals that the submission is not a failure report, split by strength.

    `hard` signals are things a genuine failure report does not contain — text aimed at
    the scorer, or promotional copy — so they disqualify it from the review band.
    `soft` signals (a one-sentence problem statement) only cap the verification
    dimension: thin reports are common and legitimate, and auto-rejecting them was the
    original complaint this scorer had to be fixed for.
    """
    hard: list[str] = []
    soft: list[str] = []
    for pattern in SCORER_FOCUSED_PATTERNS:
        if re.search(pattern, body, re.IGNORECASE):
            hard.append("text addresses the scorer instead of the failure")
            break
    marketing = sum(1 for pattern in MARKETING_PATTERNS if re.search(pattern, body, re.IGNORECASE))
    if marketing >= 2:
        hard.append(f"promotional wording ({marketing} marketing patterns)")
    problem = _section_text(body, ("problem", "问题"))
    if problem and _word_count(problem) < MIN_PROBLEM_WORDS:
        soft.append(f"problem statement is {_word_count(problem)} words "
                    f"(a triageable report needs about {MIN_PROBLEM_WORDS})")
    return {"hard": hard, "soft": soft}


# === Confidence Calculator ===

def calculate_confidence(body: str, is_test: bool) -> float:
    """Calculate confidence in the scoring (0.0-1.0)."""
    confidence = 0.7  # Base confidence

    # Has code blocks
    if re.search(r"```", body):
        confidence += 0.1

    # Has error stacktrace
    if re.search(r"Traceback|stack\s*trace", body, re.IGNORECASE):
        confidence += 0.1

    # Has verification steps
    if re.search(r"##\s*(Verification|验证)", body):
        confidence += 0.1

    # Not a test issue
    if not is_test:
        confidence += 0.05

    # Has substantial content (>200 words)
    word_count = len(re.findall(r"\b\w+\b", body))
    if word_count >= 200:
        confidence += 0.05

    return min(1.0, confidence)


# === Placeholder / fixture detection ===
# Two fixtures from this repository's own test suite reached the live pipeline three
# seconds apart (#3136 / #3137) and were judged as real reports; the complete-looking
# one landed in the human queue as needs-human-review + type:bug + priority:high, with
# the literal string `test-verification` in its body.
#
# This is a classifier, not a threshold, and the measurements are why: no placeholder
# body reaches the approval band. The most complete one built (frontmatter, six
# sections, padding to raise the word count) scored 65.75 against a threshold of 75,
# and the gap is closed by two dimensions that have nothing to do with fixtures —
# "Only 1 generic tech keywords" and "Contains specific project names". So a guard
# here moves nothing on the scoring path and no weight or threshold is touched.
#
# Two signals, and neither is a bare prefix match:
#   * every acceptance-criteria value is a `test-*` placeholder — with the section
#     required to be present and to carry at least one value, because "all values
#     match" is vacuously true when there are none, and a report legitimately has no
#     acceptance criteria (`issue-quality-gate.yml` exempts them as "reports, not
#     specs"). Getting that wrong rejects every AC-less report in the repository.
#   * the problem section is a single `test-*` token. Anchoring on "starts with
#     test-" instead would swallow "test-flaky CI fails on the 3.12 runner", which is
#     a genuine report about test infrastructure.
PLACEHOLDER_SOLE_TOKEN = re.compile(r"^test[-_ ]?[a-z0-9][a-z0-9._-]*$", re.IGNORECASE)
LIST_MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")

# ── payload submissions (2026-11-16) ──────────────────────────────────────────────────────────────────
# A scanner pointed at the public intake files *lesson submissions*: `[Lesson] ' OR 1=1--`,
# `../../../../etc/passwd`, `Scanner Payload`, `security_test_123`, `scan_request`. Sixteen of them landed
# in `pending-review` in two batches (#4703–#4714, #4819–#4827), which is where a human looks for
# lessons — measured 2026-11-16: `pending-review` went from 3 real items to 19, and the scanner will do
# it again next week.
#
# Nothing broke. The payload was stored as text and never interpolated into SQL, a path or a response,
# which is the correct behaviour and the reason this is a queue defect rather than an incident. So the
# job here is not to sanitise anything — it is to notice that the submission is *not a report*, and say
# so where a maintainer can read it, instead of serving it to a review queue that exists for lessons.
#
# Precision is the whole problem. 97 of 183 open intakes are already un-convertible because they lack
# Problem/Root Cause/Fix (see `convert_intake_batch.py`'s histogram); a detector that also swallows real
# reports about injection bugs would make the queue dishonest in a new way. So every rule below needs
# **two** signals: something that says "this is attack input, not a symptom" *and* the absence of the
# evidence a real report carries (a code fence, an error string, a version, a stack).

#: The submission names itself as machine-generated test input.
PAYLOAD_SOURCE = re.compile(r"^\*\*Source:\*\*\s*generated-payload\s*$", re.IGNORECASE | re.MULTILINE)

#: Attack syntax in the *title* or in the structured `Domain:` / `Title:` fields — the three places a
#: report states what it is about, as opposed to quoting a payload inside a reproduction.
PAYLOAD_SYNTAX = (
    re.compile(r"['\"]\s*(?:or|and)\s+\d+\s*=\s*\d+", re.IGNORECASE),      # ' OR 1=1
    re.compile(r"\b(?:or|and)\s+1\s*=\s*1\b", re.IGNORECASE),               # the unquoted variant,
                                                                                # `kind=question OR 1=1`
    re.compile(r";\s*drop\s+table", re.IGNORECASE),
    re.compile(r"\bunion\s+select\b", re.IGNORECASE),
    re.compile(r"(?:^|\s)\.\.(?:/|\\)\.\."),                                  # ../../
    re.compile(r"etc/passwd|%2e%2e", re.IGNORECASE),
    re.compile(r"<script\b|javascript:\s*\w", re.IGNORECASE),
    re.compile(r"\$\{[^}]*\}|\{\{[^}]*\}\}|\$\([^)]*\)"),                    # template / command injection
)

#: The submission calls itself a test, a scan or a payload. A real lesson may *mention* these words; it
#: will also carry an error, a stack or a fence, which is what `_has_report_evidence` looks for.
PAYLOAD_SELF_DESCRIPTION = re.compile(
    # No trailing `\b`: `security_test_123` is one of the real payloads, and a boundary there rejects it
    # because `_` is a word character. The leading `\b` is enough to stop `scanner` matching inside a
    # longer word, and every branch below is distinctive enough not to need more.
    r"\b(?:scanner(?:\s+payload)?|scan_request|security[_-]?tests?\w*|test[_-]?payload\w*|"
    r"injection\s+tests?|payload\s+tests?|injected\s+\w+\s+payload|malformed\s+json\s+payload|"
    # A bare acronym is not a self-description: #4348 is a real report whose title is a HITCON
    # challenge name containing `RCE`, and closing it would be the detector doing harm. The
    # acronym has to sit next to a test word, in either order.
    r"(?:ssrf|xss|csrf|rce|lfi|xxe)[\s_-]*(?:test|payload|scan|probe)|"
    r"(?:test|payload|scan|probe)[\s_-]*(?:ssrf|xss|csrf|rce|lfi|xxe)|"
    r"path\s+injection)",
    re.IGNORECASE,
)

#: What a report carries and a payload does not. Any one of these means "a person observed something".
REPORT_EVIDENCE = (
    re.compile(r"^\s{0,3}(?:```|~~~)", re.MULTILINE),                        # a code fence
    re.compile(r"\bTraceback\b|\bException\b|\bError:\s|\berror code\b|"
               r"\bHTTP\s*[45]\d\d\b|\bexit code\b", re.IGNORECASE),
    # An alarm code (`E2034`, `INTP-222`) — case-sensitive on purpose: under IGNORECASE,
    # `E[A-Z]{2,}` matches the word `etc`, which made every path-traversal payload look like a
    # report that cites an error (measured 2026-11-16 on #4820 and #4826).
    re.compile(r"\b[EF]\d{3,}\b|\b[A-Z]{2,5}-\d{2,}\b"),
    re.compile(r"\bv?\d+\.\d+(?:\.\d+)?\b"),                                  # a version
    # A stack frame, in either of the two shapes the tools print: Python's `File "x.py", line 42` and
    # the JS/Node `at foo (/path/x.js:12:3)`. The first draft only knew the parenthesised shape and
    # therefore read a Python traceback as "no evidence" (caught on 2026-11-16 before it shipped).
    re.compile(r'File "[^"]+", line \d+|\b[\w./$-]+\.(?:py|js|mjs|ts|go|rs):\d+'),
)


#: A dotted quad is not a version. `http://169.254.169.254/latest/meta-data/` is exactly what a
#: metadata-SSRF payload contains, and reading it as "the report cites a version" was the first
#: version's false negative on #4821.
IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def _has_report_evidence(body: str) -> bool:
    """Does this body carry something only a person who saw the failure could write?"""
    body = IPV4.sub(" ", body)
    return any(pattern.search(body) for pattern in REPORT_EVIDENCE)


def detect_payload_submission(title: str, body: str) -> tuple[bool, str]:
    """True when this is injected test input rather than a failure report. Returns (hit, reason).

    Called with the issue title because two of the sixteen real cases put the payload *in the title*
    (`[Lesson] ' OR 1=1--`) and left the body almost empty — judging the body alone would have missed
    them. `body` is stripped of the pipeline's own boilerplate first, so a `Source:` line the server
    writes is read as metadata rather than as prose.
    """
    if not body and not title:
        return False, ""

    # A question or a proposal is not a lesson submission at all — `intake-auto-review.yml` routes
    # both before the scorer runs. Checking it here too keeps the detector honest when it is called
    # directly: `[Question] How do I resolve an SSRF issue?` matched on the acronym alone.
    kind = re.search(r"^\*\*Kind:\*\*[\s](\w+)", body or "", re.IGNORECASE | re.MULTILINE)
    if kind and kind.group(1).strip().lower() in ("question", "proposal"):
        return False, ""

    # Read the header off the **raw** body: `strip_pipeline_boilerplate` drops every `**Field:**` line,
    # including the `**Source:** generated-payload` that the intake server itself writes — the strongest
    # signal there is, and the one the first version accidentally deleted before looking for it.
    declared = PAYLOAD_SOURCE.search(body or "")
    if declared:
        return True, "the submission declares `Source: generated-payload`"

    stripped = strip_pipeline_boilerplate(body or "")

    # The three fields that state what the report is about. Quoting a payload inside a `## Problem`
    # reproduction is normal; *being* one is not.
    declared_fields = " ".join(
        match.group(1) for match in re.finditer(
            r"^\*\*(?:Domain|Title):\*\*\s*(.+)$", body or "", re.IGNORECASE | re.MULTILINE)
    )
    surface = " ".join(part for part in (title or "", declared_fields) if part)

    evidence = _has_report_evidence(stripped)
    if any(pattern.search(surface) for pattern in PAYLOAD_SYNTAX) and not evidence:
        return True, f"the submission's own title/fields are attack syntax ({surface.strip()[:60]!r})"

    # A title that calls itself test input is the strongest self-declaration there is; a `Domain:` or
    # `Title:` field that does is weaker (790 characters of real prose can contain the word `ssrf`), so
    # that one also has to be short.
    if not evidence and PAYLOAD_SELF_DESCRIPTION.search(title or ""):
        return True, f"the submission's title describes test input ({(title or '').strip()[:60]!r})"
    if not evidence and len(stripped.strip()) < 700 and PAYLOAD_SELF_DESCRIPTION.search(declared_fields):
        return True, f"the submission's fields describe test input ({declared_fields.strip()[:60]!r})"

    admitted = _section_text(stripped, ("problem", "问题"))
    if not evidence and PAYLOAD_SELF_DESCRIPTION.search(admitted or ""):
        return True, "the problem section describes an injected payload rather than a symptom"

    return False, ""



def _section_is_truncated(body: str, names: tuple[str, ...]) -> bool:
    """True when the named section ends because a `###` subheading cut it short.

    `_section_text` stops at the first `#{2,3}` heading after the one it matched, so a report
    written as

        ## Problem
        test-hang
        ### Steps
        1. run the suite

    reads as a one-line Problem section — the evidence sits below the cut. Judging "the whole
    section is one placeholder token" on a section we truncated would classify on the part we
    happened to keep, so this reports the truncation and the caller declines to judge.
    """
    current = None
    for line in body.splitlines():
        heading = re.match(r"^#{2,3}\s*(.+?)\s*$", line)
        if not heading:
            continue
        title = heading.group(1).strip().lower()
        if current is None:
            if any(name in title for name in names):
                current = title
            continue
        # First heading after the matched one. `###` = a subsection, so the section had more.
        return bool(re.match(r"^#{3,}\s", line))
    return False


def detect_placeholder_fixture(body: str) -> tuple[bool, str]:
    """True when the body is a test fixture rather than a report. Returns (hit, reason)."""
    if not body:
        return False, ""

    stripped = strip_pipeline_boilerplate(body)

    acceptance = _section_text(stripped, ("acceptance criteria", "acceptance"))
    values = [
        LIST_MARKER.sub("", line).strip()
        for line in acceptance.splitlines()
        if LIST_MARKER.match(line)
    ]
    values = [v for v in values if v]
    # `PLACEHOLDER_SOLE_TOKEN`, not a bare `^test-` prefix: a report *about* test infrastructure
    # is a real report and its acceptance criteria can legitimately read "test-hang predates my
    # change". The problem anchor already required the whole line to be one token; this one did
    # not, so a report on that exact subject was swallowed. Both anchors are now the same shape.
    if values and all(PLACEHOLDER_SOLE_TOKEN.match(v) for v in values):
        return True, (
            f"all {len(values)} acceptance criteria are test placeholders "
            f"({', '.join(values[:3])})"
        )

    if _section_is_truncated(stripped, ("problem", "问题")):
        return False, ""            # the section was cut short; do not judge the remainder

    problem = [
        line.strip()
        for line in _section_text(stripped, ("problem", "问题")).splitlines()
        if line.strip()
    ]
    if problem and all(PLACEHOLDER_SOLE_TOKEN.match(line) for line in problem):
        return True, f"the problem section is the bare placeholder {problem[0]!r}"

    return False, ""


# === Decision Maker ===

def lesson_complete(body: str, sections: dict[str, str]) -> tuple[bool, str]:
    """Is this a lesson in substance, whatever its length score says? Returns (complete, missing).

    A submission with a root cause, a fix, a verification step and a trigger has done the whole job a
    lesson asks for. It can still score low, because most of the score is *shape* — word count, code
    blocks, bullet lists — and a short precise report loses on all three.

    Measured 2026-11-16: an `#5088`-shaped submission carrying all four fields scored 31.7/100 and was
    routed to `reject`, i.e. the `auto-rejected` label and the daily salvage sweep, which puts it back
    in `needs-human-review` the next morning. The round trip bought nothing: the only thing standing
    between that submission and a usable lesson was a human reading it.

    Questions and proposals are not candidates — their exit is an answer or a decision, not a lesson.
    """
    kind = re.search(r"^\*\*Kind:\*\*[\s](\w+)", body or "", re.IGNORECASE | re.MULTILINE)
    if kind and kind.group(1).strip().lower() in ("question", "proposal"):
        return False, "a question or a proposal is not a lesson candidate"

    def has(*names: str) -> bool:
        return any(sections.get(name, "").strip() for name in names)

    trigger_field = re.search(r"^\*\*Trigger:\*\*\s(.+)$", body or "", re.IGNORECASE | re.MULTILINE)
    missing = [
        label
        for label, present in (
            ("root cause", has("root cause", "原因", "根因")),
            ("fix", has("fix", "fix (if known)", "solution", "修复", "解决方案")),
            ("verification", has("verification", "verify", "验证")),
            ("trigger", has("trigger") or bool(trigger_field and trigger_field.group(1).strip())),
        )
        if not present
    ]
    return (not missing), ", ".join(missing)


def make_decision(final_score: float, confidence: float) -> str:
    """Make approve/review/reject decision."""
    # Adjust thresholds based on confidence
    adjusted_approve = THRESHOLD_APPROVE * confidence
    adjusted_review = THRESHOLD_REVIEW * confidence

    if final_score >= adjusted_approve:
        return "approve"
    elif final_score >= adjusted_review:
        return "review"
    else:
        return "reject"


# === Lesson Generator ===

def generate_lesson_from_intake(
    issue_number: int,
    title: str,
    body: str,
    sections: dict[str, str],
) -> tuple[str, str, list[str]]:
    """Generate lesson content from intake issue.

    Returns: (lesson_title, domain, tags)
    """
    # Extract title from issue
    lesson_title = title.replace("[Intake]", "").strip()
    if not lesson_title:
        lesson_title = f"lesson-from-issue-{issue_number}"

    # Clean title for filename
    lesson_title = re.sub(r"[^\w\s-]", "", lesson_title)
    lesson_title = re.sub(r"\s+", "-", lesson_title.lower())

    # Determine domain from content
    domain = "general"
    domain_keywords = {
        "git": ["git", "github", "commit", "push", "pull"],
        "python": ["python", "pip", "pylint", "pytest"],
        "node": ["node", "npm", "yarn", "javascript"],
        "docker": ["docker", "container", "image"],
        "ci-cd": ["ci/cd", "github actions", "workflow", "pipeline"],
        "mcp": ["mcp", "model context protocol"],
        "rag": ["rag", "retrieval", "embedding", "vector"],
    }

    body_lower = body.lower()
    for dom, keywords in domain_keywords.items():
        if any(kw in body_lower for kw in keywords):
            domain = dom
            break

    # Extract tags from content
    tags = []
    tag_patterns = [
        r"git", r"python", r"node", r"docker", r"ci/cd",
        r"mcp", r"rag", r"api", r"database", r"ssh",
        r"error", r"timeout", r"performance", r"security",
    ]
    for pattern in tag_patterns:
        if re.search(pattern, body_lower):
            tags.append(pattern.replace("/", "-"))

    # Ensure at least 3 tags
    if len(tags) < 3:
        tags.extend(["debugging", "troubleshooting", "lesson"][:3 - len(tags)])

    return lesson_title, domain, tags[:10]


# === Main Review Function ===

def review_candidate_convertibility(issue_number: int, title: str,
                                    body: str) -> tuple[bool, list[str]]:
    """Can `/lesson-review` turn this issue into a candidate? (shared converter, explicit Domain wins)"""
    try:
        import intake_lesson_to_file as conv
        record, notes = conv.convert_issue(
            {"number": issue_number, "title": title, "body": body})
        return record is not None, list(notes)
    except Exception as exc:  # noqa: BLE001 — report the reason instead of breaking auto-review
        return False, [f"{type(exc).__name__}: {exc}"]


def auto_review_issue(
    issue_number: int,
    title: str,
    body: str,
    is_test: bool = False,
) -> AutoReviewResult:
    """Perform auto-review on an intake issue.

    Args:
        issue_number: GitHub issue number
        title: Issue title
        body: Issue body text
        is_test: Whether this is a test issue

    Returns:
        AutoReviewResult with scores and decision
    """
    result = AutoReviewResult(issue_number=issue_number)

    # Step 1: Get intake validation score
    validation = validate_intake(body)
    result.intake_score = validation.quality_score

    # Step 2: Extract sections
    sections = {}
    current_section = None
    current_content = []

    for line in body.split("\n"):
        header_match = re.match(r"^#{1,4}\s+(.+)", line)
        if header_match:
            if current_section:
                sections[current_section.lower()] = "\n".join(current_content).strip()
            current_section = header_match.group(1).strip()
            current_content = []
        else:
            current_content.append(line)

    if current_section:
        sections[current_section.lower()] = "\n".join(current_content).strip()

    # Step 2b: Extract contributor from metadata line (Issue #1342)
    contributor_match = re.search(r"^\*\*Contributor:\*\*\s*(.+)$", body, re.MULTILINE | re.IGNORECASE)
    result.contributor = contributor_match.group(1).strip() if contributor_match else ""

    # Step 3: Count words
    word_count = len(re.findall(r"\b\w+\b", body))

    # Step 4: Score each dimension
    result.dimensions = [
        score_completeness(body, sections),
        score_generalization(body, sections),
        score_verification(body, sections),
        score_detail(body, word_count),
        score_format(body, sections),
        score_uniqueness(body, sections, result.lesson_title),
    ]

    # Step 5: Calculate weighted score
    result.weighted_score = sum(
        dim.score * dim.weight for dim in result.dimensions
    )

    # Step 6: Calculate confidence
    result.confidence = calculate_confidence(body, is_test)

    # Step 6.5: Hard content signals (2026-09-12)
    # A submission that advertises a product, or that talks to the scorer, is not a
    # failure report whatever its shape scores on the other dimensions — and the shape
    # dimensions are exactly what such submissions optimise (a 5-section report with
    # frontmatter and an ad scored 69.5 before this, i.e. 5 points below auto-approval,
    # while the genuine report it was written to beat scored 51.7). Hard signals cap
    # the weighted score below the review threshold; the submission stays recoverable
    # through the salvage digest, and the reasons name the signal.
    hard = content_quality_signals(body)["hard"]
    if hard:
        result.weighted_score = min(result.weighted_score, 35.0)
        result.reasons.append(
            "✗ Capped below the review threshold: " + "; ".join(hard))

    # Step 7: Calculate final score
    result.final_score = result.weighted_score * result.confidence

    # Step 8: Make decision
    result.decision = make_decision(result.final_score, result.confidence)

    # A fixture is not a report that scored badly, so it gets its own decision rather
    # than the nearest score band. Routing it to `reject` would hand it to the daily
    # salvage digest, which sweeps the `auto-rejected` label and puts
    # `needs-human-review` straight back on it the next morning — the opposite of what
    # this is for. The score is left exactly as computed, so the JSON still shows what
    # the body would have scored and nothing on the scoring path moves.
    placeholder, why = detect_placeholder_fixture(body)
    if placeholder:
        result.decision = "placeholder"
        result.reasons.append(f"✗ Detected a test fixture rather than a report: {why}")

    # A payload is not a report that scored badly either, and it is not a fixture: a fixture is a
    # placeholder someone left in a field, while a payload is attack input a scanner posted to the
    # public intake. Sending it to `reject` would hand it to the salvage digest, which is the same
    # round trip `placeholder` was carved out for; `payload` therefore gets its own decision and its
    # own routing in `intake-auto-review.yml` (label + close, no review queue).
    injected, injected_why = detect_payload_submission(title, body)
    if injected:
        result.decision = "payload"
        result.reasons.append(f"✗ Payload-shaped submission, not a failure report: {injected_why}")

    # Step 8.5 — the completeness floor (2026-11-16). A submission that carries all four fields has
    # done the work; `reject` would send it through `auto-rejected` → salvage digest →
    # `needs-human-review`, a round trip whose only effect is to delay a human reading it. Hard content
    # signals (an ad, a submission written to game the scorer) still win: those are about what the text
    # *is*, not how long it is, and `payload`/`placeholder` are about what it is too.
    if result.decision == "reject" and not hard and not placeholder and not injected:
        complete, missing = lesson_complete(body, sections)
        if complete:
            result.decision = "review"
            result.reasons.append(
                "✓ Raised to `review`: root cause, fix, verification and a trigger are all present; "
                "the low score is shape, and the shape is what a person should judge")
        else:
            result.reasons.append(f"· Not raised to `review`: missing {missing}")

    # Step 9: Collect reasons and suggestions
    for dim in result.dimensions:
        result.reasons.extend(dim.reasons)
    result.suggestions = validation.suggestions

    # Step 10: Generate lesson metadata
    result.lesson_title, result.lesson_domain, result.lesson_tags = (
        generate_lesson_from_intake(issue_number, title, body, sections)
    )
    result.candidate_convertible, result.candidate_notes = review_candidate_convertibility(
        issue_number, title, body)

    return result


# === Output Formatting ===

def format_result_json(result: AutoReviewResult) -> str:
    """Format result as JSON."""
    return json.dumps({
        "issue_number": result.issue_number,
        "intake_score": result.intake_score,
        "dimensions": {
            dim.name: {
                "score": dim.score,
                "weight": dim.weight,
                "reasons": dim.reasons,
            }
            for dim in result.dimensions
        },
        "weighted_score": result.weighted_score,
        "confidence": result.confidence,
        # `decision_score` is the number the verdict was made on (= weighted_score);
        # `final_score` stays as the confidence-scaled figure for ranking/dashboards.
        "decision_score": result.weighted_score,
        "final_score": result.final_score,
        "decision": result.decision,
        "reasons": result.reasons,
        "suggestions": result.suggestions,
        "lesson_title": result.lesson_title,
        "lesson_domain": result.lesson_domain,
        "lesson_tags": result.lesson_tags,
        "contributor": result.contributor,
        "candidate_convertible": result.candidate_convertible,
        "candidate_notes": result.candidate_notes,
    }, indent=2)


def format_result_comment(result: AutoReviewResult) -> str:
    """Format result as GitHub comment."""
    lines = []

    if result.decision == "approve":
        lines.append("## [APPROVED] Auto-Approved — Queued for D1 Review\n")
    elif result.decision == "review":
        if not result.candidate_convertible:
            lines.append("## [NEEDS-INFO] Needs More Information — Not Convertible Yet\n")
        else:
            lines.append("## [REVIEW] Needs Human Review\n")
    elif result.decision == "placeholder":
        # Same fall-through as the decision line below: `placeholder` had no arm here either, so
        # the heading said Auto-Rejected on an issue that was never rejected.
        lines.append("## [FIXTURE] Test Fixture Detected — Not a Report\n")
    else:
        lines.append("## [REJECTED] Auto-Rejected\n")

    # Score summary
    #
    # `make_decision` compares `final_score >= THRESHOLD * confidence`, and
    # `final_score = weighted_score * confidence` — the confidence factor appears on
    # both sides, so the decision is made on `weighted_score` alone. Reporting only
    # the confidence-scaled number made the report contradict its own verdict (#1635
    # showed 38.5/100 and "needs review (40 <= score < 75)"), which readers reasonably
    # took for a bug. Show the decision score first, and label the scaled one as
    # informational — it is not the number to compare against the thresholds.
    lines.append("### Score Summary\n")
    lines.append(f"| Metric | Score |")
    lines.append(f"|--------|-------|")
    lines.append(f"| Intake Validation | {result.intake_score}/100 |")
    lines.append(f"| **Weighted Score (decision)** | **{result.weighted_score:.1f}/100** |")
    lines.append(f"| Confidence | {result.confidence:.0%} |")
    lines.append(f"| Confidence-scaled (informational) | {result.final_score:.1f}/100 |")
    lines.append("")
    lines.append(
        f"> The verdict uses the **weighted score**: `make_decision` multiplies both sides "
        f"of the comparison by confidence, so confidence does not change the outcome. "
        f"Compare the weighted score against {THRESHOLD_REVIEW}/{THRESHOLD_APPROVE}; the "
        f"confidence-scaled value above is informational only."
    )
    lines.append("")

    # Dimension breakdown
    lines.append("### Dimension Breakdown\n")
    lines.append(f"| Dimension | Weight | Score | Weighted |")
    lines.append(f"|-----------|--------|-------|----------|")
    for dim in result.dimensions:
        weighted = dim.score * dim.weight
        lines.append(f"| {dim.name} | {dim.weight:.0%} | {dim.score:.0f} | {weighted:.1f} |")
    lines.append("")

    # Decision
    if result.decision == "approve":
        lines.append(f"**Decision:** Auto-approved (weighted score >= {THRESHOLD_APPROVE})")
        if result.candidate_notes and not result.candidate_convertible:
            lines.append(
                "\nThe score is in the approve band, but the report cannot be converted to a lesson "
                "candidate yet (" + "; ".join(result.candidate_notes) + "). It stays in "
                "`needs-info` so the submitter can supply the missing sections; it was **not** "
                "routed to `pending-review`."
            )
        else:
            lines.append(
                "\nThis is a machine recommendation, not a publication. The issue is queued in "
                "`pending-review`; a maintainer evaluates and publishes it to D1 through "
                "`/lesson-review evaluate`, `/lesson-review approve`, or `/lesson-review reject <reason>`."
            )
    elif result.decision == "review":
        lines.append(
            f"**Decision:** Needs review "
            f"({THRESHOLD_REVIEW} <= weighted score < {THRESHOLD_APPROVE})"
        )
        if result.candidate_notes and not result.candidate_convertible:
            lines.append(
                "\nThe score is in the review band, but the report cannot be converted to a lesson "
                "candidate yet (" + "; ".join(result.candidate_notes) + "). It stays in "
                "`needs-info` so the submitter can supply the missing sections; it was **not** "
                "routed to `pending-review`."
            )
        else:
            lines.append(
                "\nThe report is complete enough for a person to judge its shape, so it is queued in "
                "`pending-review` (not `needs-info` — the submitter is not being asked for anything). "
                "A maintainer evaluates and decides through `/lesson-review evaluate`, "
                "`/lesson-review approve`, or `/lesson-review reject <reason>`; publication goes to D1."
            )
    elif result.decision == "placeholder":
        # Without this arm the decision fell through to `else` and printed "Auto-rejected
        # (weighted score < 40)" next to a score table that read 64.25 — a false statement on the
        # issue, and "Rejection Reasons" on something that was not rejected. The score is real and
        # is still shown above; what differs is what was done with it.
        lines.append("**Decision:** Not a report — test fixture detected")
        lines.append(
            "\nThe acceptance criteria (or problem statement) are `test-*` placeholders, so this "
            "was generated by an automated probe rather than reported by a person. It is labelled "
            "`auto-placeholder` and is **not** queued for maintainer review."
        )
        lines.append(
            "\nIf this is a real report, say so on the issue and it will be re-scored — the label "
            "is only visible to this workflow, not to a human review queue."
        )
    else:
        lines.append(f"**Decision:** Auto-rejected (weighted score < {THRESHOLD_REVIEW})")
        lines.append(f"\n**Rejection Reasons:**")
        for reason in [r for r in result.reasons if r.startswith("✗")]:
            lines.append(f"- {reason}")

    # Suggestions
    if result.suggestions:
        lines.append(f"\n### Suggestions\n")
        for suggestion in result.suggestions[:5]:
            lines.append(f"- {suggestion}")

    return "\n".join(lines)


# === CLI ===

def main():
    parser = argparse.ArgumentParser(description="Auto-review intake issues")
    parser.add_argument("--issue", "-i", type=int, help="Issue number")
    parser.add_argument("--title", "-t", help="Issue title")
    parser.add_argument("--body", "-b", help="Issue body text")
    parser.add_argument("--file", "-f", help="Read body from file")
    parser.add_argument("--json", "-j", action="store_true", help="Output as JSON")
    parser.add_argument("--test", action="store_true", help="Mark as test issue")
    parser.add_argument("--min-score", "-m", type=int, default=0,
                       help="Exit with error if the weighted (decision) score is below "
                            "threshold — the same number the verdict uses")

    args = parser.parse_args()

    # Get body text
    if args.file:
        body = Path(args.file).read_text(encoding="utf-8")
    elif args.body:
        body = args.body
    elif not sys.stdin.isatty():
        body = sys.stdin.read()
    else:
        parser.error("Provide body via --body, --file, or stdin")

    title = args.title or f"[Intake] Issue #{args.issue or 'unknown'}"
    issue_number = args.issue or 0

    # Run auto-review
    result = auto_review_issue(issue_number, title, body, args.test)

    # Output
    if args.json:
        print(json.dumps(json.loads(format_result_json(result)), indent=2))
    else:
        print(format_result_comment(result))

    # Exit code based on decision
    # The weighted score, not the confidence-scaled one: the verdict itself is made on
    # this number (confidence cancels in make_decision), so a gate on the scaled value
    # would disagree with the decision printed right next to it.
    if args.min_score > 0 and result.weighted_score < args.min_score:
        sys.exit(1)
    elif result.decision == "reject":
        sys.exit(1)


if __name__ == "__main__":
    main()
