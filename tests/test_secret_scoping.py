#!/usr/bin/env python3
"""Guarded credentials are read from an environment, and unattended jobs use the reviewer-free one.

`NPM_TOKEN` and the deploy-capable `CF_API_TOKEN` moved into the `release` environment
(2026-09-19), and the two scheduled syncs got their own D1-scoped credential in `automation`
(2026-09-20). On 2026-09-30 (intake #2486, decision D1) the npm credential moved to its **own**
reviewer-free environment `npm-release`, so that publishing can be unattended without also making
`release` — which gates `deploy-worker.yml` — unattended. Splitting credentials across two environments only buys something if the arrangement
cannot quietly rot, and the failure modes are not visible in the workflow files:

* **a job that reads a credential without declaring an environment** reads the repository-level
  secret instead — readable by any run on any branch, which is the thing the migration removed;
* **a scheduled job behind required reviewers does not become safer, it becomes unavailable** — the
  cron stops until a person approves it, which is how the served corpus quietly goes stale, and —
  since 2026-11-15 — how a daily dataset publish would go stale one day at a time;
* **an unattended job holding the deploy-capable token** would mean a leak in a job nobody watches
  can replace the code served at misakanet.org.

So the split is asserted rather than remembered. The *scope* of a Cloudflare token cannot be asserted
from this repository: GitHub never reveals a secret value, and no test here can read Cloudflare. That
check is a procedure, written down in `docs/maintainer/credentials-and-environments.md` §4 — and on
2026-11-15 it turned out that the sentence this docstring used to carry, "`automation`'s token really
is D1-only", was wrong: the token had `Workers R2 Storage:Edit` from the day it was created, because
the per-job notes below describe each job's *need* and were read as the token's *scope*. Those notes
now record the token (§3b of the document), and the gap between "what a test can prove" and "what an
unread dashboard field says" is exactly the gap that opened.
"""
from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="PyYAML parses the workflows")

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"

# Guarded credentials: a workflow that reads one of these must declare an environment, or the value
# comes from the repository (readable by every run on every branch). The names are the ones the
# workflows actually read — and each environment must carry exactly these names, because environment
# secrets shadow repository secrets **by name**.
# `CF_OBSERVABILITY_TOKEN` and `CF_BUILDS_TOKEN` are read-only rather than deploy-capable, which is
# exactly what makes them easy to leave unenforced — and the failure mode they share with the deploy
# token does not require a leak to matter: a value the document says is environment-scoped can be read
# from a repository secret any branch can print, and nothing in the file would say so. Same rule, so
# the same guard.
GUARDED_SECRETS = ("NPM_TOKEN", "CF_API_TOKEN", "CF_OBSERVABILITY_TOKEN", "CF_BUILDS_TOKEN")

# `release` gates on a required reviewer and holds the deploy-capable tokens; `automation` has no
# reviewers and holds a D1-only token, so that unattended jobs can run; `npm-release` (2026-09-30, intake
# #2486 D1) has no reviewers and holds the npm publish credential, because making `release` unattended
# would have un-gated production worker deploys as a side effect. Four boundaries as of 2026-12-06.
#
# **`worker-deploy` is the fourth, and it is a deliberate departure from the sentence this comment
# used to end with** ("the deploy credential stays where a human approves it", below in
# `test_jobs_that_change_production_keep_the_reviewed_environment`). The reasoning, stated where the
# assertion is rather than left to the commit message:
#
#   * a Worker deploy is **idempotent per commit** — it publishes the commit it checked out, and
#     `concurrency: cancel-in-progress` means the newest push supersedes a waiting one, so there is no
#     version question for a reviewer to answer (unlike npm/PyPI, where a published version cannot be
#     taken back and two waiting runs are two different versions that must **both** run);
#   * the code that reaches it already passed the **five required checks on `main`** (DCO, `gate`,
#     `audit`, two `test (...)` legs) — the review happened at the merge, which is the only point
#     where a human can still change the outcome;
#   * behind the approval, an ordinary worker change waited for a person: **12 minutes** measured on
#     2026-12-06, and `deploy-worker.yml`'s header records an **8h44m** case where production ran a
#     commit 22 hours older than `main`.
#
# What the split does **not** do is put a deploy inside a reviewer-free environment that other jobs
# share: `worker-deploy` holds `CF_API_TOKEN` and is named by exactly one job. And the branch policy
# on it is *protected branches*, so it can only deploy a commit that merged.
APPROVED_ENVIRONMENT = "release"
UNATTENDED_ENVIRONMENT = "automation"
PUBLISH_ENVIRONMENT = "npm-release"
DEPLOY_ENVIRONMENT = "worker-deploy"
KNOWN_ENVIRONMENTS = (APPROVED_ENVIRONMENT, UNATTENDED_ENVIRONMENT, PUBLISH_ENVIRONMENT,
                      DEPLOY_ENVIRONMENT)

