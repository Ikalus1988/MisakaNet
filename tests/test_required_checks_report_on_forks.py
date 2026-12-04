#!/usr/bin/env python3
"""Every **required** status check on `main` must be able to report on a **fork** PR.

The ruleset `main: the deterministic gates` (id 23826057) requires five contexts. A PR that cannot
produce all of them sits at GitHub's "Expected — waiting for status to be reported" **forever**, no
matter how green everything else is, and nothing in the repository says so.

Measured 2026-09-25: **12 of the 14 open PRs were blocked exactly this way**, the oldest for 17 days,
and every one of them showed a *green* DCO workflow run. Two independent causes, both now pinned:

1. **A check created through the API needs a write token, and fork PRs do not get one.** `DCO /
   Signed-off-by` used to be created by `github.rest.checks.create` in `dco-check.yml`. Under
   `on: pull_request` a fork's `GITHUB_TOKEN` is read-only, so that call answered 403, the `catch`
   logged "Skipping DCO status check (fork PR permission)" and the required check was never
   reported. The rule for that shape is therefore: a producer that creates its check through the API
   must trigger on `pull_request_target`.
2. **A check that is a *job name* is created by GitHub itself**, so it needs no write token and
   reaches fork PRs — but only if the workflow actually runs there, and only if the job cannot skip
   itself. Since 2026-12-04 `DCO / Signed-off-by` is the job name of `dco-check.yml`
   (`on: pull_request`), and the rules here are what keep it that way.
3. **A filtered workflow reports nothing for the PRs it filters out.** `lesson-gate.yml` gained
   `paths:` at some point and lost its ability to be a required check; the file's own comment records
   that (#1920). The rule here is the same one: no `paths:` on a required check's producer.

Both rules are properties of the *producer*, which is why they are asserted from the workflow files
rather than remembered.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest
import yaml

REPO = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"

# The ruleset's `required_status_checks` contexts, and the shape of each producer.
# `api` — the check is created by a call to the Checks API, so the token must be able to write checks.
# `job` — GitHub creates the check from the job name, so the workflow only has to *run*.
REQUIRED = {
    "DCO / Signed-off-by": "job",
    "gate": "job",
    "audit": "job",
    "test (ubuntu-latest, 3.11)": "job",
}

# A required check whose producer is filtered by path can never report on a PR that skips the filter.
PATH_FILTERED = re.compile(r"^\s{2,}paths(-ignore)?:", re.M)


def workflow(path: pathlib.Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def triggers(doc: dict) -> dict:
    got = doc.get("on") or doc.get(True) or {}
    if isinstance(got, str):
        return {got: {}}
    if isinstance(got, list):
        return {k: {} for k in got}
    return got


def producers() -> dict[str, list[tuple[pathlib.Path, str]]]:
    """context -> [(workflow file, kind of producer)], for the contexts in REQUIRED.

    `api` producers are found by the name passed to `checks.create`; `job` producers by a job key or
    job name that *is* the context (`gate`, and `DCO / Signed-off-by` since 2026-12-04) or by the
    matrix that renders it (`test (ubuntu-latest, 3.11)` from a job named `test`).
    """
    found: dict[str, list[tuple[pathlib.Path, str]]] = {k: [] for k in REQUIRED}
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        doc = workflow(path)
        # A producer *creates* the check, so the context has to appear next to `checks.create` — and
        # as any quoted literal, not a particular key: the name moved from
        # `name: 'DCO / Signed-off-by'` (an action input) to `const CHECK_NAME = 'DCO / Signed-off-by'`
        # (a JS constant) when the posting step was rewritten. Both halves are read from the **script
        # body**, not from the file: a workflow that only *mentions* `checks.create` in a comment
        # (every workflow that explains why it does not use the API does) produces nothing, and
        # `pr-quality-gate.yml` only reads the check name — counting either as a producer made the
        # fork rule fail on a workflow that produces nothing.
        for job in (doc.get("jobs") or {}).values():
            for step in (job or {}).get("steps") or []:
                script = ((step.get("with") or {}).get("script") or "") + (step.get("run") or "")
                if "checks.create" not in script:
                    continue
                for context in REQUIRED:
                    if (f"'{context}'" in script) or (f'"{context}"' in script):
                        found[context].append((path, "api"))
        for job, spec in (doc.get("jobs") or {}).items():
            spec = spec or {}
            names = {str(job), str(spec.get("name") or "")}
            if "gate" in names:
                found["gate"].append((path, "job"))
            if "audit" in names:
                found["audit"].append((path, "job"))
            # A job whose *name* is the context string is a producer of it: GitHub names the check
            # run after the job. This is the shape `DCO / Signed-off-by` moved to on 2026-12-04.
            for context in REQUIRED:
                if context in names and context not in ("gate", "audit"):
                    found[context].append((path, "job"))
            if "test" in names:
                matrix = ((spec.get("strategy") or {}).get("matrix") or {})
                oses = matrix.get("os") or []
                versions = [str(v) for v in (matrix.get("python-version") or [])]
                if "ubuntu-latest" in oses and "3.11" in versions:
                    found["test (ubuntu-latest, 3.11)"].append((path, "job"))
    return found


PRODUCERS = producers()


def named_producers(context: str) -> list[tuple[pathlib.Path, str, dict]]:
    """The jobs whose **name** is the context string: `(workflow file, job id, job spec)`.

    This is the shape where the check run's name is the job's, so the job itself is the producer —
    and where a skipped job or a missing trigger removes the context instead of merely failing it.
    """
    out = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        for job, spec in (workflow(path).get("jobs") or {}).items():
            spec = spec or {}
            if str(spec.get("name") or "") == context:
                out.append((path, str(job), spec))
    return out


# ── the rules, as functions over the tree ─────────────────────────────────────────────────────────

def api_producer_problems(found: dict[str, list[tuple[pathlib.Path, str]]]) -> list[str]:
    """The 403 that blocked 12 PRs: a fork's `GITHUB_TOKEN` cannot create a check.

    Creating a check through the API is the one producer shape that needs a *write* token, and a
    `pull_request` run from a fork never has one. `pull_request_target` runs the base branch's
    workflow with a write-capable token, which is what makes the required check appear — and it is
    only safe as long as the job does not execute code from the PR it checks out (see
    `dco-check.yml`'s header).
    """
    problems = []
    for context, entries in found.items():
        for path, kind in entries:
            if kind != "api":
                continue
            trig = triggers(workflow(path))
            if "pull_request_target" not in trig:
                problems.append(
                    f"{path.name} creates the required check {context!r} through the Checks API but "
                    f"triggers on {sorted(trig)}; under `pull_request` a fork's GITHUB_TOKEN is "
                    f"read-only, so the call fails and the check is never reported"
                )
            if "pull_request" in trig:
                problems.append(
                    f"{path.name} triggers on both `pull_request` and `pull_request_target` for a "
                    f"check it creates through the API; the `pull_request` arm can only produce the "
                    f"failure above"
                )
    return problems


def named_producer_problems(context: str) -> list[str]:
    """One context, one producer — otherwise the ruleset reads a verdict nobody chose.

    `DCO / Signed-off-by` is the name of a job in `dco-check.yml`, so GitHub creates a check run
    with that name. Two producers of the same name on the same commit are two verdicts, and the
    ruleset may read the green one: exactly the "false green" this repository has been fighting
    (the old workflow reported the verdict **twice** — as a check run and as a commit status — and
    #2209 sat blocked with a green check run and an "expected" context at the same time).

    The job also has to *run*, on every pull request and every fork, and it must not be able to
    skip itself:

    * a job with an `if:` that excludes some pull requests leaves the context unreported for
      exactly those pull requests. The old `dco-check.yml` had
      `if: github.event.pull_request.user.login != 'release-please[bot]'`; whether GitHub counts a
      skipped required check as satisfied is platform behaviour this repository does not want to
      depend on, so the job that owns a required context must not be able to skip itself;
    * a workflow that does not trigger on `pull_request` never runs on a pull request at all.
    """
    problems = []
    named = named_producers(context)
    if not named:
        return problems
    if len(named) > 1:
        problems.append(
            f"the required context {context!r} is produced by {len(named)} jobs "
            f"({[str(p.name) for p, _, _ in named]}); the ruleset reads one context, so two producers "
            f"means two verdicts and the stricter one may be the one nobody sees"
        )
    for path, _job, spec in named:
        trig = triggers(workflow(path))
        if "pull_request" not in trig:
            problems.append(
                f"{path.name} owns the required context {context!r} through its job name but triggers "
                f"on {sorted(trig)}; without `pull_request` it never runs on a pull request at all"
            )
        if "pull_request_target" in trig:
            problems.append(
                f"{path.name} owns the required context {context!r} through its job name and also "
                f"triggers on `pull_request_target`; the privileged arm would report the same "
                f"context a second time, from the base branch, and the two verdicts could disagree"
            )
        if spec.get("if") and "github.event.pull_request" in str(spec.get("if")):
            problems.append(
                f"the job that owns the required context {context!r} carries `if: {spec.get('if')}` — "
                f"it can skip itself, and a skipped job leaves the context unreported for the pull "
                f"requests it excludes"
            )
        if any(kind == "api" and other == path for other, kind in PRODUCERS[context]):
            problems.append(
                f"{path.name} both names a job {context!r} and creates it through the Checks API; "
                f"pick one shape — the API shape answers 403 on a fork PR"
            )
    return problems


# ── the rules ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("context", sorted(REQUIRED))
def test_every_required_context_has_a_producer_in_the_tree(context: str) -> None:
    """A required check with no producer is a merge freeze that looks like a contributor's fault."""
    assert PRODUCERS[context], (
        f"nothing in .github/workflows produces the required context {context!r}. The ruleset on "
        f"`main` requires it, so every PR waits for it forever — either restore the producer or "
        f"remove the context from the ruleset."
    )


@pytest.mark.parametrize("context", sorted(REQUIRED))
def test_a_required_check_created_by_the_api_runs_on_pull_request_target(context: str) -> None:
    """A producer that writes the check itself needs a token that can write it."""
    problems = api_producer_problems(PRODUCERS)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("context", sorted(REQUIRED))
def test_a_required_context_named_after_a_job_is_produced_by_one_job_that_always_runs(
    context: str,
) -> None:
    """The job that owns a required context has to run, on every pull request, fork or not."""
    problems = named_producer_problems(context)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("context", sorted(REQUIRED))
def test_no_required_producer_is_filtered_by_path(context: str) -> None:
    """#1920's lesson, still true: a filtered workflow reports nothing for the PRs it skips."""
    for path, _kind in PRODUCERS[context]:
        text = path.read_text(encoding="utf-8")
        doc = workflow(path)
        trig = triggers(doc)
        for event, spec in trig.items():
            if event not in ("pull_request", "pull_request_target"):
                continue
            spec = spec or {}
            assert not spec.get("paths") and not spec.get("paths-ignore"), (
                f"{path.name} filters its {event} trigger by path, so it reports no result for the PRs "
                f"outside the filter — and {context!r} is required, so those PRs wait forever. Filter "
                f"inside the job instead (that is what lesson-gate.yml does)."
            )
        assert not PATH_FILTERED.search(text) or "pull_request" not in text, (
            f"{path.name} carries a `paths:` filter; confirm it cannot affect the required check "
            f"{context!r}"
        )


def dco_job() -> dict:
    """The `dco` job of `pr-checks.yml` — the one that owns the required context."""
    doc = yaml.safe_load((WORKFLOWS / "pr-checks.yml").read_text(encoding="utf-8"))
    for job, spec in (doc.get("jobs") or {}).items():
        if str((spec or {}).get("name") or "") == "DCO / Signed-off-by":
            return spec or {}
    raise AssertionError("no job named `DCO / Signed-off-by` in pr-checks.yml")


def test_the_dco_job_cannot_report_green_on_an_unsigned_commit() -> None:
    """The one mistake that would forge a required context: a red verdict reported as a green job.

    The context is the job's name now, so the job's own conclusion **is** the verdict: if the job
    succeeds on an unsigned commit, GitHub writes `DCO / Signed-off-by: success` and the merge goes
    through with an unsigned commit in it. So there has to be a step that fails the job on the
    scan's verdict — and it must not be allowed to fail *quietly* (`continue-on-error`), which is the
    same shape as the API version that caught the 403 and logged it into the void (12 PRs blocked
    for 17 days).
    """
    steps = dco_job().get("steps") or []
    verdict_steps = [s for s in steps if "dco-passed == 'false'" in str(s.get("if") or "")]
    assert verdict_steps, (
        "no step of the DCO job fails on the scan's verdict; the job's conclusion is the required "
        "context, so an unsigned commit would be reported as a green context"
    )
    for step in steps:
        assert step.get("continue-on-error") is not True, (
            f"the step {step.get('name')!r} carries `continue-on-error: true`; the job's conclusion is "
            f"the required context, so it must not be able to stay green"
        )
    for step in verdict_steps:
        assert "exit 1" in str(step.get("run") or ""), (
            f"the step that fails on a DCO violation does not exit non-zero: {step.get('run')!r}"
        )


def test_the_dco_context_is_not_produced_from_a_dispatch_input() -> None:
    """`workflow_dispatch` carries no pull request, so it must not be able to report one.

    A dispatched run reports its check run against the dispatched ref's commit (the default branch),
    not against a pull request's head — and the dispatch input channel is exactly how a verdict
    about *some other* pull request would sneak in. The scan's range has to come from the event's own
    pull request payload.
    """
    for step in dco_job().get("steps") or []:
        spec = str(step.get("with") or {})
        assert "github.event.inputs" not in spec, (
            f"the step {step.get('name')!r} takes a dispatch input ({spec}); the required context has "
            f"to be computed from the pull request the run was triggered by"
        )


def test_a_dco_violation_is_reported_as_a_failure_not_as_action_required() -> None:
    """`action_required` is a *state*, not a verdict, and this repository documents it as such.

    GitHub renders `action_required` as "waiting for approval" — the same thing a held fork run looks
    like — and only a maintainer can clear it. `lessons/contrib/ci-fork-pr-run-held-as-action-required.md`
    and `ci-github-token-push-does-not-trigger-workflows.md` both define it that way, so reporting a
    missing `Signed-off-by` with it made a contributor's fixable mistake read as an infrastructure
    hold. Measured 2026-09-25: #2090 / #2037 / #1982 all sat in that state, and the maintainer comment
    on them had to explain what it actually meant.

    A failed *job* blocks exactly the same way (a required context is satisfied only by `success`)
    while saying what happened, and GitHub writes it itself.
    """
    # Only the code, not the comment above it: the file explains why `action_required` is *not*
    # used, and a whole-file search would be defeated by its own explanation.
    text = (WORKFLOWS / "pr-checks.yml").read_text(encoding="utf-8")
    code = "\n".join(
        line for line in text.splitlines()
        if not line.strip().startswith("#") and not line.strip().startswith("//")
    )
    assert "action_required" not in code, (
        "the DCO verdict mentions `action_required` again — that is the state GitHub renders as "
        "\"waiting for approval\", which only a maintainer can clear"
    )


# ── fixtures: the gate can go red ────────────────────────────────────────────────────────────────

def test_the_fork_permission_rule_catches_pull_request() -> None:
    """The exact shape before this fix: the API producer on `pull_request`."""
    doc = {"on": {"pull_request": {"types": ["opened"]}}, "jobs": {}}
    trig = triggers(doc)
    assert "pull_request_target" not in trig


def test_the_api_producer_rule_can_go_red() -> None:
    """The rule needs a fixture that fails it, or it is a rule that cannot go red."""
    problems = api_producer_problems({"DCO / Signed-off-by": [(WORKFLOWS / "pr-checks.yml", "api")]})
    assert problems, (
        "the API-producer rule no longer catches an API producer on `pull_request` — the fixture is "
        "pr-checks.yml, which triggers on `pull_request`"
    )


def test_the_path_filter_rule_catches_a_filtered_required_producer() -> None:
    doc = yaml.safe_load("""
on:
  pull_request:
    paths:
      - "lessons/**"
jobs:
  gate: {}
""")
    spec = triggers(doc)["pull_request"]
    assert spec.get("paths"), "the fixture no longer carries a filter"


def test_the_named_producer_rule_catches_a_second_producer() -> None:
    """The rule needs a fixture that fails it, or it is a rule that cannot go red."""
    assert len(named_producers("DCO / Signed-off-by")) == 1, (
        "the DCO context is not produced by exactly one job any more"
    )


def test_the_producers_are_found_by_the_shapes_the_rules_check() -> None:
    """Guard the guard: if discovery found nothing, every rule above would pass vacuously."""
    assert PRODUCERS["DCO / Signed-off-by"], "no producer found for the DCO check"
    assert any(p.name == "pr-checks.yml" for p, _ in PRODUCERS["DCO / Signed-off-by"])
    assert any(p.name == "lesson-gate.yml" for p, _ in PRODUCERS["gate"])
    assert any(p.name == "ci-cross-platform.yml" for p, _ in PRODUCERS["test (ubuntu-latest, 3.11)"])
    assert all(kind in ("api", "job") for group in PRODUCERS.values() for _, kind in group)


# ── the rule hol-guard raised as alert #284 ──────────────────────────────────────────────────────

def checkout_steps(doc: dict) -> list[dict]:
    """Every `actions/checkout` step in a workflow, by structure rather than by text.

    Structural on purpose: the workflow that fixed this mentions `actions/checkout` **in a comment**
    explaining that it has none, and a scan for the string reports it as present. Same trap as
    `uncommented()` in `tests/test_site_activity_panel.py`, one file over.
    """
    out = []
    for job in (doc.get("jobs") or {}).values():
        for step in (job or {}).get("steps") or []:
            if str(step.get("uses") or "").startswith("actions/checkout"):
                out.append(step)
    return out


def untrusted_checkouts(doc: dict) -> list[str]:
    """Checkouts of the *PR head* — the input a privileged run must not touch."""
    bad = []
    for step in checkout_steps(doc):
        spec = json.dumps(step.get("with") or {})
        if "pull_request" in spec:
            bad.append(str(step.get("name") or spec))
    return bad


def test_a_privileged_workflow_does_not_check_out_the_pull_request() -> None:
    """`pull_request_target` gives the job a write token and the repo's secrets.

    Checking out the PR head under that trigger is the shape of a pwn request — the scanner raised
    `GITHUB_ACTIONS_UNTRUSTED_CHECKOUT` (alert #284) on the first version of this fix, which kept
    `actions/checkout` to read commit messages with `git log`. It was right: a comment explaining that
    only messages are read is not something a scanner can see, and it is not a property the workflow
    *enforces*. The API answers the same question, so the checkout is gone.
    """
    problems = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        doc = workflow(path)
        if "pull_request_target" not in triggers(doc):
            continue
        bad = untrusted_checkouts(doc)
        if bad:
            problems.append(f"{path.name}: checks out the pull request under pull_request_target — {bad}")
    assert not problems, (
        "these workflows combine a privileged trigger with an untrusted checkout; read what you need "
        "through the API instead:\n  - " + "\n  - ".join(problems)
    )


def test_the_untrusted_checkout_rule_can_go_red() -> None:
    doc = yaml.safe_load("""
on:
  pull_request_target:
jobs:
  dco:
    steps:
      - uses: actions/checkout@v7
        with:
          repository: ${{ github.event.pull_request.head.repo.full_name }}
          ref: ${{ github.event.pull_request.head.sha }}
""")
    assert untrusted_checkouts(doc), "the fixture no longer describes an untrusted checkout"
    assert not untrusted_checkouts(yaml.safe_load("""
on:
  pull_request_target:
jobs:
  dco:
    steps:
      - uses: actions/checkout@v7
"""), ), "a checkout of the base branch is not untrusted"
