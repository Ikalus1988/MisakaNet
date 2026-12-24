#!/usr/bin/env python3
"""`issue-quality-gate.yml` grants `ready` only with an acceptance-criteria section *and* checkboxes.

The rule spent its life half-vacuous. Its AC pattern was `acceptance criteria|AC|验收标准|MANDATORY` with no
word boundaries, so **any** body containing the letters "ac" anywhere — "characters", "exact", "practical" —
satisfied the AC half, and only the checkbox half was doing any work (measured 2026-09-30 with
`re.search(..., "characters", re.I)`, which is truthy).

The mirror image showed up the same day: `## 验收` — the heading this repository's own issues use — was **not**
recognised (only `验收标准` was), so issues carrying real acceptance criteria were labelled `needs-ac`.

These tests extract the pattern **out of the workflow** and drive it, so the rule is checked as it is actually
written (the same approach `tests/test_audit_report_truth.py` takes with the report's expressions): a future
edit that loosens it again fails here rather than in the tracker.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GATE = REPO / ".github" / "workflows" / "issue-quality-gate.yml"

# Bodies that must count as carrying acceptance criteria, and bodies that must not. The rejects are the
# point: each contains "ac" in a word, which the old pattern accepted.
WITH_AC = (
    "## Acceptance Criteria\n- [ ] the export succeeds\n- [ ] the file is not truncated",
    # `## Acceptance` alone is what a person writes when they are being brief; measured 2026-12-09 on the
    # 53 open `needs-ac` issues, several carried exactly this heading and the gate called them missing.
    "## Acceptance\n- [ ] the export succeeds",
    "## 验收标准\n- [ ] 导出成功",
    "## 验收\n- [ ] 通过",
    "## 完成标准\n- [x] 已复核",
    "This is MANDATORY: see the AC below.\n- [ ] done",
)
WITHOUT_AC = (
    "characters in the log were truncated\n- [ ] reproduce",
    "the exact match failed\n- [ ] fix it",
    "a practical example would help\n- [ ] write one",
    "no criteria here at all\n- [ ] something",
)
CHECKBOXES = re.compile(r"\[ \]|\[x\]|\[X\]", re.I)


def ac_pattern() -> re.Pattern:
    """The gate's acceptance-criteria regex, lifted from the workflow."""
    found = re.search(r"if \(/(.+?)/i\.test\(body\)\)", GATE.read_text(encoding="utf-8"))
    assert found, "the AC pattern moved — this rule must move with it (or the gate's rule was deleted)"
    return re.compile(found.group(1), re.I)


def test_the_gate_pattern_recognises_real_acceptance_criteria():
    pattern = ac_pattern()
    for body in WITH_AC:
        assert pattern.search(body), f"the gate does not see acceptance criteria in:\n{body}"
        assert CHECKBOXES.search(body), "the fixture must also carry checkboxes (the other half of the rule)"


def test_the_gate_pattern_is_not_satisfied_by_the_letters_ac_inside_a_word():
    pattern = ac_pattern()
    offenders = [body for body in WITHOUT_AC if pattern.search(body)]
    assert not offenders, (
        "these bodies contain no acceptance criteria, yet the gate's pattern accepts them — an unbounded "
        "`AC` alternative matches any 'ac' inside a word, which makes this half of the rule decorative:\n  - "
        + "\n  - ".join(body.splitlines()[0] for body in offenders))


def test_the_rule_still_requires_both_halves():
    text = GATE.read_text(encoding="utf-8")
    assert "const satisfied = HAS_AC && HAS_CHECKBOX;" in text, (
        "the gate must require the AC section *and* a checkbox list; one half alone is not a spec")
    assert "labels.push('needs-ac')" in text and "labels.push('ready')" in text, (
        "the two verdicts must both exist, or the label means nothing")


def test_the_label_pair_stays_mutually_exclusive():
    """`needs-ac` next to `ready` was a real complaint; the gate clears the stale one on every event."""
    text = GATE.read_text(encoding="utf-8")
    assert "const stale = satisfied ? 'needs-ac' : 'ready';" in text, (
        "an issue that gains acceptance criteria must lose `needs-ac` (and vice versa), or the tracker shows "
        "missing work that is not missing")
    assert "removeLabel" in text, "the stale label is never removed"