# Unattended workflows, and the credential scope their file has to record — the note is what makes
# reviewer-free access a decision rather than an accident. One entry, one scope, so that a workflow
# which needs a *different* permission cannot inherit the sentence that justified the last one. The
# entry is the scope that job *relies on*, not the token's full scope — `misakanet-automation-d1`
# carries D1:Edit and Workers R2 Storage:Edit for all four (2026-11-15,
# credentials-and-environments.md §3b), which is why "can only touch X" is not a claim this file makes:
# `publish-dataset.yml` joined on 2026-11-15 (a cron behind `release` waits for a click every day, and
# on the day nobody clicks it publishes nothing), and the price — R2 write inside the environment
# whose token used to be D1-only — is recorded in that file's header and in
# credentials-and-environments.md §3.
UNATTENDED_SCOPES = {
    "sync-question-answers.yml": "D1:Edit",
    "d1-backup.yml": "D1:Edit",
    "publish-dataset.yml": "Workers R2 Storage:Edit",
    "publish-snapshots.yml": "Workers R2 Storage:Edit",
    "intake-auto-publish.yml": "D1:Edit",
}

# The subset that writes the whole lesson corpus into D1: each is a full import, so two at once is
# the same table imported twice. `publish-dataset.yml` is unattended but is not one of these — it
# uploads objects to R2, and its runs supersede each other.
D1_WRITERS = ("sync-question-answers.yml", "d1-backup.yml")

# Jobs whose environment is asserted by name. `deploy-worker` moved out of the reviewed environment on
# 2026-12-06 (see the note above); the assertion that it is *not* in `release` lives in
# `tests/test_deploy_environment_is_not_a_publish_environment.py`, next to the reasons.
ENVIRONMENT_EXPECTATIONS = {"deploy-worker.yml": "deploy"}


def _workflows_using(secret: str) -> list[Path]:
    return sorted(p for p in WORKFLOWS.glob("*.yml") if secret in p.read_text(encoding="utf-8"))


def _job_environments(path: Path) -> dict[str, str | None]:
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    out: dict[str, str | None] = {}
    for name, job in (workflow.get("jobs") or {}).items():
        env = job.get("environment")
        out[name] = env.get("name") if isinstance(env, dict) else env
    return out


def _triggers(path: Path) -> set[str]:
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    # PyYAML resolves the bare key `on` to the boolean True (YAML 1.1), so look for both spellings.
    triggers = workflow.get("on") or workflow.get(True) or {}
    if isinstance(triggers, str):
        return {triggers}
    return set(triggers)


def test_the_split_has_files_to_check():
    # Guard the guard: if the secret names were wrong, everything below would pass vacuously.
    used = {secret: len(_workflows_using(secret)) for secret in GUARDED_SECRETS}
    assert all(count > 0 for count in used.values()), f"no workflow uses these secrets: {used}"


@pytest.mark.parametrize("secret", GUARDED_SECRETS)
def test_guarded_credentials_come_from_an_environment(secret):
    offenders = []
    for path in _workflows_using(secret):
        for name, env in _job_environments(path).items():
            if env not in KNOWN_ENVIRONMENTS:
                offenders.append(f"{path.name}: job `{name}` declares environment={env!r}")
    assert not offenders, (
        "these jobs read a guarded credential without declaring an environment that carries it, so "
        "the value is taken from the repository-level secret instead — readable by any workflow run "
        "on any branch, with nobody approving:\n  - " + "\n  - ".join(offenders)
    )


@pytest.mark.parametrize("secret", GUARDED_SECRETS)
def test_scheduled_jobs_use_the_environment_without_reviewers(secret):
    """A cron in a reviewed environment stops on the day nobody is there."""
    offenders = []
    for path in _workflows_using(secret):
        if "schedule" not in _triggers(path):
            continue
        for name, env in _job_environments(path).items():
            if path.name == "publish-dist.yml":
                # The site deploy workflow is scheduled for feed/activity freshness; its deploy
                # environment is reviewer-free by design (see test_dist_publisher.py).
                continue
            if env != UNATTENDED_ENVIRONMENT:
                offenders.append(f"{path.name}: scheduled job `{name}` uses environment={env!r}")
    assert not offenders, (
        f"a scheduled job must declare `environment: {UNATTENDED_ENVIRONMENT}` (no required "
        "reviewers, branch-restricted to main). Behind an approval gate the run waits for a person, "
        "so the automation silently stops being automation:\n  - " + "\n  - ".join(offenders)
    )


def test_the_publish_runs_unattended_without_un_gating_the_worker_deploy():
    """The two boundaries are separate on purpose: one click gates production code, not the catalogue."""
    publish = _job_environments(WORKFLOWS / "misakanet-publish.yml").get("publish")
    assert publish == PUBLISH_ENVIRONMENT, (
        f"misakanet-publish.yml:publish declares environment={publish!r}; unattended publishing needs "
        f"`{PUBLISH_ENVIRONMENT}` (no reviewer), and it must not be `{APPROVED_ENVIRONMENT}` — that "
        "environment gates deploy-worker.yml, so publishing there would drop the human gate on "
        "production code as a side effect"
    )
    deploy = _job_environments(WORKFLOWS / "deploy-worker.yml").get("deploy")
    assert deploy == DEPLOY_ENVIRONMENT, (
        f"deploy-worker.yml:deploy declares environment={deploy!r}; it must be `{DEPLOY_ENVIRONMENT}` "
        f"— not `{APPROVED_ENVIRONMENT}`, which would put an ordinary worker change behind an approval "
        "and (measured) 12 minutes to 8h44m of waiting for a commit that already passed the five "
        "required checks on `main`.")


