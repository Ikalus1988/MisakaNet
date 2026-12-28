#!/usr/bin/env python3
"""Decide whether a lesson pull request may be squash-merged automatically (issue #1777).

Why the decision is a pure function in its own file
---------------------------------------------------
`.github/workflows/auto-merge-lessons.yml` holds a write token and performs an
irreversible action (a squash merge). Everything *mechanical* about that decision is kept
here, offline and side-effect free, so the whole rule set is unit-testable without a
network and without a repository to mutate: the workflow fetches the facts with `gh api`,
this module says merge / wait / refuse, and the workflow only acts on the verdict.

The trust boundary matters as much as the rules: the workflow runs *this file from the
default branch*, never the copy a pull request may carry, because a PR that could rewrite
its own gate could approve itself.

Verdicts
--------
``merge``   every mechanical condition holds — squash-merge it.
``wait``    nothing is wrong, something is simply not finished (a check is still running,
            a required check has not been reported at all, the opt-in label is absent).
            The workflow stays quiet for pending checks, but comments once when a required
            check is absent so the missing report is visible without a retry storm.
``refuse``  a condition is violated and only a human (or a new commit) can clear it. The
            workflow posts exactly one comment naming the blocker.

Refusals are ordered: the first blocker found is the one reported. Deny-list labels are
checked first, so an explicit "do not merge" is never silently outranked by anything else.
An absent opt-in label is a ``wait`` (the workflow is opt-in; a PR that never asked for
auto-merge must not be commented on or merged by it), but the deny-list is checked *before*
that, because a human explicitly saying "do not merge" always wins and must be visible.

CLI
---
    python3 scripts/lesson_pr_mergeable.py --json '<payload>'
    python3 scripts/lesson_pr_mergeable.py --json - < payload.json   # what the workflow does

Prefer the second form in anything that builds the payload itself: a lesson pull request can carry
hundreds of paths, and on 2026-12-03 #6148's indented payload reached 133,302 bytes against Linux's
MAX_ARG_STRLEN of 131,072 — `--json "$(cat …)"` then dies with `Argument list too long` (exit 126),
which reads as an unexpected verdict rather than as a size problem.

prints ``<verdict>: <reason>`` and exits 0 for merge, 1 for refuse, 2 for wait. Exit 3
means the payload itself was unusable (bad JSON / not an object) and the caller must not
act on it — it is deliberately *not* 1, because 1 means "refuse", which posts a comment.

Payload shape (exactly what the workflow builds from the GitHub API)::

    {
      "files": ["lessons/contrib/foo.md"],          # changed paths
      "file_stats": {"lessons/contrib/foo.md": [42, 0]},  # path -> [additions, deletions]
      "checks": {"gate": "success", "provenance": "success",
                 "DCO / Signed-off-by": "success",
                 "test (ubuntu-latest, 3.12)": "success"},  # name -> conclusion
      "labels": ["auto-merge-lesson"],
      "draft": false,
      "review_state": "APPROVED",                   # latest review state per author
      "body": "..."                                 # the PR body (reserved)
    }
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Mapping, Sequence

# ── verdicts ─────────────────────────────────────────────────────────────────
MERGE = "merge"
WAIT = "wait"
REFUSE = "refuse"

EXIT_CODES = {MERGE: 0, REFUSE: 1, WAIT: 2}
# The payload was unusable; never 1, because 1 means "refuse" and posts a comment.
EXIT_BAD_PAYLOAD = 3

# ── the rules ────────────────────────────────────────────────────────────────
# The label a maintainer adds to opt a pull request into this channel.
OPT_IN_LABEL = "auto-merge-lesson"
# A human saying "not now" beats the opt-in label, whatever else is green.
DENY_LABELS = ("do-not-merge", "wip")

# Required checks by exact name...
# The DCO one is the **required context's own name**: since 2026-12-04 it is the name of the
# `DCO / Signed-off-by` job in `pr-checks.yml`, so the check run GitHub writes carries that name.
# It used to be `dco` — the *job id* of the deleted `dco-check.yml`, whose check run was always
# green (the job only reported a verdict through the API, it never failed). Requiring that one was
# requiring nothing; this one is the verdict itself.
#
# `audit-shape` was removed on 2026-12-06, by decision on #6192, because its producer fired on
# `pull_request_target` only, and every such run in this repository has been `startup_failure` since
# 2026-12-03T02:24Z (332/332 measured). A required check whose producer cannot start does not
# protect anything — it turns the whole lane into `wait` (exit 2), and `wait` is the one verdict that
# looks like success: green job, green check, no comment. Measured consequence: the lesson batches
# #6286 and #6314 sat CLEAN and unmergeable while this tuple asked for a check that no run could
# write.
#
# It came back on 2026-12-07 with the producer: `audit-shape` is now the **job name** in
# `pr-shape.yml`, which runs on `pull_request` and therefore gets its check run attached to the head
# commit even for a fork (read-only token, no extra write needed — the same mechanism that made
# `DCO / Signed-off-by` survive this outage). The comment/label half moved to
# `pr-shape-notify.yml`, which is delivery only and cannot change the verdict.
#
# What was NOT traded away, and why this is not "we removed a gate":
#
# * The check still exists and still runs. This tuple is the *auto-merge* lane's opinion, not the
#   ruleset's required set, so a human-reviewed pull request is unaffected either way.
# * This lane's own scope rule (`_evaluate_files`) already refuses every path outside `lessons/`
#   plus an explicit generated-file allowlist. Packaging damage, a root-level solution dump, a new
#   top-level directory and a README rewrite are all "file(s) outside lessons/" here — the classes
#   `audit-shape` is best known for are refused one step earlier, by the gate that actually runs.
# * `tests/test_lesson_pr_mergeable.py` asserts that the name in this tuple and the producer's job
#   name are the same string, so the check cannot be retired by renaming one of them.
REQUIRED_CHECKS = ("gate", "provenance", "DCO / Signed-off-by", "audit-shape")
# ...plus every matrix leg of the cross-platform test job ("test (os, python)").
REQUIRED_CHECK_PREFIXES = ("test (",)

LESSONS_DIR = "lessons/"
# lessons/index.md is the corpus index: it gains **one line per new lesson** and must never lose one.
# The allowance was a flat `+1` until 2026-11-20, which meant a batch of two or more converted intakes
# could never merge itself: measured on #5416, the decider answered
# `refuse: lessons/index.md must be at most a one-line addition: +2/-0 (allowed: +1/-0)` for a PR that
# had added exactly two lessons. Anything beyond "one line per added lesson" (a bulk re-index) still
# goes through a human, see docs/maintainer/auto-merge-lessons.md.
INDEX_PATH = "lessons/index.md"
INDEX_MIN_ADDITIONS = 1

# The generators rewrite these from `lessons/`, so a conversion PR cannot be lessons-only: the corpus
# snapshot, the OKF export, the counts, the site pages and the ranking fixture all move with it. They
# are listed here rather than allowed by directory, because "docs/**" would let a PR change the site
# itself — and every path here is written by a generator that runs from `lessons/`, so listing it
# is not a promise about its content, only about who writes it.
#
# "Who writes it" is not always "a generator this gate re-runs": `docs/index.html` is rewritten by
# `sync_lesson_count.py` (a main-side step below), while `docs/search/index.html` is only *partly*
# generated — see its entry.
GENERATED_PATHS = frozenset({
    "data/lessons.json",
    "data/okf/lessons.jsonl",
    "data/public-vocabulary.json",
    "docs/.generated-pages.json",
    "docs/.well-known/llms.txt",
    "docs/_lessons_count.txt",
    "docs/_redirects",
    "docs/data/lessons-lite.json",
    "docs/data/lessons.json",
    "docs/index.html",
    # `docs/index.html`'s sibling. `build_lesson_pages.py` injects the per-topic counts into
    # both pages from one loop (`for page, limits in ((SEARCH_PAGE, …), (HOME_PAGE, …))`), so an
    # intake batch that moves a topic count rewrites this file too — and was refused for it:
    # measured on #6168, `refuse: file(s) outside lessons/: docs/search/index.html` while all 29
    # checks were green. SEARCH_PAGE was added to that loop in #5971, which did not touch this set;
    # the entry was simply missed, not withheld.
    #
    # Unlike the paths around it, no generator the gate re-runs overwrites this one:
    # `build_lesson_pages.py` is not a main-side step, and `scripts/ci/check_dist_diff.py` lists
    # this path in neither `DIST_ONLY` nor `MAIN_SIDE`. Its freshness is pinned by tests instead —
    # `tests/test_lesson_count_ssot.py` and `tests/test_lesson_page_generator.py` both read it.
    # Listing it here says "the generator writes this", not "the gate verifies this".
    "docs/search/index.html",
    "docs/llms.txt",
    # `docs/llms-full.txt` is regenerated by `scripts/update_lessons_json.py` on every corpus change
    # and is listed in `scripts/ci/check_dist_diff.py`'s `MAIN_SIDE`. When it joined that chain
    # (#7159) this allowlist was not updated, so every intake batch PR after 2026-12-28 was refused
    # with `file(s) outside lessons/: docs/llms-full.txt` while all checks were green (#7230 sat
    # open for ten hours and the two-hourly converter kept force-pushing more lessons onto it).
    "docs/llms-full.txt",
    "docs/sitemap.xml",
    "docs/trust-semantics.md",
    "tests/fixtures/ranking-snapshot.json",
})
# Prefixes the page generator owns wholesale (one directory per lesson / per topic).
GENERATED_PREFIXES = ("docs/lessons/", "docs/topics/")

# Conclusions that mean "not finished yet" — the workflow will see this PR again.
PENDING_CONCLUSIONS = frozenset(
    {"", "pending", "queued", "in_progress", "requested", "waiting", "expected"}
)
SUCCESS_CONCLUSION = "success"

CHANGES_REQUESTED = "changes_requested"


def _norm(value: Any) -> str:
    """Lower-cased, stripped text for a field that came out of JSON or the GitHub API."""
    return "" if value is None else str(value).strip().lower()


def mergeable_is_clean(value: Any) -> bool:
    """Is this `mergeable` field the "no conflicts" answer, in either API's spelling?

    ``GET /repos/{owner}/{repo}/pulls/{n}`` (REST) reports ``mergeable`` as a JSON
    **boolean** — ``true``, ``false``, or ``null`` while GitHub is still computing it.
    GraphQL reports the *enum string* ``MERGEABLE``. The pre-merge re-check in
    ``.github/workflows/auto-merge-lessons.yml`` read the REST endpoint but compared the
    value to the GraphQL spelling, so it refused every candidate and the channel could
    never merge anything: on the first real run the decision was *merge* and the re-check
    still said "no longer a clean candidate (mergeable=true …)". Accept both shapes —
    the cost of accepting the enum form from a REST read is zero, and reading the wrong
    shape silently disables the whole channel.

    ``null``/``None`` is *not* clean: GitHub computes this field lazily, and the caller
    is expected to retry.
    """
    if value is True:
        return True
    return _norm(value) == "mergeable"


def _required_check_names(checks: Mapping[str, Any]) -> list[str]:
    """The names this PR is required to have green: the fixed four plus every `test (`."""
    fixed = list(REQUIRED_CHECKS)
    matrix = sorted(
        name
        for name in checks
        if isinstance(name, str)
        and name.startswith(REQUIRED_CHECK_PREFIXES)
        and name not in REQUIRED_CHECKS
    )
    return fixed + matrix


def _evaluate_checks(
    checks: Mapping[str, Any],
    held_runs: Sequence[Mapping[str, Any]] = (),
    broken_runs: Sequence[Mapping[str, Any]] = (),
) -> tuple[str, str]:
    """Every required check green? Returns (merge, "") when yes, else (verdict, reason).

    A conclusion that is not `success` refuses; a required check that is missing or still
    running only waits, because the workflow is re-triggered when it finishes.

    `held_runs` is the difference between *absent* and *held* (#5618). A run created on a
    `action_required` head has not run yet, so it publishes no check-run at all — and "gate (absent)"
    sends a reader looking for a failing check that does not exist, when the remedy is to approve
    the run. Naming that state is the whole fix; the verdict stays `wait`, because a held run is
    still work that has not happened.

    `broken_runs` is the same distinction for the other way a producer can be silent (#6192): a
    workflow that **fails to start** (`startup_failure`) publishes no check-run and no log, so the
    check reads as `absent` and the reader is sent to look for a check that was never created. That
    is the difference between "nobody has run this yet" and "the thing that runs it is broken", and
    only the second is worth escalating. The verdict is still `wait`: nothing here is mergeable.
    """
    not_successful: list[str] = []
    unfinished: list[str] = []
    for name in _required_check_names(checks):
        if name not in checks:
            unfinished.append(f"{name} (absent)")
            continue
        conclusion = _norm(checks[name])
        if conclusion in PENDING_CONCLUSIONS:
            unfinished.append(f"{name} ({conclusion or 'pending'})")
        elif conclusion != SUCCESS_CONCLUSION:
            not_successful.append(f"{name} ({conclusion})")

    if not_successful:
        return REFUSE, "required check(s) not successful: " + ", ".join(not_successful)
    if unfinished:
        reason = "required check(s) not green yet: " + ", ".join(unfinished)
        if held_runs:
            # Deliberately not mapped onto individual check names: a workflow run's `name` is the
            # workflow, not the job, so claiming "this held run is the `gate` check" would be a guess.
            # What is measured — N runs on this head are waiting for approval — is the actionable part.
            where = ", ".join(
                f"{run.get('name') or 'a workflow'} ({run.get('html_url') or 'no url'})"
                for run in list(held_runs)[:5]
            )
            more = "" if len(held_runs) <= 5 else f", +{len(held_runs) - 5} more"
            reason += (
                " — but this head has "
                f"{len(held_runs)} run(s) held awaiting approval (`action_required`), so they are "
                f"held rather than missing: {where}{more}. Approve them and this decides again."
            )
        if broken_runs:
            where = ", ".join(
                f"{run.get('name') or 'a workflow'} ({run.get('html_url') or 'no url'})"
                for run in list(broken_runs)[:5]
            )
            more = "" if len(broken_runs) <= 5 else f", +{len(broken_runs) - 5} more"
            reason += (
                " — and "
                f"{len(broken_runs)} run(s) on this head **failed to start** (`startup_failure`, so "
                f"they have no log and publish no check at all): {where}{more}. That is a broken "
                "producer, not a check nobody has run: fix why it cannot start before waiting on it."
            )
        return WAIT, reason
    return MERGE, ""


def _evaluate_files(
    files: Sequence[str], file_stats: Mapping[str, Any]
) -> tuple[str, str]:
    """Every changed path under lessons/, and lessons/index.md only gains one line."""
    if not files:
        # An empty file list cannot be told apart from a failed fetch, and "every path is
        # under lessons/" is vacuously true for it — never merge on that.
        return WAIT, "no changed files reported — scope could not be verified"

    def _generated(path: str) -> bool:
        return path in GENERATED_PATHS or path.startswith(GENERATED_PREFIXES)

    outside = sorted(
        path for path in files
        if not path.startswith(LESSONS_DIR) and not _generated(path)
    )
    if outside:
        shown = ", ".join(outside[:10])
        more = "" if len(outside) <= 10 else f" (+{len(outside) - 10} more)"
        return REFUSE, f"file(s) outside {LESSONS_DIR}: {shown}{more}"

    # A PR of generated output alone is refused: the generators are the only writer of those paths,
    # and a diff that changed nothing under `lessons/` cannot have produced this output. The
    # conversion PRs this rule exists for always carry at least one lesson.
    if not any(path.startswith(LESSONS_DIR) for path in files):
        return REFUSE, f"no lesson file changed — {LESSONS_DIR} output alone is not a conversion"

    if INDEX_PATH in files:
        stats = file_stats.get(INDEX_PATH)
        if stats is None:
            return WAIT, f"{INDEX_PATH} is touched but its line stats are unknown"
        try:
            additions, deletions = int(stats[0]), int(stats[1])
        except (TypeError, ValueError, IndexError, KeyError):
            return WAIT, f"{INDEX_PATH} stats are unreadable: {stats!r}"
        allowed = index_additions_allowed(files, file_stats)
        if deletions > 0 or additions > allowed:
            return (
                REFUSE,
                f"{INDEX_PATH} must be at most a one-line-per-new-lesson addition: "
                f"+{additions}/-{deletions} (allowed: +{allowed}/-0)",
            )
    return MERGE, ""


def index_additions_allowed(files: Sequence[str], file_stats: Mapping[str, Any]) -> int:
    """One index line per **newly added** lesson file, and never fewer than one.

    The generators write one `lessons/index.md` line per lesson, so a batch that converts two intakes
    legitimately adds two lines. A flat allowance of one made every multi-lesson batch unmergeable by
    the channel that exists to merge lesson batches (#5416, 2026-11-20). The floor stays at one so a
    single-lesson PR keeps the old allowance, and a lesson whose stats are unreadable contributes
    nothing rather than a guess.
    """
    added = 0
    for path in files:
        if path == INDEX_PATH or not path.startswith(LESSONS_DIR):
            continue
        stats = file_stats.get(path)
        try:
            additions, deletions = int(stats[0]), int(stats[1])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if additions > 0 and deletions == 0:
            added += 1
    return max(INDEX_MIN_ADDITIONS, added)


def decide(
    files: list[str],
    checks: dict[str, str | None],
    labels: list[str],
    draft: bool,
    review_state: str,
    body: str = "",
    file_stats: Mapping[str, Any] | None = None,
    held_runs: Sequence[Mapping[str, Any]] = (),
    broken_runs: Sequence[Mapping[str, Any]] = (),
) -> tuple[str, str]:
    """Return ``(verdict, reason)`` for one pull request. Pure: no IO, no network.

    ``body`` is accepted so the payload shape is complete and stable; no rule reads it
    today (an opt-out marker in the body would be invisible to the label check the
    workflow also performs, so it would be a trap rather than a feature).
    """
    changed = [str(path) for path in (files or [])]
    check_map = dict(checks or {})
    label_set = {_norm(label) for label in (labels or [])}
    stats = dict(file_stats) if file_stats else {}

    denied = sorted(label for label in label_set if label in DENY_LABELS)
    if denied:
        return REFUSE, "deny-list label(s) present: " + ", ".join(denied)

    if OPT_IN_LABEL not in label_set:
        return (
            WAIT,
            f"label '{OPT_IN_LABEL}' is not present — this channel is opt-in only",
        )

    if draft:
        return REFUSE, "the pull request is still a draft"

    if _norm(review_state) == CHANGES_REQUESTED:
        return REFUSE, "a review requests changes (CHANGES_REQUESTED)"

    verdict, reason = _evaluate_files(changed, stats)
    if verdict != MERGE:
        return verdict, reason

    verdict, reason = _evaluate_checks(check_map, held_runs, broken_runs)
    if verdict != MERGE:
        return verdict, reason

    return (
        MERGE,
        f"lessons-only diff ({len(changed)} file(s)), all required checks green, "
        f"label '{OPT_IN_LABEL}' present, not a draft, no changes requested",
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point: print ``<verdict>: <reason>`` and exit 0/1/2 (3 = bad payload)."""
    parser = argparse.ArgumentParser(
        prog="lesson_pr_mergeable.py",
        description=(
            "Decide whether a lesson pull request may be squash-merged automatically. "
            "Prints '<verdict>: <reason>'. Exits 0 for merge, 1 for refuse, 2 for wait, "
            "3 when the payload itself is unusable."
        ),
    )
    parser.add_argument(
        "--json",
        dest="payload",
        required=True,
        metavar="JSON",
        help="the decision payload as a JSON object, or '-' to read it from stdin",
    )
    args = parser.parse_args(argv)

    raw = sys.stdin.read() if args.payload == "-" else args.payload
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError) as exc:
        print(f"error: --json is not valid JSON: {exc}", file=sys.stderr)
        return EXIT_BAD_PAYLOAD

    if not isinstance(payload, dict):
        print("error: --json must be a JSON object", file=sys.stderr)
        return EXIT_BAD_PAYLOAD

    verdict, reason = decide(
        files=payload.get("files") or [],
        checks=payload.get("checks") or {},
        labels=payload.get("labels") or [],
        draft=bool(payload.get("draft")),
        review_state=payload.get("review_state") or "",
        body=payload.get("body") or "",
        file_stats=payload.get("file_stats") or {},
        held_runs=payload.get("held_runs") or [],
        broken_runs=payload.get("broken_runs") or [],
    )
    print(f"{verdict}: {reason}")
    return EXIT_CODES[verdict]


if __name__ == "__main__":
    sys.exit(main())
