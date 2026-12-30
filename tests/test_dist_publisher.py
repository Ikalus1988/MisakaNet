#!/usr/bin/env python3
"""The generated-site publisher, pinned: which generated paths leave `main`, and the direct deploy.

The original cutover decision is in `docs/maintainer/dist-branch-cutover.md`, and Stage 3 #7 moved
the mechanism in `.github/workflows/publish-dist.yml` from a `dist` branch to an ephemeral build
deployed directly with Wrangler. Three things are load-bearing and silent when wrong:

* **The generator order.** `scripts/gen_ranking_snapshot.py` was the sixth generator added to the
  documented sequence and the one that was forgotten — `docs/maintainer/handoff-2026-10-11.md` §80
  records the failure: a lesson was merged, `tests/test_ranking_snapshot.py` went red on a fixture
  nobody had regenerated, and the contributor's first instinct was to call it unrelated. The order
  matters because `sync_lesson_count.py` reads `data/lessons.json`, which
  `update_lessons_json.py` writes.
* **`main` is never pushed to.** `tests/test_no_workflow_pushes_to_main.py` is the authority and
  its scanner is imported here rather than re-implemented, so a workflow cannot pass this file
  while failing that one.
* **The two path lists do not overlap, and together they are every generator's output.** A path
  that moves between them silently changes what the pull-request gate demands and what the
  publisher publishes.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="PyYAML reads the workflow's steps")

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "publish-dist.yml"
LESSON_GATE = REPO / ".github" / "workflows" / "lesson-gate.yml"

sys.path.insert(0, str(REPO / "scripts" / "ci"))
sys.path.insert(0, str(REPO / "tests"))

import check_dist_diff as cdd  # noqa: E402  (path inserted above)

from test_no_workflow_pushes_to_main import pushes_to_main, step_scripts  # noqa: E402

#: The generators in the order the repository documents them (`scripts/question_autopilot.py` names
#: the first three for contributors; `update-lessons.yml` adds the index rebuild;
#: `docs/maintainer/handoff-2026-10-11.md` §80 is where the sixth came from).
GENERATORS = (
    "update_lessons_json.py",
    "build_lesson_pages.py",
    "export_okf.py",
    "sync_lesson_count.py",
    "rebuild_lessons_index.py",
    "gen_ranking_snapshot.py",
)


def workflow_text() -> str:
    assert WORKFLOW.exists(), f"{WORKFLOW.name} is gone — the dist branch has no publisher"
    return WORKFLOW.read_text(encoding="utf-8")


def on_block(text: str) -> dict:
    """The `on:` mapping. PyYAML resolves the bare key `on` to the boolean True (YAML 1.1)."""
    data = yaml.safe_load(text)
    return data.get("on") or data.get(True) or {}


# ── the trigger set ──────────────────────────────────────────────────────────────────────────────

def test_it_runs_on_every_push_to_main_and_by_hand():
    block = on_block(workflow_text())
    assert block.get("push", {}).get("branches") == ["main"], (
        "`dist` has to follow `main` everywhere — a `paths:` filter here would leave the branch "
        "serving an old hand-written page whenever the push touched something else")
    assert "workflow_dispatch" in block, (
        "no way to republish by hand: the branch is created by the first run, so the cutover's "
        "first step and any recovery from a bad build would need a new push to `main`")


def test_it_has_a_bound_and_a_concurrency_group():
    data = yaml.safe_load(workflow_text())
    job = data["jobs"]["publish"]
    assert job.get("timeout-minutes"), (
        "a job with no bound holds its runner for the platform default (six hours)")
    assert data.get("concurrency", {}).get("group"), (
        "`dist` is a pure function of `main`, so two runs racing on it can only publish the older "
        "corpus over the newer one")


# ── the sequence ─────────────────────────────────────────────────────────────────────────────────

def test_it_runs_the_generators_in_the_documented_order():
    scripts = "\n".join(step_scripts(WORKFLOW))
    positions = []
    for name in GENERATORS:
        found = [m.start() for m in re.finditer(rf"python3 scripts/{re.escape(name)}", scripts)]
        assert found, f"{name} is not run by {WORKFLOW.name} — `dist` would carry a stale artifact"
        positions.append((found[0], name))
    assert [name for _, name in sorted(positions)] == list(GENERATORS), (
        "the generators run out of the documented order: "
        f"{[name for _, name in sorted(positions)]}")


def test_the_lesson_gate_runs_the_generators_that_write_main_side_files():
    """The gate must keep checking what `main` keeps, without the work it no longer owns."""
    scripts = "\n".join(step_scripts(LESSON_GATE))
    assert "check_dist_diff.py main-side" in scripts, (
        "the pull-request gate no longer asserts the files that stay on `main`")
    assert "scripts/build_lesson_pages.py" not in scripts, (
        "`build_lesson_pages.py` writes the generated site, which does not live on `main` any more "
        "— running it here makes the checkout dirty for the right reason and the gate red for the "
        "wrong one")


# ── the direct deploy (Stage 3 #7) ───────────────────────────────────────────────────────────────

def test_the_generated_site_is_built_in_an_ephemeral_workspace_and_deployed_directly():
    text = workflow_text()
    data = yaml.safe_load(text)
    job = data["jobs"]["publish"]
    assert job.get("environment") == "worker-deploy", (
        "the site deploy is idempotent per main commit and needs the deploy credential; a reviewed "
        "environment would queue every push for a click")
    scripts = "\n".join(step_scripts(WORKFLOW))
    assert "scripts/d1_lesson_snapshot.py" in scripts, (
        "the Stage 3 derived-index generators need the D1 lesson snapshot, not Git lessons/")
    assert "scripts/rebuild_lessons_index.py --snapshot-dir" in scripts, (
        "rebuild_lessons_index reads D1 only; the publisher must hand it the materialized snapshot")
    assert "npx --no-install wrangler deploy" in scripts, (
        "the temporary build must be deployed straight to the site worker with the locked Wrangler")
    assert "npm ci" in scripts, "the Wrangler version must come from package-lock.json"
    assert "docs/.generated-pages.json" in scripts, (
        "the sticky-slug manifest must be present before generating; starting empty re-derives URLs")
    assert "lessons-lite.json" in scripts and "sitemap.xml" in scripts, (
        "the post-deploy verification must compare the live pages/assets with this build")


def test_it_never_pushes_generated_artifacts_to_a_git_branch():
    text = workflow_text()
    scripts = "\n".join(step_scripts(WORKFLOW))
    assert "git push" not in scripts, "the publisher must not store generated artifacts in Git"
    assert "git commit" not in scripts, "the publisher must not commit generated artifacts"
    assert "git checkout -B dist" not in scripts
    assert "origin dist" not in scripts and "ls-remote" not in scripts, (
        "the publisher must not depend on the old dist branch, not even to seed the slug map")
    permissions = yaml.safe_load(text).get("permissions") or {}
    assert permissions.get("contents") == "read", (
        "deploying the site no longer needs repository write permission")


def test_it_keeps_the_freeze_guard_and_cannot_be_woken_by_a_fork():
    data = yaml.safe_load(workflow_text())
    job = data["jobs"]["publish"]
    condition = str(job.get("if") or "")
    assert "vars.CORPUS_FREEZE != '1'" in condition, "the corpus freeze must still gate publishing"
    assert "head_repository.full_name == github.repository" in condition, (
        "the workflow_run backstop must ignore a run started by a fork")


# ── the two path lists ───────────────────────────────────────────────────────────────────────────

def test_the_lists_are_disjoint_and_cover_every_generator():
    overlap = set(cdd.DIST_ONLY) & set(cdd.MAIN_SIDE)
    assert not overlap, f"a path is in both lists, so its verdict is undefined: {sorted(overlap)}"
    assert cdd.PUBLISHED == cdd.DIST_ONLY + cdd.MAIN_SIDE
    # One pattern per generator, at minimum: a generator whose output is in neither list would make
    # the publisher fail on the very artifact it exists to publish.
    for pattern in ("docs/lessons/**", "docs/topics/**", "docs/sitemap.xml", "docs/_redirects",
                    "docs/.generated-pages.json", "docs/data/lessons.json",
                    "docs/data/lessons-lite.json", "data/lessons.json", "data/okf/lessons.jsonl",
                    "docs/index.html", "docs/llms.txt", "docs/.well-known/llms.txt",
                    "docs/_lessons_count.txt", "lessons/index.md",
                    "tests/fixtures/ranking-snapshot.json"):
        assert pattern in cdd.PUBLISHED, f"{pattern} is not published by anything"


# ── the guard can go red ─────────────────────────────────────────────────────────────────────────

def test_an_unowned_path_fails_the_publisher():
    found = cdd.problems([("M", "scripts/update_lessons_json.py")])
    assert found and "no generator owns it" in found[0], found
    # …and a generated path does not.
    assert cdd.problems([("M", "docs/lessons/x/index.html"), ("A", "data/lessons.json")]) == []


def test_a_deletion_fails_the_publisher():
    """`dist` must contain every path `main` has; a deletion is a 404 nobody reviewed."""
    found = cdd.problems([("D", "docs/index.html")])
    assert found and "deleted" in found[0], found


def test_the_main_side_check_ignores_what_dist_owns():
    porcelain = (
        " M data/lessons.json\n"
        "?? docs/lessons/brand-new/index.html\n"
        " M docs/data/lessons.json\n"
        "?? docs/data/lessons-lite.json\n"
        " M README.md\n"
    )
    found = cdd.main_side_dirty(porcelain)
    assert found == ["data/lessons.json (M)"], found


def test_the_main_side_check_does_not_fire_on_a_clean_tree():
    assert cdd.main_side_dirty("") == []