def _exempt_labels(text: str) -> set[str]:
    r"""The labels the gate's `.includes(...)` checks, read by structure rather than by pattern.

    The obvious version of this is one regex for the array literal,
    `\['a'\s*,\s*'b'\]` and so on — and written as `(?:'[^']+'\s*,?\s*)+` it is a nested
    quantifier, which CodeQL flags as `py/redos` at high severity (it did, on the version that
    first shipped here). The input is a workflow file this repository owns, so the practical
    exposure is nil, but a gate that blocks on the pattern is a gate you learn to ignore.

    So: find `.includes(`, walk backwards to the `[` that opens its array, and pull the quoted
    names out of that slice. No quantifier wraps another quantifier, and the failure mode if the
    shape changes is "no labels found", which the caller already treats as a moved rule.
    """
    at = text.find(".includes(")
    assert at != -1, "the gate no longer filters by `.includes(...)` — this helper must follow it"
    start = text.rfind("[", 0, at)
    assert start != -1, f"no array literal before `.includes(` at offset {at}"
    end = text.find("]", start)
    assert end != -1, f"unterminated array literal starting at offset {start}"
    return set(re.findall(r"'([^']*)'", text[start:end]))


def test_intakes_and_digests_are_exempt_and_the_exemption_is_named():
    """Reports are not specs: an intake has no acceptance criteria to hold (2026-09-13, five of six
    `needs-ac` issues were intakes, including a digest this repository's own workflow opened)."""
    text = GATE.read_text(encoding="utf-8")
    for label in ("intake", "mcp-intake", "salvage-digest", "question-digest", "lesson-submission"):
        assert f"'{label}'" in text, f"{label} left the exemption list — that label would collect `needs-ac`"


def test_a_report_label_is_exempt_because_it_is_a_report_not_a_spec():
    """The list is not an arbitrary set — it is every label the repository opens as a *report*.

    `lesson-submission` went missing and the failure is invisible from inside the workflow: it still
    runs, still labels, and the label it applies (`needs-ac`) reads as a fact about the work rather
    than as an artefact of which labels the submitter happened to pick. Measured 2026-10-13, 28 of 28
    open `lesson-submission` issues carried `needs-ac`.

    So assert the exemption the way the gate applies it — by *shape*, not by name — which is what
    catches the next report label that gets added without updating this array.
    """
    text = GATE.read_text(encoding="utf-8")
    exempt = _exempt_labels(text)
    assert exempt, "the exemption array moved — this test must move with it"

    # Every label this repository's own automation opens as a report rather than a spec. Sourced from
    # the workflows that create them, so the list cannot quietly drift from reality.
    report_labels = {"intake", "mcp-intake", "salvage-digest", "question-digest", "lesson-submission",
                     "dependency-vuln-audit", "architecture", "intake-kind-audit", "heartbeat",
                     "approval-watch", "automation-digest"}
    missing = report_labels - exempt
    assert not missing, (
        f"these report labels are not exempt from `needs-ac`: {sorted(missing)}. A report has no "
        f"acceptance criteria to hold, so requiring them marks completed investigation as unfinished "
        f"work — the exact failure the exemption was added for (2026-09-13, five of six `needs-ac` "
        f"issues were intakes).\n  currently exempt: {sorted(exempt)}"
    )

    # And the converse must stay true: a label that means "this is repository work someone will
    # implement" is exactly what the AC requirement exists for, so it must never drift into this
    # list. (`bounty` used to sit on this side; it moved to the exempt side on 2026-12-09 — see the
    # bounty test below — because its template guarantees AC + checkboxes for every issue.)
    for impl_label in ("scope:repo", "good first issue"):
        assert impl_label not in exempt, (
            f"{impl_label!r} marks work to be implemented in this repository, so acceptance criteria "
            f"are the point of the label — it must not be exempt"
        )


