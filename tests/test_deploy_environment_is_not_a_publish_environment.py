#!/usr/bin/env python3
"""Which workflows need a human's approval, and which only need a good gate.

The two are different privileges and were briefly the same environment (2026-12-06).

`release` carries a **required reviewer**. That is right for a publish: npm and PyPI versions cannot
be republished, so a person should look before it happens. It was wrong for `deploy-worker`, which is
idempotent per commit and whose code has already passed everything that protects `main` — five
required checks, of which `DCO / Signed-off-by`, `gate`, `audit` and two `test (...)` legs gate the
merge. Behind the approval, an ordinary worker change waited for a person: measured this round at 12
minutes, and `deploy-worker.yml`'s own header records an 8h44m wait.

So `deploy-worker` now has its own environment, `worker-deploy`, with **no reviewer** and a branch
policy of *protected branches* — it can only ever deploy a commit that merged.

What this pins
--------------
1. **The deploy job names `worker-deploy`, not `release`.** The split is the whole change; a revert
   made by hand would silently re-gate every deploy and nobody would notice until the next wait.
2. **The publish workflows still name an environment whose reviewer is a person.** They are the pair
   the split exists to protect. If one of them loses its environment, an npm version could be
   published with no review — and an npm version cannot be taken back.

What it deliberately does not assert: which environment the `workflow_dispatch`-only jobs use. They
start with a person present by definition, so their environment is about *secrets*, not about review,
and pinning it here would be a preference rather than a property.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"

#: The environment `deploy-worker` must use, and the one it must not.
DEPLOY_ENVIRONMENT = "worker-deploy"
REVIEWED_ENVIRONMENT = "release"

#: Publishing cannot be undone, so these keep the reviewer.
PUBLISH_WORKFLOWS = ("misakanet-setup-publish.yml", "fatal-guard-publish.yml", "misakanet-publish.yml")


def _jobs(path: Path) -> dict:
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("jobs") or {}


def _environments(path: Path) -> list[str]:
    """Environment names in one workflow. `environment:` may be a string or `{name, url}`."""
    out: list[str] = []
    for spec in _jobs(path).values():
        env = spec.get("environment")
        if not env:
            continue
        if isinstance(env, dict):
            name = str(env.get("name") or "").strip()
            if name:
                out.append(name)
        else:
            out.append(str(env).strip())
    return out


def test_the_worker_deploy_does_not_wait_for_a_reviewer() -> None:
    path = WORKFLOWS / "deploy-worker.yml"
    envs = _environments(path)
    assert envs, "deploy-worker names no environment; this test would pass vacuously"
    assert DEPLOY_ENVIRONMENT in envs, (
        f"deploy-worker must deploy through {DEPLOY_ENVIRONMENT!r}, found {envs}. The split exists "
        f"because {REVIEWED_ENVIRONMENT!r} carries a required reviewer, and a Worker deploy is "
        f"idempotent per commit whose code already passed the five checks that protect `main` — "
        f"putting it behind an approval made an ordinary change wait for a person "
        f"(measured: 12 minutes this round, 8h44m once before)."
    )
    assert REVIEWED_ENVIRONMENT not in envs, (
        f"deploy-worker still names {REVIEWED_ENVIRONMENT!r}, which requires a reviewer — that is "
        f"the arrangement the split removed. If a reviewer is wanted for deploys after all, say so "
        f"by changing this test, not by pointing the job back at the publish environment."
    )


def test_the_publish_workflows_keep_a_reviewed_environment() -> None:
    """An npm or PyPI version cannot be republished, so it is the one place review earns its cost."""
    missing = []
    for name in PUBLISH_WORKFLOWS:
        path = WORKFLOWS / name
        assert path.is_file(), f"{name} is in PUBLISH_WORKFLOWS but does not exist"
        envs = _environments(path)
        if not envs:
            missing.append(f"{name}: no environment at all")
        elif not any(env in (REVIEWED_ENVIRONMENT, "npm-release", "pypi") for env in envs):
            missing.append(f"{name}: {envs} — none of these is a reviewed environment")
    assert not missing, (
        "a publish workflow lost its reviewed environment:\n  " + "\n  ".join(missing)
    )


def test_the_split_did_not_leave_a_workflow_pointing_at_a_removed_environment() -> None:
    """A typo in an environment name does not fail until the run starts, and then it fails quietly.

    GitHub creates nothing implicitly: naming an environment that does not exist makes the job wait
    for an approval that can never be given, or (for a non-reviewed environment) run with no secrets.
    Both look like an infrastructure problem rather than a misspelling.
    """
    known = {DEPLOY_ENVIRONMENT, REVIEWED_ENVIRONMENT, "npm-release", "pypi", "automation",
             "github-pages", "copilot"}
    unknown = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for env in _environments(path):
            if env not in known and not env.startswith("${{"):
                unknown.append(f"{path.name}: {env}")
    assert not unknown, (
        "these workflows name an environment this repository does not configure — check the "
        "spelling against Settings → Environments:\n  " + "\n  ".join(unknown)
    )
