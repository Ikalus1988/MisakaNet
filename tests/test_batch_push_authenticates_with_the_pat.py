#!/usr/bin/env python3
"""A batch branch pushed with `GITHUB_TOKEN` produces pull requests that can never merge.

`pull_request` runs triggered by a `GITHUB_TOKEN`-authenticated push are created **held**
(`conclusion: action_required`). A held run publishes no check-run at all, so the five required
checks never report, the pull request sits `BLOCKED` forever — and every workflow run says
`success`. Nothing is red; the only symptom is that the queue stops shrinking.

Measured on this workflow:

* 2026-12-02 00:59Z — the batch's pull request was **opened** through `gh` with the PAT, so the
  event's actor was `Ikalus1988` and all 15 workflows executed.
* the same branch's pushes at 03:02Z / 05:11Z / 06:07Z — actor `github-actions[bot]`, **every run
  held**.
* the 2026-11-30 batch's 16:05Z push is the earliest held run this scan found; the 11-29 branch's
  pull_request runs still executed.

Net effect: **0 batches merged after #5978 (2026-11-29T12:42:24Z)** and nothing anywhere was red.

The fix is two halves that only work together, so each is asserted separately:

1. `persist-credentials: false` on `actions/checkout`. Without it the stored `GITHUB_TOKEN` header
   is in the local git config, and `git -c http.extraheader=…` **appends** a second Authorization
   header rather than replacing it — the server uses the checkout's. Measured 2026-09-19 in
   `auto-sync-prs.yml`: the sync's pushes carried `actor=github-actions[bot]` while the workflow
   believed it was using the PAT.
2. the PAT inside a `git -c http.extraheader` **on the push itself**, with `credential.helper=`
   cleared so a missing or renamed secret fails loudly instead of quietly falling back to a stored
   credential — that fallback is the bug, and leaving it reachable brings the silent version back.

Each assertion below was mutated once (bared push / persisted credentials / `exit 0` instead of
`exit 1`) and each mutation turned exactly this file red.
"""
from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="PyYAML reads the workflow's steps")

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "intake-batch-convert.yml"
#: The one step that commits, pushes and opens the pull request.
STEP = "Open the batch pull request"


def _document() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _script(name_fragment: str) -> str:
    for job in _document()["jobs"].values():
        for step in job.get("steps") or []:
            if name_fragment in (step.get("name") or ""):
                return step.get("run") or ""
    raise AssertionError(f"no step whose name contains {name_fragment!r}")


def _code(name_fragment: str) -> str:
    """The step's shell without its comments — a comment may *name* the call it explains."""
    return "\n".join(line.split("#", 1)[0] for line in _script(name_fragment).splitlines())


def _checkout() -> dict:
    for job in _document()["jobs"].values():
        for step in job.get("steps") or []:
            if str(step.get("uses") or "").startswith("actions/checkout"):
                return step
    raise AssertionError("no actions/checkout step")


def test_the_checkout_does_not_persist_a_credential() -> None:
    """Otherwise the stored `GITHUB_TOKEN` header wins over the PAT (appended, not replaced)."""
    assert (_checkout().get("with") or {}).get("persist-credentials") is False, (
        "actions/checkout must not persist credentials here: the push authenticates with the PAT, "
        "and a stored header is appended alongside it — the server then uses the bot's"
    )


def test_the_push_authenticates_with_the_pat() -> None:
    script = _code(STEP)
    assert 'AUTH_HEADER="AUTHORIZATION: basic' in script, (
        "the push must carry the PAT in an Authorization header"
    )
    assert 'git -c credential.helper= -c http.extraheader="$AUTH_HEADER" push --force -u origin "$BRANCH"' in script, (
        "the branch must be pushed with the PAT header, and with the credential-helper chain cleared "
        "so nothing else can authenticate it"
    )


def test_no_bare_push_is_left_behind() -> None:
    """A second, unauthenticated push would silently win the race nobody is watching."""
    script = _code(STEP)
    for bare in ("git push --force", "git push -u", "git push origin"):
        assert bare not in script, f"an unauthenticated `{bare}` is still in the step"


def test_a_missing_secret_fails_instead_of_pushing_as_the_bot() -> None:
    """Falling back to `GITHUB_TOKEN` is exactly the failure this file exists for."""
    script = _code(STEP)
    assert 'if [ -z "${SHELDON_PAT:-}" ]' in script, (
        "the step must test the secret before it does anything"
    )
    assert "exit 1" in script.split('if [ -z "${SHELDON_PAT:-}" ]', 1)[1], (
        "an empty SHELDON_PAT must fail the run, not push a branch whose pull request can never merge"
    )