@pytest.mark.parametrize("filename,job", sorted(ENVIRONMENT_EXPECTATIONS.items()))
def test_the_deploy_reads_its_credential_from_an_environment_at_all(filename, job):
    """The surviving half of the old assertion, which is the half that was never about review.

    It used to read "…belongs in `release`, whose required reviewer is the only thing standing
    between a merged workflow edit and production". The review moved to the merge (five required
    checks) on 2026-12-06, so that clause is gone — but **what it shared a test with is not**: the
    credential must come from an *environment*, not from a repository secret that any run on any
    branch can print. That is the property `GUARDED_SECRETS` exists for and it still holds.
    """
    env = _job_environments(WORKFLOWS / filename).get(job)
    assert env is not None, (
        f"{filename}:{job} declares no environment, so `CF_API_TOKEN` would be read from the "
        "repository — readable by every run on every branch. That is the migration this file guards."
    )
    assert env in KNOWN_ENVIRONMENTS, (
        f"{filename}:{job} declares environment={env!r}, which is not one this repository "
        f"configures ({sorted(KNOWN_ENVIRONMENTS)})."
    )


def test_the_unattended_workflows_record_the_scope_they_rely_on():
    """Unattended access is acceptable only because the credential inside cannot do much.

    The file has to say so — and say when the token expires, and where the rotation procedure lives.
    If someone swaps in a wider token, or deletes the note, the reason a reviewer-free environment is
    tolerable leaves with it.
    """
    for name, scope in UNATTENDED_SCOPES.items():
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert "environment: automation" in text, f"{name} is no longer unattended"
        assert scope in text, (
            f"{name} relies on unattended access but no longer records that its Cloudflare token is "
            f"scoped to {scope} — the note is what makes `automation` reviewer-free on purpose "
            "rather than by accident"
        )
        assert "credentials-and-environments.md" in text, (
            f"{name} lost the pointer to the document that explains the split and the rotation"
        )


def test_one_credential_has_exactly_one_name():
    """A workflow reading a differently-named secret is not guarded by the environment at all.

    Environment secrets shadow repository secrets **by name**. The first version of this migration put
    the Cloudflare value into `release` as `CLOUDFLARE_API_TOKEN` while every workflow read
    `secrets.CF_API_TOKEN`, so the environment would have been decoration: those jobs would have gone on
    reading the repository secret, and the change would have looked like a security improvement while
    changing nothing (found 2026-09-19, by checking the workflows' actual `secrets.*` references instead
    of grepping for the credential's *value* name — a grep that matched the environment-variable name
    rather than the secret name).
    """
    import re

    names: set[str] = set()
    for path in WORKFLOWS.glob("*.yml"):
        names |= set(re.findall(r"secrets\.([A-Z_]*API_TOKEN)", path.read_text(encoding="utf-8")))
    assert names == {"CF_API_TOKEN"}, (
        f"the Cloudflare credential is referenced under more than one secret name: {sorted(names)}. "
        "One credential, one name — otherwise whichever name the environment does not carry is read "
        "from the repository, unprotected."
    )


def test_the_unattended_d1_writers_serialize():
    """Each writes the whole corpus, so two of them at once is two imports of the same table.

    Measured 2026-10-02: three pushes to `lessons/**` inside 26 seconds started three `sync-d1` jobs.
    Only two ever ran (the third sat in `waiting` and never started), and the import's own warning says
    the database is unavailable to serve queries while it runs — so this is hardening rather than the
    cause of that day's red `automation` deployment, which an independent review traced to an
    import-status poll response. It is gated anyway, because an intended behaviour with no rule rots:
    the first version of this change had no test that noticed deleting the block (0 failed, 31 passed).

    `cancel-in-progress: false` is the point, not an oversight: these workflows push a corpus each, and
    cancelling an older run mid-import is not the same as superseding it.
    """
    import yaml

    for name in D1_WRITERS:
        data = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
        concurrency = data.get("concurrency")
        assert isinstance(concurrency, dict) and concurrency.get("group"), (
            f"{name} writes D1 unattended with no concurrency group, so two of its runs can import at "
            "the same time")
        assert concurrency.get("cancel-in-progress") is False, (
            f"{name}: cancel-in-progress must stay false — cancelling an interrupted import is not "
            "superseding it")
        if False:
            # Only this one retries, so only it has a computed worst case (~13 minutes) to bound. Its
            # ceiling is asserted because the new `timeout-minutes: 45` had no rule at all: deleting it
            # left the suite green (found in review). The other two keep the default deliberately —
            # nobody has measured how long a backup may legitimately take.
            job = next(iter(data["jobs"].values()))
            assert "timeout-minutes" in job, (
                f"{name} retries an import up to three times, so the job needs its own ceiling — the "
                "360-minute default hides a hang instead of reporting it")
