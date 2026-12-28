#!/usr/bin/env python3
"""Tests for scripts/lesson_pr_mergeable.py — offline, no network, no git.

The whole point of keeping the decision in a pure function is that every rule can be
pinned here: the workflow around it holds a write token, so a rule that is only tested by
"we ran it once on a real PR" is a rule nobody has actually verified.

Each rule is exercised twice: once against `decide()` directly, and — for the three
verdicts — through the CLI the workflow actually calls (`--json`), including the exit code,
because the workflow branches on the exit code and not on the printed text.
"""
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "lesson_pr_mergeable.py"
sys.path.insert(0, str(ROOT / "scripts"))

import lesson_pr_mergeable as lpm  # noqa: E402

GREEN_CHECKS = {
    "gate": "success",
    "provenance": "success",
    "DCO / Signed-off-by": "success",
    "audit-shape": "success",
    "test (ubuntu-latest, 3.11)": "success",
    "test (ubuntu-latest, 3.12)": "success",
    "test (windows-latest, 3.13)": "success",
}


def payload(**overrides) -> dict:
    """A payload that must merge, so every test only has to state what it breaks."""
    base = {
        "files": ["lessons/contrib/silent-write-loss.md"],
        "file_stats": {"lessons/contrib/silent-write-loss.md": [58, 0]},
        "checks": dict(GREEN_CHECKS),
        "labels": ["auto-merge-lesson"],
        "draft": False,
        "review_state": "APPROVED",
        "body": "Adds one lesson.\n\n- [x] gate is green\n",
    }
    base.update(overrides)
    return base


