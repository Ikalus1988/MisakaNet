#!/usr/bin/env python3
"""A merge made by the automation never fires a `push` workflow — so the backstops must exist.

Measured 2026-12-06
-------------------
The auto-merge lane merged two lesson batches that afternoon (#6314 at 12:53:50Z, #6349 at
13:13:43Z). Neither commit has **a single workflow run** recorded against it:

    sha        runs   events
    5920183    0      —
    3360118    0      —
    ea30c61    19     check_run, check_suite, issue_comment, schedule, workflow_run   (no push)
    4f5671b    42     … push/docs.yml, push/publish-dist.yml, push/release-please.yml …

The last line is the control: `4f5671b` is the same afternoon, merged by a **human**, and every
push-triggered workflow ran. The difference is GitHub's documented rule — events created by
`GITHUB_TOKEN` do not start new workflow runs — and it means a bot merge silently skips every
workflow whose only trigger is `push`.

That is the "green but broken" shape this repository keeps meeting: the lane reports success, the
pull request is merged, and the steps that are supposed to follow it simply do not happen. Observed
consequences on that day: `Update lessons.json` (corpus + intake receipts) did not run, and `dist`
— the branch Cloudflare serves the site from — kept the old corpus until a *human* merge four hours
later rebuilt it.

What this file asserts
----------------------
For each workflow whose **output must follow a merge**, the trigger set must contain a source that
can fire after a bot merge: `schedule` (a bound on the lag) or `workflow_run` (immediate, and fired
by the *completing workflow*, which is not itself a token push).

It is deliberately a list and not "every workflow": a `push`-only workflow whose job is to react to
the pull request that was merged is fine, and a gate over all of them would either fail on
legitimate cases or need an exemption list as long as the directory.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"

#: `workflow_path -> why its output must follow a merge`. Each of these produces something a reader
#: or a client consumes, so a merge that does not trigger it leaves the published state behind main.
MUST_FOLLOW_A_MERGE = {
    "update-lessons.yml":
        "regenerates `data/lessons.json`, the pages and the intake receipts; without it a merged "
        "lesson is not in the index and the reporter gets no receipt until the daily cron",
    "publish-dist.yml":
        "force-pushes `dist`, the branch the site and the endpoint are served from; without it the "
        "corpus a searcher reaches is whatever the last *human* merge built",
}

#: Triggers that fire without a `push` event. `workflow_run` is the immediate one (it reacts to a
#: workflow completing, and the completing workflow was started by `pull_request`); `schedule` is a
#: bound — it guarantees a lag ceiling rather than no lag.
BOT_MERGE_SAFE_TRIGGERS = frozenset({"workflow_run", "schedule"})


def _triggers(path: Path) -> set[str]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw = document.get("on", document.get(True)) or {}
    if isinstance(raw, str):
        return {raw}
    if isinstance(raw, list):
        return set(raw)
    return set(raw)


def test_the_reader_finds_triggers_at_all():
    """Non-vacuity: an empty set would make every assertion below pass for the wrong reason."""
    triggers = _triggers(WORKFLOWS / "publish-dist.yml")
    assert "push" in triggers, (
        "the shorthands in this repository's workflows are not being parsed — `on:` may be a string, "
        "a list, or a mapping, and a reader that returns nothing must fail here")


@pytest.mark.parametrize("name", sorted(MUST_FOLLOW_A_MERGE), ids=lambda n: n)
def test_a_workflow_that_must_follow_a_merge_can_run_after_a_bot_merge(name: str):
    path = WORKFLOWS / name
    assert path.is_file(), f"{name} is gone — update MUST_FOLLOW_A_MERGE rather than deleting silently"
    triggers = _triggers(path)
    assert triggers & BOT_MERGE_SAFE_TRIGGERS, (
        f"{name} is triggered only by {sorted(triggers)}, so a merge made by the auto-merge lane "
        "does not run it at all (measured 2026-12-06: the lane's two merges that afternoon have "
        "zero workflow runs against their shas). " + MUST_FOLLOW_A_MERGE[name] + ". Add "
        "`workflow_run: {workflows: [\"Auto-Merge Lessons\"], types: [completed]}` for an "
        "immediate backstop, or a `schedule` if a bounded lag is acceptable.")


@pytest.mark.parametrize("name", sorted(MUST_FOLLOW_A_MERGE), ids=lambda n: n)
def test_the_backstop_names_the_workflow_that_does_the_merging(name: str):
    """`workflow_run` on a workflow that never merges is a backstop that never fires.

    The lane is what merges lesson batches; a `workflow_run` list that omits it would look like a
    backstop in review and behave like `push`-only in production.
    """
    document = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    raw = document.get("on", document.get(True)) or {}
    if not isinstance(raw, dict) or "workflow_run" not in raw:
        pytest.skip(f"{name} uses a schedule backstop, which needs no workflow name")
    listed = raw["workflow_run"].get("workflows") or []
    if isinstance(listed, str):
        listed = [listed]
    assert "Auto-Merge Lessons" in listed, (
        f"{name} reacts to {listed} completing, not to the workflow that performs the merges")


def test_the_lane_still_exists_under_that_name():
    """The two assertions above are about a name; a rename upstream would make them vacuous."""
    names = set()
    for path in WORKFLOWS.glob("*.yml"):
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError:      # pragma: no cover
            continue
        if isinstance(document, dict) and document.get("name"):
            names.add(str(document["name"]))
    assert "Auto-Merge Lessons" in names, (
        "no workflow is named `Auto-Merge Lessons` any more — every `workflow_run` that names it "
        "(this file included) is now waiting for something that will never complete")


# ── the privilege question the backstop raises ────────────────────────────────────────────────
#
# `Auto-Merge Lessons` runs on `pull_request`, so a **fork's** pull request can start it; the
# listener wakes on that completion and runs with base-repository permissions (`contents: write`).
# `tests/test_workflow_checkout_is_pinned.py` is the right place for the checkout half of this, and
# it noticed the two workflows becoming privileged. The other half is the wake-up itself: a listener
# that accepts a fork's run does the work a fork asked for.

@pytest.mark.parametrize("name", sorted(MUST_FOLLOW_A_MERGE), ids=lambda n: n)
def test_the_backstop_ignores_a_run_a_fork_started(name: str):
    document = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    raw = document.get("on", document.get(True)) or {}
    if not isinstance(raw, dict) or "workflow_run" not in raw:
        pytest.skip(f"{name} uses a schedule backstop, which a fork cannot start")
    job = document["jobs"][next(iter(document["jobs"]))]
    condition = str(job.get("if") or "")
    assert "head_repository.full_name == github.repository" in condition, (
        f"{name} wakes on any completed `Auto-Merge Lessons` run, including one a fork's pull "
        "request started, and then runs with this repository's write permissions. Gate the job on "
        "the head repository being this one.")
    assert "event_name != 'workflow_run'" in condition, (
        f"{name} also serves `push`/`schedule`/`workflow_dispatch`, whose payloads carry no "
        "`workflow_run`. A bare comparison evaluates to false there and silently skips the primary "
        "path — the job would look configured and never run on a human merge.")
