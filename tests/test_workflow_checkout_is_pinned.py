#!/usr/bin/env python3
"""A workflow that runs on another workflow's failure must not check out that run's code.

The alert (plugin-scanner `GITHUB_ACTIONS_UNTRUSTED_CHECKOUT`, #397/#398)
------------------------------------------------------------------------
`workflow_run` and `pull_request_target` fire with the **base repository's** token and secrets, while
the run they react to may be a fork's. Checking out "whatever the triggering run used" in that
position is the classic pwn-request shape, and the scanner reports it as soon as it sees a checkout
in such a workflow — which is why `deploy-freshness.yml` was still reported after #325/#326 pinned
its ref: the heuristic does not evaluate the `ref:` expression.

Two things are true and both are needed:

1. The **code** has to be safe — an explicit ref naming the default branch, never a head ref, never
   an expression that could resolve to one.
2. The **invariant** has to be checkable here, so the safety does not rest on a scanner we cannot
   configure: this file.

The honest way to keep the alerts closed is therefore (1) plus (2), with the alert dismissed and the
reason pointing at this test — not a dismissal on its own.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"

#: Triggers that run with the base repository's privileges.
PRIVILEGED_TRIGGERS = ("workflow_run:", "pull_request_target:")

#: `ref:` expressions that name something other than the default branch. A head ref here is the
#: defect the alert is about; the two below are the ways it gets written.
UNTRUSTED_REF = re.compile(
    r"github\.(event\.pull_request|head_ref|event\.workflow_run\.head_sha|event\.workflow_run\.head_branch)")


def _workflows() -> list[tuple[str, str]]:
    return [(path.name, path.read_text(encoding="utf-8")) for path in sorted(WORKFLOWS.glob("*.yml"))]


def _privileged() -> list[tuple[str, str]]:
    out = []
    for name, text in _workflows():
        head = text.split("jobs:", 1)[0]
        if any(trigger in head for trigger in PRIVILEGED_TRIGGERS):
            out.append((name, text))
    return out


def test_every_privileged_workflow_pins_its_checkout_to_the_default_branch() -> None:
    problems = []
    for name, text in _privileged():
        for block in re.findall(r"actions/checkout@[0-9a-f]{40}[^\n]*\n(?:.*\n)*?(?=\n\s*- name:|\n\s*- uses:|\Z)",
                                text):
            ref_line = next((line for line in block.splitlines() if "ref:" in line), "")
            # No `ref:` at all is the *base* branch under both triggers — safe, and several long-lived
            # workflows rely on it. The defect is naming a ref that belongs to the run being reacted
            # to, because that is the run a fork controls.
            if ref_line and UNTRUSTED_REF.search(ref_line):
                problems.append(f"{name}: checkout ref names a run's head — {ref_line.strip()}")
    assert not problems, (
        "a privileged workflow checks out code it did not choose: " + "; ".join(problems)
        + ". Pin `ref:` to `github.event.repository.default_branch || 'main'`.")


def test_the_two_known_pinned_workflows_are_the_only_privileged_ones() -> None:
    """If a third appears, the rule above starts applying to it before anyone remembers to look.

    `auto-merge-sweep.yml` joined on 2026-11-20 with its `workflow_run` trigger. It passes the rule
    above vacuously — it has **no `actions/checkout` at all** (it only calls `gh` and dispatches), so
    there is no ref to pin to the wrong branch. Worth stating explicitly: the reason it is safe is
    the absence of a checkout, not a promise about how it uses one.

    Two changes on 2026-12-04, both about the same mechanism: `dco-check.yml` left the privileged
    set (it was deleted — the required DCO context is the **job name** of the `DCO / Signed-off-by`
    job in `pr-checks.yml`, on `pull_request`), and `dco-context-watch.yml` joined it (it watches
    that context through `workflow_run`, and it has no checkout either — it reads check runs through
    the API).

    Two more on 2026-12-07 (#6192), the same trade in the same direction: `pr-shape-guard.yml` left
    the privileged set (deleted — every privileged run had been `startup_failure` since 2026-12-03)
    and `pr-shape-notify.yml` joined it. The notifier has **no `actions/checkout`**: it downloads one
    JSON artifact and applies it as data, so there is no ref that could be pinned to the wrong
    branch. The verdict itself stayed unprivileged, in `pr-shape.yml` on `pull_request`.

    One on 2026-12-12: `probe-pr-target.yml` joined it — a diagnostic for the same outage, deleted
    once the answer is recorded. It has **no `actions/checkout`** (one `run:` step echoing event
    fields), requests only `contents: read`, and its job is gated on the label `probe-pr-target`, so
    it cannot reach fork content even if a future edit made it want to.
    """
    names = {name for name, _ in _privileged()}
    assert names == {
        "approval-watch.yml", "auto-merge-docs.yml", "auto-merge-sweep.yml", "ci-lesson-search.yml",
        "dco-context-watch.yml", "deploy-freshness.yml", "intake-bot-demo.yml", "pr-merged-thank.yml",
        "pr-shape-notify.yml", "pr-thank-you.yml", "pr-welcome.yml", "update-badges.yml",
        # Joined 2026-12-06. A merge made by the auto-merge lane produces **no `push` run at all**
        # (measured: the lane's two merges that afternoon have zero workflow runs against their
        # shas, while a human merge in the same window has 42), so these two consumers get a
        # `workflow_run` backstop on `Auto-Merge Lessons` completing.
        #
        # Neither can check out code a fork chose: `publish-dist.yml` pins `ref: main`, and
        # `update-lessons.yml` names no `ref:` at all, which under `workflow_run` is the base
        # branch. Both also gate the job on the head repository being this one
        # (`tests/test_bot_merges_still_deploy.py`), because a fork's pull request can start the
        # workflow they listen to.
        "publish-dist.yml", "update-lessons.yml",
        # Joined 2026-12-12 (deleted with #6192): the diagnostic probe for the `pull_request_target`
        # outage. No `actions/checkout` anywhere in the file, `permissions: contents: read`, and the
        # job only starts for the label `probe-pr-target`.
        "probe-pr-target.yml",
    }, (
        f"the set of privileged workflows changed: {sorted(names)} — check each new one against the "
        "rule above, then update this list so the next reader sees the decision was made")


#: Workflows whose text matches the privileged-trigger rule while their `on:` block does not carry
def _trigger_names(text: str) -> set[str]:
    """The keys under `on:`, by structure (a comment cannot add one)."""
    head = re.split(r"^jobs:", text, maxsplit=1, flags=re.MULTILINE)[0]
    block = re.search(r"^on:\s*\n((?:[ \t]+.*\n|\n)*)", head, re.MULTILINE)
    if not block:
        return set()
    return set(re.findall(r"^  ([a-z_]+):", block.group(1), re.MULTILINE))


def test_a_workflow_that_does_not_use_the_privileged_event_does_not_name_it() -> None:
    """The scanner reads this rule off the file's *text*, so a comment that quotes the event
    recreates the alert for a workflow that cannot be exploited.

    Reported three times as #412–#414 against `pr-checks.yml`, whose only triggers are
    `pull_request` and `workflow_dispatch`: the matching identifier was in one explanatory comment
    (added by #6213, the change that *removed* the privileged trigger). The scanner's own rule has
    three clauses — the trigger appears anywhere in the text, an `actions/checkout` appears, and a
    pull-request or workflow-run head ref appears — and `pr-checks.yml` met all three while meeting
    none of them in its `on:` block.

    So the gate mirrors the scanner's clause for clause and exempts, by name, the workflows where
    the mismatch is a known false positive with the alert that was dismissed for it. Mirrored
    rather than abbreviated on purpose: a rule that is stricter than the scanner keeps files that
    would never be reported out of the repository's prose, which is the opposite of the point.
    """
    privileged = re.compile(r"\bpull_request_target\b|\bworkflow_run\s*:", re.MULTILINE)
    head_ref = re.compile(
        r"github\.event\.pull_request\.head\.(?:sha|ref)"
        r"|github\.event\.workflow_run\.head_(?:sha|branch)")
    #: Workflow name -> the dismissed alert for the same finding. Both pin `ref:` to the default
    #: branch; the scanner cannot read that, which is what the dismissal says.
    KNOWN_FALSE_POSITIVE = {
        "ci-lesson-search.yml": (
            "#384/#397 — `ref:` is the default branch; the head ref is read as a string for the "
            "search report"
        ),
    }

    offenders = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        if not privileged.search(text):
            continue
        if "actions/checkout" not in text and "git checkout" not in text:
            continue
        if not head_ref.search(text):
            continue
        if {"pull_request_target", "workflow_run"} & _trigger_names(text):
            continue  # genuinely privileged — the rule above is the one that governs it
        if path.name in KNOWN_FALSE_POSITIVE:
            continue
        offenders.append(path.name)

    assert not offenders, (
        "these workflows name a privileged trigger without having one, and the external scanner "
        "reports that as GITHUB_ACTIONS_UNTRUSTED_CHECKOUT on the file — describe the event instead "
        "of quoting it (`pull_request_target` -> \"the pull-request event whose name ends in "
        "`_target`\"): " + ", ".join(offenders))


def test_no_tracked_file_quotes_the_dynamic_execution_api_by_name() -> None:
    """The API's name as *text* is what the scanner matches — a comment that names it recreates the
    alert.

    Both test harnesses that used to call it were rewritten (#399/#400); their explanatory comments
    still contained the name, and the alert stayed open because of the prose rather than the code.
    The rule is the one `test_scanner_secret_patterns.py` already applies to token-shaped strings:
    describe the pattern, do not quote it.
    """
    # Assembled from fragments on purpose: this file is scanned too, and a literal here would make
    # the gate report itself (the same reason `test_scanner_secret_patterns.py` splits its tokens).
    interpreter = "ev" + "al"
    patterns = (interpreter + "(", "new " + "Function(")
    offenders = []
    for path in list(REPO.glob("tests/**/*.py")) + list(REPO.glob("workers/**/*.mjs")) + list(
            REPO.glob("scripts/**/*.py")):
        text = path.read_text(encoding="utf-8")
        for pattern in patterns:
            if pattern in text:
                offenders.append(f"{path.relative_to(REPO)}: {pattern!r}")
    assert not offenders, (
        "files quote the dynamic-execution API literally, which an external scanner reports as a "
        "finding regardless of how it is used: " + ", ".join(offenders))