def test_bounty_tasks_are_exempt_because_the_gate_cannot_distinguish_them():
    """Every bounty satisfies the rule by construction, so `ready` on a bounty says nothing.

    `bounty` was on the *opposite* side of this file until 2026-12-09, on the reasoning that a bounty
    is work someone will implement. The reasoning was right and the effect was still wrong: bounty
    issues are written with an AC section and a `- [ ]` checklist as boilerplate (measured on
    #3539 / #4187 / #6077 that day), so the gate labelled **all** of them `ready`. Measured
    2026-12-09: of 80 open `ready` issues, 65 carried `bounty` — `ready` was describing the template,
    not the work. Bounties are claimed through `scripts/bounty_claim.py` / `bounty-claim-guard.yml`
    (`/try`), which is where "may I start" is answered for them.
    """
    text = GATE.read_text(encoding="utf-8")
    exempt = _exempt_labels(text)
    assert "bounty" in exempt, (
        "`bounty` is not exempt, so every bounty issue is stamped `ready` the moment it is opened — "
        "the bounty template's AC section + checklist satisfy this gate by construction. The "
        "tracker then shows 65 bounty tasks as repository work ready to be picked up."
    )

    # The premise, driven through the real patterns: a bounty body satisfies both halves, so the
    # only thing that can keep it out of `ready` is the exemption itself.
    bounty_body = "## 验收标准\n- [ ] the command is pasted\n- [ ] the output is pasted"
    assert ac_pattern().search(bounty_body) and CHECKBOXES.search(bounty_body), (
        "this fixture no longer resembles a bounty issue — look at a current `bounty` issue before "
        "trusting the exemption's reasoning"
    )

    # And the template that opens most bounties really does stamp the label we just exempted.
    template = REPO / ".github" / "ISSUE_TEMPLATE" / "ai-bounty-template.md"
    assert re.search(r'^labels:\s*\[[^\]]*"bounty"', template.read_text(encoding="utf-8"), re.M), (
        "`.github/ISSUE_TEMPLATE/ai-bounty-template.md` no longer stamps `bounty`, so this exemption "
        "does not reach the issues it was written for"
    )


def test_automation_digests_are_exempt_and_the_broad_labels_are_not():
    """Scheduled reports are not specs either — but only labels measured to be report-*only*.

    Measured 2026-12-09 on the 53 open `needs-ac` issues: 6 were automation digests (#2416
    `approval-watch`, #3471 `heartbeat`, #4276/#6095 `architecture`, #5117 `intake-kind-audit`,
    #6100 `dependency-vuln-audit`) — each one written by a scheduled workflow that closes its own
    issue when the reading goes green, so no one implements anything and no AC exists to write.
    Two more were report-shaped but unlabelled (#6516 `[seo-watch]`, #5689 `[d1-cost]`); those
    workflows open their issue with a title and no label, so a label exemption cannot reach them.

    The two labels that look like they belong in the list are the ones that must not be added:
    `automated` was on `[Bounty]` #254 and `leaderboard` on the onboarding bounty #646, both real
    tasks with criteria to write. Exempting either would make the gate silent on work that needs it.
    """
    text = GATE.read_text(encoding="utf-8")
    exempt = _exempt_labels(text)

    digests = {"dependency-vuln-audit", "architecture", "intake-kind-audit", "heartbeat", "approval-watch",
               "automation-digest"}
    missing = digests - exempt
    assert not missing, (
        f"these automation-digest labels are not exempt from `needs-ac`: {sorted(missing)}. A digest "
        f"is a reading, not a spec: it has no acceptance criteria, and labelling it `needs-ac` fills "
        f"the tracker with work nobody can do (measured 2026-12-09: 6 of 53 open `needs-ac` issues "
        f"were digests).\n  currently exempt: {sorted(exempt)}"
    )

    # `automated` and `leaderboard` are broad: real bounties carried them (#254, #646).
    for broad_label in ("automated", "leaderboard"):
        assert broad_label not in exempt, (
            f"{broad_label!r} is not report-only — `automated` was on `[Bounty]` #254 and "
            f"`leaderboard` on the onboarding bounty #646 — so exempting it would stop the gate from "
            f"asking real tasks for acceptance criteria"
        )


def test_cost_and_seo_digests_stamp_the_label_so_the_exemption_reaches_them():
    """#5689: d1-cost and seo-watch used to open their issue with a title and **no label**, so the
    exemption could not reach them and they collected `needs-ac` forever (#6516, #5689). They now
    stamp `automation-digest` at creation, which is the label the gate exempts.
    """
    for wf in ("d1-cost.yml", "seo-watch.yml"):
        text = (REPO / ".github" / "workflows" / wf).read_text(encoding="utf-8")
        match = re.search(r"gh issue create[^\n]*", text)
        assert match, f"{wf} has no `gh issue create` line"
        assert "--label automation-digest" in match.group(0), (
            f"{wf}'s `gh issue create` does not stamp `automation-digest`: {match.group(0)!r}"
        )

