#!/usr/bin/env python3
"""The required DCO context is the **job's name** — one producer, one criterion, no second opinion.

This file used to be `test_dco_reports_both_status_forms.py`, and its premise was the opposite one:
that the required context had to be reported **twice** — as a check run *and* as a commit status.

That premise came from a real measurement. Measured 2026-09-25 on #2209: the head carried a green
`DCO / Signed-off-by` **check run** (two of them, after a `workflow_dispatch` re-report) and the
ruleset still answered

    Repository rule violations found
    Required status check "DCO / Signed-off-by" is expected.

with `PUT /pulls/2209/merge` → 405 and `mergeable_state: blocked`. Posting the *same* verdict through
the statuses API (`POST /statuses/{sha}`, context `DCO / Signed-off-by`, state `success`) merged it
immediately (200, squash). The mechanism was never established — what was established was that one
required context can go unsatisfied by an invisible evaluation, which is the "merge ghost" this
repository has been working around (see `docs/agents/repo-operations.md` §4).

So the workflow reported both forms, and the risk that introduced was a **false green**: two reports
of one verdict can disagree, and the ruleset may read the wrong one.

**Since 2026-12-04 there is only one report, and GitHub writes it.** `DCO / Signed-off-by` is the
name of a job in `pr-checks.yml`, so GitHub creates the check run itself and attaches it to the
pull request's head commit. That removes the whole class of problem:

* no second producer, so no two verdicts to disagree;
* no `checks: write` / `statuses: write`, so the job runs on a **fork** pull request (a fork's
  `GITHUB_TOKEN` is read-only — the old API producer answered 403 there, and 12 of the 14 open pull
  requests sat at "Expected — waiting for status to be reported" for 17 days);
* no privileged trigger, so it cannot be one of the `pull_request_target` runs that GitHub failed to
  start for this repository from 2026-12-03T11:40:35Z on (every one: `conclusion: startup_failure`,
  zero jobs, no log).

The criterion itself is the **shared action** (`.github/actions/dco-audit`) that the `audit` job
already runs — one implementation, and the same one the mutation audit proves can still go red
(`scripts/gate_mutation_audit.py` drives that action's own scan step).

The rules below are what keeps it that way. They are about the *mechanism*, so they are asserted
from the workflow files rather than remembered.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "pr-checks.yml"
ACTION = REPO / ".github" / "actions" / "dco-audit" / "action.yml"

#: The context the ruleset binds (ruleset 23826057, `required_status_checks`).
CONTEXT = "DCO / Signed-off-by"

#: The shared action that implements the criterion. A workflow that decides DCO any other way is a
#: second implementation — and the repository had two for months: this action's
#: `grep -qE "Signed-off-by: .* <.*>"` and the API scan `dco-check.yml` used to run, which agreed on
#: almost nothing (one wanted a name and an email in angle brackets, the other only the word).
SHARED_ACTION = "./.github/actions/dco-audit"

#: The criterion, as the shared action writes it. It belongs to that file alone.
CRITERION = "Signed-off-by: .* <.*>"


def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def job() -> dict:
    return workflow()["jobs"]["dco"]


def steps() -> list[dict]:
    return job()["steps"]


def step_using(fragment: str) -> dict:
    for step in steps():
        if fragment in str(step.get("uses") or "") or fragment in str(step.get("name") or ""):
            return step
    raise AssertionError(f"no step like {fragment!r} in {WORKFLOW.name}'s dco job")


def triggers(doc: dict) -> set[str]:
    got = doc.get("on") or doc.get(True) or {}
    if isinstance(got, str):
        return {got}
    if isinstance(got, list):
        return set(got)
    return set(got)


def test_the_required_context_is_the_job_name_verbatim() -> None:
    """The ruleset binds a string, so the job's name has to be that string — character for character.

    Ruleset 23826057 has no integration id: it compares the *context* GitHub reports, which for a
    job is the job's `name:`. A slash is legal in a check name — this repository already has
    `publish badges/install.json (data branch)`, and GitHub reports that name verbatim.
    """
    assert job().get("name") == CONTEXT, (
        f"the job is named {job().get('name')!r}, but the ruleset requires the context "
        f"{CONTEXT!r}; the check GitHub reports is the job's name, so a different name is a context "
        f"nobody is waiting for"
    )


def test_the_workflow_runs_on_pull_request_and_never_on_pull_request_target() -> None:
    """The whole point: the privileged event is the one GitHub stopped starting.

    Measured 2026-12-04: every `pull_request_target` run in this repository failed to start from
    2026-12-03T11:40:35Z on (`conclusion: startup_failure`, zero jobs, no log), while `pull_request`
    runs on the same commit in the same minute were green.
    """
    trig = triggers(workflow())
    assert "pull_request" in trig, (
        f"the workflow triggers on {sorted(trig)}; without `pull_request` it never runs on a pull "
        f"request at all"
    )
    assert "pull_request_target" not in trig, (
        "the workflow triggers on `pull_request_target` again; that event's startup path failed for "
        "this repository from 2026-12-03T11:40:35Z on, and a required context attached to it goes "
        "missing without a trace"
    )


def test_the_job_cannot_skip_itself_for_a_pull_request() -> None:
    """A skipped job leaves the context unreported, and the ruleset waits forever.

    The job may be conditioned on the *event type* — a manual dispatch has no pull request, and
    scanning an empty range would report a green context it never checked — but never on the pull
    request's content: not its author, not its label, not its draft state. The old `dco-check.yml`
    had `if: github.event.pull_request.user.login != 'release-please[bot]'`, and under the job-name
    mechanism a skip means the required context is missing for exactly those pull requests.
    """
    condition = str(job().get("if") or "")
    if not condition:
        return
    assert "github.event.pull_request" not in condition, (
        f"the job that owns the required context carries `if: {condition}` — it can skip itself, and a "
        f"skipped job leaves the context unreported for the pull requests it excludes"
    )
    assert "github.event_name" in condition, (
        f"the job's condition `{condition}` is not about the event type; the only condition this job "
        f"may carry is \"is this a pull request at all\""
    )


def test_the_scan_is_the_shared_action() -> None:
    """One implementation of the criterion, and it is the one the `audit` job already runs.

    The repository had two DCO implementations for months — the shared action's
    `Signed-off-by: .* <.*>` and the API scan in the old `dco-check.yml` — and they disagreed about
    what a signed commit looks like. A required context must have exactly one answer.
    """
    scan = step_using("dco-audit")
    assert str(scan.get("uses") or "").strip() == SHARED_ACTION, (
        f"the DCO scan runs {scan.get('uses')!r}, not the shared action {SHARED_ACTION!r}; a second "
        f"implementation of the criterion is a second answer to a required question"
    )


def test_the_criterion_lives_in_the_shared_action_and_nowhere_else() -> None:
    """The trailer test is written down once, in the action that owns it."""
    assert CRITERION in ACTION.read_text(encoding="utf-8"), (
        f"the shared action no longer contains the criterion {CRITERION!r}; the rules below are "
        f"written against it"
    )
    offenders = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        if CRITERION in path.read_text(encoding="utf-8"):
            offenders.append(path.name)
    assert not offenders, (
        f"the DCO criterion is copied into {offenders}; it belongs to the shared action alone, or the "
        f"two copies will drift"
    )


def test_the_scan_covers_the_pull_requests_own_range() -> None:
    """`base..head` of *this* pull request — not the tip alone, and not a range from somewhere else.

    `git rev-list --no-merges base..head` is what the action scans, so the inputs have to be the
    pull request's own two shas. The mutation audit's "unsigned-middle-commit" mutation exists
    because a gate that only reads the tip stays green when an earlier commit is unsigned.
    """
    scan = step_using("dco-audit")
    spec = scan.get("with") or {}
    assert "github.event.pull_request.base.sha" in str(spec.get("base-sha") or ""), (
        f"the scan's base is {spec.get('base-sha')!r}; it has to be the pull request's base sha"
    )
    assert "github.event.pull_request.head.sha" in str(spec.get("head-sha") or ""), (
        f"the scan's head is {spec.get('head-sha')!r}; it has to be the pull request's head sha"
    )


def test_the_checkout_can_see_the_whole_range() -> None:
    """A shallow clone makes `base..head` empty, and an empty range is a **green** verdict.

    The shared action runs `git rev-list --no-merges base..head 2>/dev/null || echo ""` — it cannot
    tell "no commits" from "the commits are not here". A default checkout is depth 1, so the range
    would come back empty and every pull request would be reported as signed. `fetch-depth: 0` is
    what makes the criterion mean anything.
    """
    checkout = step_using("actions/checkout")
    spec = checkout.get("with") or {}
    assert spec.get("fetch-depth") == 0, (
        f"the DCO job's checkout is fetch-depth {spec.get('fetch-depth')!r}; the scan needs the whole "
        f"range, and a shallow one makes it empty — which reads as \"all commits are signed\""
    )


def test_an_unsigned_commit_fails_the_job() -> None:
    """The job's conclusion **is** the verdict now, so it has to fail on an unsigned commit.

    If the step only warned, GitHub would write `DCO / Signed-off-by: success` on a pull request
    whose commits are unsigned, and the merge would go through.
    """
    fail = step_using("Fail on DCO Violation")
    condition = str(fail.get("if") or "")
    assert "dco-passed == 'false'" in condition, (
        f"the failing step is conditioned on {condition!r}; it has to be the scan's own verdict"
    )
    assert "exit 1" in str(fail.get("run") or ""), "the failing step does not fail the job"


def test_the_step_cannot_fail_quietly() -> None:
    """`continue-on-error` would keep the job green while the verdict is not reported.

    That is the shape that hid the 403 for 17 days: the API call failed, the catch logged it, the
    workflow reported green, and the pull request waited.
    """
    for step in steps():
        assert step.get("continue-on-error") is not True, (
            f"the step {step.get('name')!r} carries `continue-on-error: true`; the job's conclusion is "
            f"the required context, so it must not be able to stay green"
        )


def test_the_job_asks_for_no_write_scope() -> None:
    """The job only has to *read* the pull request, which is why a fork PR gets the context too.

    A fork's `GITHUB_TOKEN` is read-only: that is what made the old API producer useless there
    (12 PRs blocked for 17 days, each showing a green workflow run). A job that only reads needs
    nothing but `contents: read`.
    """
    permissions = job().get("permissions") or {}
    for scope in ("checks", "statuses", "issues", "pull-requests", "contents"):
        assert permissions.get(scope) != "write", (
            f"the DCO job asks for {scope}: write ({permissions}); the verdict is the job's "
            f"conclusion, so nothing here needs to write anything"
        )


def test_the_workflow_does_not_create_the_context_itself() -> None:
    """One producer. A second report of the same context is a second verdict, and they can disagree.

    The old file wrote the verdict twice — as a check run through `checks.create` and as a commit
    status through `createCommitStatus` — because the ruleset had been observed to consider the
    context unsatisfied while the check run was green (#2209). The mechanism behind that was never
    established, and the price of the workaround was two producers for one required context. Now
    that GitHub writes the check run, the workflow must not write it too: a workflow that creates the
    context by API needs a write token, which a fork pull request does not have.

    Only the **steps** are read, not the file: prose about the old mechanism is not a producer.
    """
    for job_name, spec in (workflow().get("jobs") or {}).items():
        for step in (spec or {}).get("steps") or []:
            body = str((step.get("with") or {}).get("script") or "") + str(step.get("run") or "")
            for call in ("checks.create", "createCommitStatus"):
                assert call not in body, (
                    f"the job {job_name!r} calls `{call}`; the required context is the DCO job's name "
                    f"now, and a second producer is a second verdict — on a fork PR the API call "
                    f"answers 403 anyway"
                )


def test_the_files_python_is_reading_are_the_real_ones() -> None:
    """Guard the guard: a renamed step or job would make every rule above vacuous."""
    data = workflow()
    assert "dco" in data["jobs"], list(data["jobs"])
    assert "audit" in data["jobs"], list(data["jobs"])
    assert len(steps()) >= 3, steps()
    assert WORKFLOW.is_file() and ACTION.is_file()
    with pytest.raises(AssertionError):
        raise AssertionError("this file is the real one")


# ── the watcher: the automation that notices a missing context must itself be running ──────────
#
# Added 2026-12-06. `dco-context-watch.yml` shipped with #6213 on 2026-12-04 and **failed all 30 of
# its first runs**, every one on the same line, and nothing said so — the second half of vol 58 §1's
# shape: the watcher was red, and a red watcher is equivalent to no watcher because the thing it
# reports is "nothing showed up", which also looks like "nothing is wrong".
#
# The crash: `github.paginate(route, params, (response) => response.data.check_runs)`. Under
# `actions/github-script@v9` the third argument receives the **data**, so `response.data` was
# `undefined`, the mapper returned `undefined`, and `runs.some((r) => r.name === CONTEXT)` threw
# `TypeError: Cannot read properties of undefined (reading 'name')`.

WATCHER = WORKFLOWS / "dco-context-watch.yml"


def _github_script(doc: dict) -> str:
    """Every `actions/github-script` body in a workflow, concatenated."""
    bodies = []
    for job in doc.get("jobs", {}).values():
        for step in job.get("steps", []):
            if str(step.get("uses", "")).startswith("actions/github-script"):
                bodies.append(str(step.get("with", {}).get("script", "")))
    assert bodies, "no actions/github-script step — this reader is looking at the wrong file"
    return "\n".join(bodies)


def test_the_watcher_watches_the_same_context_name_it_produces() -> None:
    """A watcher bound to a different string reports on a context nobody requires."""
    body = _github_script(yaml.safe_load(WATCHER.read_text(encoding="utf-8")))
    assert f"CONTEXT = '{CONTEXT}'" in body, (
        f"{WATCHER.name} does not bind CONTEXT = {CONTEXT!r}, so it watches a different string than "
        f"the job in {WORKFLOW.name} produces")


def _code_only(script: str) -> str:
    """The script with `//` comments removed.

    The assertions below name `checks.listForRef` and `check_runs`, and this repository has already
    been bitten once by a comment satisfying a text-shaped assertion (vol 58 §5: a note mentioning
    `--post-deploy` 876 characters before the step made "probe after deploy" read as "probe before
    deploy"). Comments here explain the very call they would otherwise prove exists.
    """
    return "\n".join(re.sub(r"//.*$", "", line) for line in script.splitlines())


def test_the_watcher_reads_check_runs_without_a_paginate_mapper() -> None:
    """The exact call that failed 30 runs: a mapper dereferencing `.data`, which v9 does not pass."""
    body = _code_only(_github_script(yaml.safe_load(WATCHER.read_text(encoding="utf-8"))))
    assert "checks.listForRef" in body, (
        "the watcher no longer reads check runs — the context is produced as a check run by the job "
        "name, so the commit-status API cannot answer for it")
    assert "check_runs" in body, "the watcher does not read `.check_runs` from the response"


def test_the_watcher_pages_through_check_runs() -> None:
    """One page is not enough: this repository has measured 187 check runs on a single head commit.

    A capped read that happens to omit `DCO / Signed-off-by` reports a gap that is not there, and
    the watcher's whole output is an issue saying a context never appeared — so a false gap is the
    expensive direction. `tests/test_github_list_reads_paginate.py` holds the measurement; this
    asserts the shape that respects it, from code rather than from the comment that describes it.
    """
    body = _code_only(_github_script(yaml.safe_load(WATCHER.read_text(encoding="utf-8"))))
    arguments = _call_arguments(body, "checks.listForRef")
    assert re.search(r"\bpage\b", arguments), (
        "the check-run read is not paginated — with 187 check runs measured on one head commit, a "
        "single page can miss `DCO / Signed-off-by` and report a gap that is not there. The "
        "assertion is on *this call's* arguments, not on the file: the watcher also paginates its "
        "pull-request list, and a bare `github.paginate` search passes on that one instead.")
    assert re.search(r"batch\.length\s*<\s*PER_PAGE", body) and "total_count" not in body.split("PER_PAGE")[1][:600], (
        "the loop must stop on a **short page**, not on `total_count`: `?? 0` made an absent count "
        "mean 'we have everything' and stopped after page 1, which is the truncation this loop "
        "exists to prevent (cf. scripts/workers_builds_watch.py, which says the same)")


def _call_arguments(source: str, callee: str) -> str:
    """The argument list of the first `callee(...)` call, by paren matching."""
    start = source.index(callee)
    open_paren = source.index("(", start)
    depth = 0
    for index in range(open_paren, len(source)):
        char = source[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return source[open_paren + 1:index]
    raise AssertionError(f"unbalanced parentheses in the {callee} call")


def test_the_watcher_context_name_is_code_not_a_comment() -> None:
    """`CONTEXT = '…'` must be a statement, not prose inside a comment about the context."""
    body = _code_only(_github_script(yaml.safe_load(WATCHER.read_text(encoding="utf-8"))))
    assert re.search(rf"CONTEXT\s*=\s*['\"]{re.escape(CONTEXT)}['\"]", body), (
        f"the watcher does not assign CONTEXT = {CONTEXT!r} in code")


@pytest.mark.parametrize("workflow", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_no_workflow_passes_a_paginate_mapper_that_derefs_data(workflow: Path) -> None:
    """The shape, repo-wide: `github.paginate(route, params, (r) => r.data.x)` returns `undefined`.

    github-script's third argument is the response *data* under v9, so an `.data` dereference inside
    it yields `undefined`, `paginate` collects `[undefined]`, and the first property read throws. The
    one call in this repository did exactly that and failed every run for two days.
    """
    text = workflow.read_text(encoding="utf-8")
    for mapper in _paginate_mappers(text):
        assert ".data" not in mapper, (
            f"{workflow.name}: `github.paginate` is passed a mapper that dereferences `.data` "
            f"({mapper.strip()[:80]!r}). Under actions/github-script v9 that argument is the data "
            "itself, so `.data` is undefined and the call throws on the first property read. "
            "Drop the mapper and paginate the plain array."
        )


def _paginate_mappers(text: str) -> list[str]:
    """The third argument of every `github.paginate(...)` call, if it has one.

    A scanner rather than a regex, because the argument list contains nested calls, template
    literals and commas inside strings — the first version counted those and reported a mapper for
    every `paginate` call in the repository (96 failures, 0 real). String state is tracked so a
    comma inside `'a, b'` cannot split an argument.
    """
    found: list[str] = []
    for match in re.finditer(r"github\.paginate\(", text):
        index = match.end()
        depth = 0
        commas: list[int] = []
        quote: str | None = None
        while index < len(text):
            char = text[index]
            if quote is not None:
                if char == "\\":
                    index += 2
                    continue
                if char == quote:
                    quote = None
            elif char in "'\"`":
                quote = char
            elif char in "([{":
                depth += 1
            elif char in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif char == "," and depth == 0:
                commas.append(index)
            index += 1
        if len(commas) >= 2:
            found.append(text[commas[1] + 1:index])
    return found