def run_cli(payload_obj, *extra) -> subprocess.CompletedProcess:
    """Invoke the script exactly the way the workflow does."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--json", json.dumps(payload_obj), *extra],
        capture_output=True,
        text=True,
        encoding="utf-8", errors="replace",
        check=False,
    )


def verdict_of(payload_obj) -> tuple[str, str]:
    return lpm.decide(**{k: v for k, v in payload_obj.items()})


# ── the happy path ───────────────────────────────────────────────────────────
def test_a_batch_pr_that_regenerates_the_full_llms_index_merges():
    """#7230: `update_lessons_json.py` refreshes docs/llms-full.txt on every corpus change.

    The path was added to `check_dist_diff.MAIN_SIDE` (#7159) but missed from this gate's generated
    allowlist, so the intake batch PR was refused for a file the batch generator itself wrote while
    every required check was green.
    """
    verdict, reason = verdict_of(
        payload(
            files=["lessons/contrib/a.md", "docs/llms-full.txt"],
            file_stats={"lessons/contrib/a.md": [40, 0], "docs/llms-full.txt": [2, 1]},
        )
    )
    assert verdict == lpm.MERGE, reason


def test_every_dist_diff_generated_path_is_allowed_by_the_gate():
    """Guard against the exact drift that blocked #7230: a new generated path lands in
    `check_dist_diff.PUBLISHED` (and is rewritten by lesson PR generators) without joining
    `GENERATED_PATHS`/`GENERATED_PREFIXES`."""
    sys.path.insert(0, str(ROOT / "scripts" / "ci"))
    import check_dist_diff as cdd  # noqa: PLC0415

    missed = []
    for path in cdd.PUBLISHED:
        if path.startswith(lpm.LESSONS_DIR):
            continue
        if path.endswith("/**"):
            if path[:-3].rstrip("/") + "/" not in lpm.GENERATED_PREFIXES:
                missed.append(path)
            continue
        verdict, reason = verdict_of(
            payload(
                files=["lessons/contrib/a.md", path],
                file_stats={"lessons/contrib/a.md": [40, 0]},
            )
        )
        if verdict != lpm.MERGE:
            missed.append(f"{path} ({reason})")
    assert not missed, f"check_dist_diff generated paths refused by the lesson auto-merge gate: {missed}"


def test_all_green_lessons_only_merges():
    verdict, reason = verdict_of(payload())
    assert verdict == lpm.MERGE
    assert "lessons-only" in reason


def test_a_lesson_in_a_subdirectory_is_inside_scope():
    verdict, _ = verdict_of(
        payload(
            files=["lessons/python/pip-install-proxy-timeout.md"],
            file_stats={"lessons/python/pip-install-proxy-timeout.md": [80, 3]},
        )
    )
    assert verdict == lpm.MERGE


def test_cli_prints_merge_and_exits_zero():
    proc = run_cli(payload())
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().startswith("merge: ")


# ── refusals ─────────────────────────────────────────────────────────────────
def test_a_failed_provenance_check_refuses():
    checks = dict(GREEN_CHECKS, provenance="failure")
    verdict, reason = verdict_of(payload(checks=checks))
    assert verdict == lpm.REFUSE
    assert "provenance" in reason


def test_cli_reports_a_failed_check_and_exits_one():
    proc = run_cli(payload(checks=dict(GREEN_CHECKS, provenance="failure")))
    assert proc.returncode == 1
    assert proc.stdout.strip().startswith("refuse: ")
    assert "provenance" in proc.stdout


def test_a_change_outside_lessons_refuses():
    verdict, reason = verdict_of(
        payload(
            files=["lessons/contrib/foo.md", "scripts/fix_gate.py"],
            file_stats={
                "lessons/contrib/foo.md": [10, 0],
                "scripts/fix_gate.py": [4, 1],
            },
        )
    )
    assert verdict == lpm.REFUSE
    assert "scripts/fix_gate.py" in reason


def test_a_path_that_merely_starts_with_lessons_is_outside_scope():
    verdict, reason = verdict_of(payload(files=["lessons-archive/foo.md"]))
    assert verdict == lpm.REFUSE
    assert "outside" in reason


def test_a_workflow_change_refuses_even_though_it_is_text():
    verdict, reason = verdict_of(payload(files=[".github/workflows/auto-merge-lessons.yml"]))
    assert verdict == lpm.REFUSE
    assert "outside" in reason


def test_unaddressed_changes_requested_refuses():
    verdict, reason = verdict_of(payload(review_state="CHANGES_REQUESTED"))
    assert verdict == lpm.REFUSE
    assert "CHANGES_REQUESTED" in reason


def test_a_commented_or_dismissed_review_does_not_block():
    for state in ("APPROVED", "COMMENTED", "DISMISSED", "NONE", ""):
        verdict, _ = verdict_of(payload(review_state=state))
        assert verdict == lpm.MERGE, state


def test_lessons_index_with_five_deletions_refuses():
    verdict, reason = verdict_of(
        payload(
            files=["lessons/contrib/foo.md", "lessons/index.md"],
            file_stats={
                "lessons/contrib/foo.md": [10, 0],
                "lessons/index.md": [3, 5],
            },
        )
    )
    assert verdict == lpm.REFUSE
    assert "index.md" in reason


def test_lessons_index_with_two_additions_refuses():
    verdict, reason = verdict_of(
        payload(
            files=["lessons/index.md"],
            file_stats={"lessons/index.md": [2, 0]},
        )
    )
    assert verdict == lpm.REFUSE
    assert "one-line-per-new-lesson addition" in reason


def test_a_batch_of_two_lessons_may_add_two_index_lines():
    """#5416: `+2/-0` is exactly what two converted intakes produce, and used to be refused."""
    verdict, _ = verdict_of(
        payload(
            files=["lessons/contrib/a.md", "lessons/contrib/b.md", "lessons/index.md"],
            file_stats={
                "lessons/contrib/a.md": [35, 0],
                "lessons/contrib/b.md": [35, 0],
                "lessons/index.md": [2, 0],
            },
        )
    )
    assert verdict == lpm.MERGE


def test_an_index_that_grows_faster_than_the_lessons_keeps_refusing():
    """The allowance is per added lesson, not "as many lines as the PR likes"."""
    verdict, reason = verdict_of(
        payload(
            files=["lessons/contrib/a.md", "lessons/contrib/b.md", "lessons/index.md"],
            file_stats={
                "lessons/contrib/a.md": [35, 0],
                "lessons/contrib/b.md": [35, 0],
                "lessons/index.md": [3, 0],
            },
        )
    )
    assert verdict == lpm.REFUSE
    assert "allowed: +2/-0" in reason


def test_an_edited_lesson_does_not_raise_the_index_allowance():
    """A rewrite of an existing lesson gets no new index line, so the floor of one applies."""
    verdict, reason = verdict_of(
        payload(
            files=["lessons/contrib/a.md", "lessons/index.md"],
            file_stats={
                "lessons/contrib/a.md": [4, 4],
                "lessons/index.md": [2, 0],
            },
        )
    )
    assert verdict == lpm.REFUSE
    assert "allowed: +1/-0" in reason


def test_lessons_index_with_one_addition_is_allowed():
    verdict, _ = verdict_of(
        payload(files=["lessons/index.md"], file_stats={"lessons/index.md": [1, 0]})
    )
    assert verdict == lpm.MERGE


def test_the_do_not_merge_label_refuses():
    verdict, reason = verdict_of(payload(labels=["auto-merge-lesson", "do-not-merge"]))
    assert verdict == lpm.REFUSE
    assert "do-not-merge" in reason


def test_the_wip_label_refuses():
    verdict, reason = verdict_of(payload(labels=["auto-merge-lesson", "wip"]))
    assert verdict == lpm.REFUSE
    assert "wip" in reason


def test_a_draft_refuses():
    verdict, reason = verdict_of(payload(draft=True))
    assert verdict == lpm.REFUSE
    assert "draft" in reason


def test_cli_refuses_a_draft_and_exits_one():
    proc = run_cli(payload(draft=True))
    assert proc.returncode == 1
    assert "draft" in proc.stdout


# ── waits ────────────────────────────────────────────────────────────────────
def test_a_check_still_running_waits():
    verdict, reason = verdict_of(payload(checks=dict(GREEN_CHECKS, provenance="in_progress")))
    assert verdict == lpm.WAIT
    assert "provenance" in reason


def test_a_check_queued_waits():
    verdict, _ = verdict_of(payload(checks=dict(GREEN_CHECKS, gate="queued")))
    assert verdict == lpm.WAIT


def test_a_required_check_that_never_reported_waits():
    checks = dict(GREEN_CHECKS)
    del checks["provenance"]
    verdict, reason = verdict_of(payload(checks=checks))
    assert verdict == lpm.WAIT
    assert "provenance" in reason


def test_a_held_run_is_reported_as_held_not_absent():
    """#5618: an `action_required` head publishes no check-run, so `absent` is what the decider saw.

    A maintainer reading "required check(s) not green yet: gate (absent)" goes looking for a
    failing check that does not exist. The real state is that the runs are waiting for approval
    and nothing has been measured. Naming it is the fix; the verdict stays `wait`, because a held
    run is still work that has not happened.
    """
    checks = dict(GREEN_CHECKS)
    for name in lpm.REQUIRED_CHECKS:
        del checks[name]
    held = [
        {"name": "Lesson Quality Gate", "html_url": "https://github.com/o/r/actions/runs/1"},
        {"name": "Provenance Gate", "html_url": "https://github.com/o/r/actions/runs/2"},
    ]
    still_absent = verdict_of(payload(checks=checks))
    with_held = verdict_of(payload(checks=checks, held_runs=held))

    assert still_absent[0] == lpm.WAIT and with_held[0] == lpm.WAIT, (
        "a held run is not evidence of success — the verdict must not move")
    assert "absent" in still_absent[1]
    assert "absent" in with_held[1], (
        "the per-check facts stay: those checks still did not report")
    assert "held awaiting approval" in with_held[1], (
        "the message must name the real state instead of leaving the reader to find it")
    assert "action_required" in with_held[1]
    assert "actions/runs/1" in with_held[1], "the message has to say where to approve"


def test_a_held_run_is_not_mentioned_when_every_check_is_green():
    """The extra sentence is for a wait only: a merge reason that mentions held runs is noise."""
    verdict, reason = verdict_of(payload(held_runs=[
        {"name": "Some Other Workflow", "html_url": "https://github.com/o/r/actions/runs/9"},
    ]))
    assert verdict == lpm.MERGE, reason
    assert "held" not in reason


def test_held_runs_cannot_invent_a_failure():
    """A held run must never turn a green check red or a red one green."""
    verdict, reason = verdict_of(payload(
        checks=dict(GREEN_CHECKS, gate="failure"),
        held_runs=[{"name": "X", "html_url": "https://example.invalid/1"}],
    ))
    assert verdict == lpm.REFUSE
    assert "gate (failure)" in reason
    assert "held awaiting approval" not in reason, (
        "a refusal names the failing check; offering an approval link there would be a wrong remedy")


def test_the_held_run_list_is_bounded_in_the_comment():
    """One line, not a dump: this text lands in a public PR comment."""
    checks = dict(GREEN_CHECKS)
    del checks["gate"]
    held = [{"name": f"wf{i}", "html_url": f"https://github.com/o/r/actions/runs/{i}"} for i in range(9)]
    _, reason = verdict_of(payload(checks=checks, held_runs=held))
    assert "+4 more" in reason, reason
    assert reason.count("actions/runs/") == 5, reason


def test_a_required_check_that_is_absent_waits_but_not_a_matrix_leg_that_never_ran():
    """The four fixed names must *exist* to merge; the `test (...)` legs cannot.

    The matrix legs are discovered from the checks that reported, because the number of
    legs lives in the cross-platform workflow (9 cells minus an exclusion) and not in any
    payload: a leg that never ran is invisible here. That is a real hole, so it is pinned
    by a test rather than left implicit — see docs/maintainer/auto-merge-lessons.md.
    """
    checks = dict(GREEN_CHECKS)
    del checks["DCO / Signed-off-by"]
    verdict, reason = verdict_of(payload(checks=checks))
    assert verdict == lpm.WAIT
    assert "DCO / Signed-off-by" in reason

    checks = dict(GREEN_CHECKS)
    del checks["test (windows-latest, 3.13)"]
    assert verdict_of(payload(checks=checks))[0] == lpm.MERGE


def test_a_matrix_test_leg_that_failed_refuses():
    checks = dict(GREEN_CHECKS, **{"test (macos-latest, 3.12)": "failure"})
    verdict, reason = verdict_of(payload(checks=checks))
    assert verdict == lpm.REFUSE
    assert "test (macos-latest, 3.12)" in reason


def test_a_missing_opt_in_label_waits():
    verdict, reason = verdict_of(payload(labels=["area:lessons", "ready"]))
    assert verdict == lpm.WAIT
    assert "auto-merge-lesson" in reason


def test_cli_waits_on_a_missing_label_and_exits_two():
    proc = run_cli(payload(labels=[]))
    assert proc.returncode == 2
    assert proc.stdout.strip().startswith("wait: ")


def test_no_changed_files_waits_rather_than_merging_a_vacuous_diff():
    verdict, _ = verdict_of(payload(files=[], file_stats={}))
    assert verdict == lpm.WAIT


def test_index_md_without_stats_waits_instead_of_guessing():
    verdict, reason = verdict_of(
        payload(files=["lessons/index.md"], file_stats={})
    )
    assert verdict == lpm.WAIT
    assert "index.md" in reason


# ── the interface the workflow depends on ────────────────────────────────────
@pytest.mark.parametrize(
    "override, expected_code",
    [
        ({}, 0),
        ({"review_state": "CHANGES_REQUESTED"}, 1),
        ({"checks": dict(GREEN_CHECKS, **{"DCO / Signed-off-by": "failure"})}, 1),
        ({"labels": ["auto-merge-lesson"], "checks": dict(GREEN_CHECKS, **{"DCO / Signed-off-by": "queued"})}, 2),
    ],
)
def test_cli_exit_codes_are_the_workflow_contract(override, expected_code):
    proc = run_cli(payload(**override))
    assert proc.returncode == expected_code, proc.stdout + proc.stderr
    assert proc.stdout.split(":", 1)[0] in lpm.EXIT_CODES


def test_cli_reads_the_payload_from_stdin_when_json_is_a_dash():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--json", "-"],
        input=json.dumps(payload()),
        capture_output=True,
        text=True,
        encoding="utf-8", errors="replace",
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stdout.startswith("merge: ")


def test_a_broken_payload_exits_three_and_never_looks_like_a_refusal():
    proc = run_cli("{not json")
    assert proc.returncode == 3
    assert "refuse" not in proc.stdout


def test_the_body_is_accepted_and_changes_nothing():
    for body in ("", "- [ ] unchecked box", "<!-- no auto merge -->"):
        verdict, _ = verdict_of(payload(body=body))
        assert verdict == lpm.MERGE, body


def test_decide_tolerates_a_json_file_stats_pair_as_a_list():
    # JSON has no tuples: the workflow sends [additions, deletions].
    verdict, _ = verdict_of(
        payload(files=["lessons/index.md"], file_stats={"lessons/index.md": [1, 0]})
    )
    assert verdict == lpm.MERGE


def test_checks_not_required_by_name_are_ignored():
    checks = dict(GREEN_CHECKS, **{"lint": "failure", "pr-agent": "failure"})
    verdict, _ = verdict_of(payload(checks=checks))
    assert verdict == lpm.MERGE


def test_labels_are_matched_case_insensitively():
    verdict, _ = verdict_of(payload(labels=["Auto-Merge-Lesson"]))
    assert verdict == lpm.MERGE


# ── the pre-merge re-check's normalisation ──────────────────────────────────
# The workflow re-reads `mergeable` from REST right before merging and normalises it with
# this helper. It used to compare the raw value to "MERGEABLE" — the *GraphQL* spelling —
# so on 2026-09-17 the very first real run decided "merge", then refused itself with
# "no longer a clean candidate (mergeable=true …)" and the channel merged nothing.
def test_rest_boolean_true_is_clean():
    assert lpm.mergeable_is_clean(True) is True


def test_graphql_enum_string_is_also_clean():
    # Zero cost to accept it, and it keeps a future GraphQL read working.
    assert lpm.mergeable_is_clean("MERGEABLE") is True
    assert lpm.mergeable_is_clean("mergeable") is True


def test_lazy_null_is_not_clean_and_must_be_retried():
    assert lpm.mergeable_is_clean(None) is False
    assert lpm.mergeable_is_clean("null") is False


def test_conflicting_and_unknown_are_not_clean():
    for value in (False, "CONFLICTING", "UNKNOWN", "", "true", "yes"):
        assert lpm.mergeable_is_clean(value) is False, value


def test_the_workflow_does_not_compare_mergeable_to_the_graphql_spelling():
    """Pin the shipped shell: the re-check must not gate on the raw API spelling again."""
    workflow = (
        pathlib.Path(__file__).resolve().parent.parent
        / ".github"
        / "workflows"
        / "auto-merge-lessons.yml"
    ).read_text(encoding="utf-8")
    assert 'if [ "$MERGEABLE" != "MERGEABLE" ]' not in workflow, (
        "the pre-merge re-check compares `mergeable` to the GraphQL enum while reading the "
        "REST endpoint — that refuses every candidate; normalise with mergeable_is_clean"
    )
    assert "mergeable_is_clean" in workflow


def test_a_conversion_pr_carries_its_generated_output_and_may_merge():
    """A lesson PR cannot be lessons-only: the generators rewrite the corpus, the site and the fixture.

    Measured 2026-11-19: a lessons-only PR fails `test_lesson_source_contract.py`, because
    `data/lessons.json` and the page for the new lesson do not exist yet. So the rule refused every
    conversion PR and each one ended with a human click — a week of latency per batch.
    """
    files = [
        "lessons/contrib/foo.md",
        "lessons/index.md",
        "data/lessons.json",
        "docs/lessons/foo/index.html",
        "docs/topics/fanuc/index.html",
        "tests/fixtures/ranking-snapshot.json",
    ]
    stats = {path: [1, 0] for path in files}
    stats["lessons/contrib/foo.md"] = [40, 0]
    verdict, reason = verdict_of(payload(files=files, file_stats=stats))
    assert verdict == lpm.MERGE, reason


def test_generated_output_alone_is_not_a_conversion():
    """The generators are the only writer of those paths; no lesson means nothing produced them."""
    verdict, reason = verdict_of(payload(files=["data/lessons.json"]))
    assert verdict == lpm.REFUSE
    assert "no lesson file changed" in reason


def test_the_whitelist_is_paths_not_directories():
    """`docs/**` would let a PR rewrite the site; only the generator-owned paths are listed."""
    verdict, reason = verdict_of(
        payload(files=["lessons/contrib/foo.md", "docs/googled7bffcd986dade3f.html"])
    )
    assert verdict == lpm.REFUSE
    assert "docs/googled7bffcd986dade3f.html" in reason


# ── a producer that cannot start is not "a check nobody ran" (#6192) ──────────────────────────

def test_a_startup_failure_is_named_as_a_broken_producer():
    """`absent` covers two states with opposite remedies: not-run-yet, and the producer is broken.

    `startup_failure` produces no check-run, no log and no annotation — the same absence as a
    workflow that has simply not run yet. Naming it is the whole fix (#6192); the verdict stays
    `wait`, because nothing here is mergeable.
    """
    checks = dict(GREEN_CHECKS)
    del checks["audit-shape"]
    verdict, reason = verdict_of(payload(
        checks=checks,
        broken_runs=[{"name": "PR Shape Check", "html_url": "https://example.invalid/run"}],
    ))
    assert verdict == lpm.WAIT
    assert "audit-shape (absent)" in reason
    assert "failed to start" in reason and "PR Shape Check" in reason
    assert "https://example.invalid/run" in reason


def test_broken_runs_of_other_workflows_do_not_block_a_merge():
    """The sentence is diagnostic. Every required check green still merges, whatever else failed to
    start — otherwise a cosmetic workflow's outage would hold the lane hostage."""
    verdict, _ = verdict_of(payload(
        broken_runs=[{"name": "PR Welcome", "html_url": "https://example.invalid/run"}],
    ))
    assert verdict == lpm.MERGE


def test_the_named_broken_runs_are_capped():
    broken = [{"name": f"wf-{i}", "html_url": f"https://example.invalid/{i}"} for i in range(7)]
    checks = dict(GREEN_CHECKS)
    del checks["gate"]
    _, reason = verdict_of(payload(checks=checks, broken_runs=broken))
    assert "wf-0" in reason and "wf-4" in reason
    assert "wf-5" not in reason and "+2 more" in reason


def test_the_workflow_and_the_decider_agree_on_the_payload_key():
    """A payload key one side writes and the other never reads is a comment, not a measurement."""
    import inspect  # noqa: PLC0415

    workflow = (ROOT / ".github" / "workflows" / "auto-merge-lessons.yml").read_text(encoding="utf-8")
    assert '"broken_runs":' in workflow
    assert "startup_failure" in workflow
    assert "broken_runs" in inspect.signature(lpm.decide).parameters
    assert "broken_runs" in inspect.signature(lpm._evaluate_checks).parameters


# ── the shape check and its producer (#6192) ───────────────────────────────────────────────────
#
# `audit-shape` was dropped from REQUIRED_CHECKS on 2026-12-06 because its producer fired only on
# the event that could not start, and every such run in this repository has been `startup_failure`
# since 2026-12-03T02:24Z. It came back on 2026-12-07 with a producer that can start: `pr-shape.yml`
# runs on `pull_request`, and its job is named `audit-shape`, so GitHub attaches the check run to the
# pull request's head commit. What must not drift free of its cause is the **pairing** — the name in
# the tuple, the job that publishes it, and the event that can attach it to a head.

SHAPE_CHECK = ROOT / ".github" / "workflows" / "pr-shape.yml"
LEGACY_SHAPE_GUARD = ROOT / ".github" / "workflows" / "pr-shape-guard.yml"
SHAPE_DELIVERY = ROOT / ".github" / "workflows" / "pr-shape-notify.yml"

#: Events whose check runs land on a **pull request head** — the only place `audit-shape` matters.
#: Deliberately excluded, each for a stated reason rather than convenience:
#:   * `workflow_dispatch` runs on whatever ref it was dispatched with;
#:   * `merge_group` creates check runs against the merge-queue's synthetic commit, not the PR head;
#:   * `pull_request_review` / `_review_comment` run without a new push, so a check run they create
#:     says nothing about the code that is being merged.
PR_EVENTS = frozenset({"pull_request", "pull_request_target"})


def _workflow(path: pathlib.Path) -> dict:
    import yaml  # noqa: PLC0415 — the only YAML reader in this file

    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _events(document: dict) -> set[str]:
    raw = document.get("on", document.get(True)) or {}
    if isinstance(raw, str):
        return {raw}
    if isinstance(raw, list):
        return set(raw)
    return set(raw)


def test_the_required_shape_check_is_the_producers_job_name() -> None:
    """The producer's *job name* is what GitHub reports, so that is what the tuple must name."""
    document = _workflow(SHAPE_CHECK)
    jobs = document["jobs"]
    # GitHub reports `jobs.<id>.name` when it is set and the job id otherwise — the *effective*
    # name is what the merge lane requires, so a `name:` that differs is as bad as a rename.
    effective = {job.get("name") or job_id for job_id, job in jobs.items()}
    assert "audit-shape" in effective, (
        f"the check the job publishes is {sorted(effective)}, not `audit-shape` — the name in "
        "`REQUIRED_CHECKS` and the job's effective name have to be the same string")
    assert "audit-shape" in lpm.REQUIRED_CHECKS, (
        "the producer exists, so the check must be required again — a check that is produced but "
        "not required protects nothing")


def test_the_shape_guard_producer_runs_on_an_event_that_attaches_to_the_head() -> None:
    """A required check whose producer cannot start is the #6192 failure, not a gate.

    `pull_request` attaches the job's check run to the head commit even for a fork, whose token is
    read-only; `pull_request_target` has not started in this repository since 2026-12-03.
    """
    events = _events(_workflow(SHAPE_CHECK))
    assert "pull_request" in events, (
        f"{SHAPE_CHECK.name} must run on `pull_request`; otherwise its check run never lands on a "
        f"head commit and the lane waits forever (measured: 332/332 startup_failure, #6192)")
    assert not (events & PR_EVENTS - {"pull_request"}), (
        f"{SHAPE_CHECK.name} also fires on {sorted(events & PR_EVENTS - {'pull_request'})}: the "
        "privileged form of that event has not started in this repository since 2026-12-03")
    assert not LEGACY_SHAPE_GUARD.exists(), (
        "the dead-event producer is back; two files publishing one check name is two verdicts that "
        "can disagree")


def test_delivery_is_not_a_second_verdict() -> None:
    """The write-token half must apply the verdict, never recompute it.

    `pr-shape-notify.yml` runs privileged; the moment it runs `scripts/pr_shape_guard.py` itself the
    repository has two implementations that can disagree, and the check name no longer identifies
    which one decided.
    """
    text = SHAPE_DELIVERY.read_text(encoding="utf-8")
    assert "scripts/pr_shape_guard.py" not in text, (
        "the delivery workflow runs the predicates — it must only apply the artifact's plan")
    assert "pr-shape-plan" in text and "download-artifact" in text, (
        "the delivery workflow does not consume the producer's plan artifact")


def test_a_manual_dispatch_is_not_evidence_the_check_can_appear() -> None:
    """`workflow_dispatch` runs on the dispatched ref, so it cannot report on a PR head.

    The 2026-12-06 version of this rule counted *any* non-dead trigger, so a fire-never
    `workflow_dispatch:` would have forced `audit-shape` back and recreated the permanent `wait`.
    """
    events = {"pull_request_target", "workflow_dispatch"}
    assert not ((events & PR_EVENTS) - {"pull_request_target"}), (
        "a dispatch trigger was treated as a way to produce a pull-request check run")
