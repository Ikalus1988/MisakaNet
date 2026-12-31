#!/usr/bin/env python3
"""A lesson pull request must be complete, not merely correct.

Three pull requests in one afternoon were complete, well-written lessons that would have merged
cleanly and joined nothing. Two facts the repository already knew, and neither was enforced:

* **Location.** `lessons/` holds 389 lessons in `contrib/`, 14 in `core/`, and three files directly
  under `lessons/` — `TEMPLATE.md`, `LESSON_QUALITY_SCORING.md`, `README.md` — none of them
  lessons. `ACTIVE_LESSON_SUBDIRS` has been in `lesson_gate.py` since the corpus was split and every
  *discovery* path filters on it, so a lesson placed outside those directories is invisible: it
  passes every content rule and `update_lessons_json.py` never reads it.

* **Generated output.** `data/lessons.json`, `docs/data/lessons.json`, `docs/data/lessons-lite.json`
  and every lesson page are generated from `lessons/`. A pull request that adds a lesson without
  re-running the generators is **incomplete** rather than wrong, and incompleteness is the one thing
  no other check reported. The symptom arrived days later as a conflict with the next lesson pull
  request, which is how "add a lesson" learned to cost a round trip.

  Since 2026-10-16 that set is **split by branch** (`docs/maintainer/dist-branch-cutover.md`): the
  generated *site* — `docs/lessons/**`, `docs/topics/**`, `docs/sitemap.xml`, `docs/_redirects`,
  `docs/.generated-pages.json`, `docs/data/**` — is regenerated and published to `dist` by
  `.github/workflows/publish-dist.yml`, and everything else stays on `main`. The tests in this file
  describe both halves, because which half a file is in is exactly what decides whether a pull
  request is incomplete without it.

Both rules exist so the failure a contributor meets is one they can fix themselves, stated as a
command, at the moment they push — not a merge conflict three days later that nobody can explain.

**Why the generator half runs in a worktree.** The check is "run the generators, then look at the
diff". Running that here would rewrite the published files, and `tests/conftest.py` fails any test
that touches them — by size and mtime, so writing and restoring is not a way out either, and its
message says so by name. A throwaway worktree is the honest way to run a real write path: the
repository under test is not the repository being modified.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path, PureWindowsPath

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from d1_snapshot_fixture import build_test_snapshot  # noqa: E402

pytestmark = pytest.mark.live_corpus
_spec = importlib.util.spec_from_file_location("lesson_gate", REPO / "scripts" / "lesson_gate.py")
assert _spec and _spec.loader
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

VALID_LESSON = """---
domain: "development"
title: "A lesson that satisfies every content rule and is still not a contribution yet"
tags: ["drift", "generators", "location"]
status: "published"
evidence_level: "E1"
summary_plain: "Content is valid; the file is simply in the wrong place or its outputs are stale."
trigger: "contribution lesson location generated index stale"
verify: "python3 scripts/lesson_gate.py lessons/contrib/example.md"
---

# A lesson that satisfies every content rule

## Problem

The content here is deliberately valid: the body is long enough, the frontmatter is complete, and
the domain is allowed. Whatever fails below fails for a reason that has nothing to do with quality.

## Root Cause

Placement and generated output are part of the contract, and neither is about whether the lesson is
any good. A lesson in a directory nothing reads is not in the corpus however well written it is, and
a lesson whose index has not been regenerated is not searchable either.

## Solution

Put the file in `lessons/contrib/`, then run `scripts/update_lessons_json.py` and
`scripts/build_lesson_pages.py` and commit what they write.

## Verification

`python3 scripts/lesson_gate.py` reports the location with the `git mv` to run, and re-running the
generators produces a diff naming every file the pull request failed to carry.
"""


# ── placement ───────────────────────────────────────────────────────────────────────────────────

def test_a_lesson_outside_the_corpus_directories_is_rejected_with_the_command() -> None:
    """The gate's job here is to say *where*, not *what* — the file is otherwise perfect."""
    wrong = REPO / "lessons" / "zz-probe-not-a-directory.md"
    assert not wrong.exists(), "a previous run left a probe behind"
    try:
        wrong.write_text(VALID_LESSON, encoding="utf-8")
        errors = gate.validate_file(wrong)
    finally:
        wrong.unlink()

    location = [e for e in errors if "lessons/contrib" in e]
    assert location, f"a lesson in lessons/ root was accepted: {errors}"
    assert "git mv lessons/zz-probe-not-a-directory.md" in location[0], (
        f"the error must carry the command that fixes it: {location[0]}"
    )
    # ...and nothing else is wrong with it, which is what makes this a placement finding
    assert not [e for e in errors if "too short" in e or "missing required section" in e], errors


def test_the_suggested_command_uses_forward_slashes_on_every_platform() -> None:
    """`validate_location` renders a path a contributor is meant to *copy into a shell*.

    It used `str(relative)`, which on Windows comes out as `lessons\\zz-probe.md`. So the message
    read "not at lessons\\zz-probe.md ... move it with `git mv lessons\\zz-probe.md
    lessons/contrib/zz-probe.md`" — one separator in the description and another in the command it
    hands you. It passed on Linux and on macOS and failed only on `windows-latest`, which is the
    most expensive place to find it.

    **What this test can and cannot do, stated plainly.** On Linux `str(relative)` and
    `relative.as_posix()` produce the same string, so reverting the fix is an *equivalent mutant*
    here and this test stays green either way. It did exactly that when checked. The assertions
    below are therefore a guard, not the enforcement; the `windows-latest` leg is. That is recorded
    here so the next person does not spend an afternoon trying to strengthen it — the way to make
    it bind locally would be to inject a `PureWindowsPath` into `validate_location`, which is a
    refactor of the function for the sake of a test rather than a fix.
    """
    wrong = REPO / "lessons" / "zz-probe-separators.md"
    assert not wrong.exists(), "a previous run left a probe behind"
    try:
        wrong.write_text(VALID_LESSON, encoding="utf-8")
        errors = gate.validate_location(wrong)
    finally:
        wrong.unlink()

    assert errors, "the probe was accepted, so there is no message to check"
    for message in errors:
        assert "\\" not in message, f"a Windows separator leaked into the message: {message!r}"

    # The rendering rule itself, on a path shaped the way Windows produces it.
    windows_shaped = PureWindowsPath("lessons", "zz-probe-separators.md")
    assert str(windows_shaped).count("\\") == 1, "the fixture no longer models Windows"
    assert windows_shaped.as_posix() == "lessons/zz-probe-separators.md"
    assert str(windows_shaped.as_posix()) in errors[0], (
        f"the message does not carry the as_posix() rendering: {errors[0]!r}"
    )


def test_an_unknown_subdirectory_is_rejected_too() -> None:
    """`lessons/en/` is read, `lessons/translations/` would not be. A typo'd directory is invisible."""
    wrong = REPO / "lessons" / "translations" / "zz-probe.md"
    wrong.parent.mkdir(parents=True, exist_ok=True)
    try:
        wrong.write_text(VALID_LESSON, encoding="utf-8")
        errors = gate.validate_location(wrong)
    finally:
        wrong.unlink()
        wrong.parent.rmdir()
    assert errors, "lessons/translations/ is not a directory anything reads"
    assert "not a lesson directory" in errors[0], errors[0]
    assert "git mv" in errors[0]


def test_the_three_real_lesson_directories_are_accepted() -> None:
    """The rule has to accept everything the corpus actually reads, or it is a new blocker."""
    for sub in sorted(gate.ACTIVE_LESSON_SUBDIRS):
        assert gate.validate_location(REPO / "lessons" / sub / "example.md") == [], (
            f"lessons/{sub}/ is a real lesson directory and must not be flagged"
        )


def test_a_file_already_on_the_base_branch_keeps_whatever_directory_it_has() -> None:
    """Legacy placement is not a new pull request's debt (#1506's principle, applied to location).

    The whole reason the content rules have an `--existing` mode is that a metadata batch touching
    400 files must not be held to a rule those files predate. The same applies here: refusing every
    future edit to a misplaced lesson would make the repository less fixed, not more.
    """
    wrong = REPO / "lessons" / "zz-probe-legacy.md"
    try:
        wrong.write_text(VALID_LESSON, encoding="utf-8")
        assert gate.validate_file(wrong, existing=True) == [], (
            "an existing file must not be blocked on where it lives"
        )
    finally:
        wrong.unlink()


# ── generated output ─────────────────────────────────────────────────────────────────────────────

def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for name in ("MISAKANET_LESSONS_INDEX", "MISAKANET_DOCS_INDEX", "MISAKANET_D1_CORPUS_DIR"):
        env.pop(name, None)
    return env


def _run(*argv: str, cwd: Path, snapshot: Path | None = None) -> subprocess.CompletedProcess:
    env = _clean_env()
    if snapshot is not None:
        env["MISAKANET_D1_CORPUS_DIR"] = str(snapshot)
    return subprocess.run([sys.executable, *argv], cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=600, env=env)


@pytest.fixture
def sandbox(tmp_path_factory) -> Path:
    """A fresh copy of the repository the generator can safely rewrite.

    **Function-scoped on purpose (#2954).** This was `scope="module"`, so one clone was shared by
    the three tests below. `test_a_lesson_without_regenerated_output_is_caught` writes a probe
    lesson and runs the generators; when `test_the_generators_are_a_no_op_on_an_unchanged_corpus`
    ran second it saw that residue and reported "the committed corpus does not match its own
    generators" for a corpus that matched. Whether the baseline passed depended on pytest's
    execution order, and `pytest-randomly` reshuffles every run — so the same commit went green and
    red. Each test gets its own clone now, and `test_the_sandbox_is_not_shared_across_tests` runs
    the order that used to fail so this cannot come back as another ordering accident.

    `git worktree add` would need this repository's own git metadata and a branch; a plain copy is
    enough because nothing in the test reads a commit, and it cannot reach the real checkout even if
    a step above is wrong.
    """
    root = tmp_path_factory.mktemp("lesson-contract")
    clone = root / "repo"
    subprocess.run(
        ["git", "clone", "--quiet", "--no-hardlinks", "--depth", "1", str(REPO), str(clone)],
        check=True, capture_output=True, timeout=600,
    )
    # The working-tree version of the scripts this change touches (plus the shared slug assignment
    # in build_lesson_pages.py and the llms-full generator update_lessons_json.py now calls), which
    # a clone of HEAD has not seen when this runs on an uncommitted branch. Copied so the sandbox
    # exercises *this* branch rather than the base commit. docs/llms-full.txt is a main-side
    # generator output now, so its working-tree version is the baseline this fixture compares to.
    for name in ("scripts/lesson_gate.py", "scripts/export_d1_snapshots.py",
                 "scripts/update_lessons_json.py", "scripts/build_lesson_pages.py",
                 "scripts/build_llms_full.py", "scripts/sync_lesson_count.py",
                 "scripts/export_okf.py", "scripts/gen_ranking_snapshot.py",
                 "scripts/evidence_distribution.py",
                 "docs/llms-full.txt", ".github/workflows/lesson-gate.yml"):
        target = clone / name
        if (REPO / name).is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / name, target)
    # `--allow-empty` is not optional here, it is the fix for a bug that only shows up in CI. The
    # clone is of HEAD, and the three files copied above are the working tree of a branch that is
    # *already committed* — so in a clean checkout they are byte-identical to what was cloned,
    # `git add -A` stages nothing, and a bare `git commit` exits 1. Every test that used this
    # sandbox therefore errored in CI on all nine platform legs while passing locally, because a
    # dirty worktree happened to leave something to commit. The commit exists to give the sandbox a
    # clean baseline, not to record a change, so an empty one is the intended outcome.
    subprocess.run(["git", "add", "-A"], cwd=clone, check=True, capture_output=True)
    subprocess.run(
        ["git",
         "-c", "user.email=t@example.invalid",
         "-c", "user.name=t",
         # A signing configuration from the host would turn this into a prompt in CI.
         "-c", "commit.gpgsign=false",
         "commit", "--quiet", "--allow-empty", "-m", "sandbox"],
        cwd=clone, check=True, capture_output=True,
    )
    snapshot = root / "d1-snapshot"
    build_test_snapshot(clone / "lessons", snapshot, repo_root=clone)
    return clone, snapshot


def test_the_generators_are_a_no_op_on_an_unchanged_corpus(sandbox: Path) -> None:
    """The baseline. A check that is red on a clean tree is a check nobody will ever satisfy."""
    clone, snapshot = sandbox
    assert _run("scripts/update_lessons_json.py", cwd=clone, snapshot=snapshot).returncode == 0
    assert _run("scripts/build_lesson_pages.py", cwd=clone, snapshot=snapshot).returncode == 0
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=clone,
                           capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
    assert dirty == "", f"the committed corpus does not match its own generators:\n{dirty}"


def test_a_lesson_without_regenerated_output_is_caught(sandbox: Path) -> None:
    """The whole contract, end to end: add a lesson, change nothing else, and look at the diff.

    The lesson is committed — `canonical_lessons` reads git-tracked files, so an untracked one is
    invisible to the generator and this would pass for the wrong reason.
    """
    clone, _snapshot = sandbox
    probe = clone / "lessons" / "contrib" / "zz-probe-drift.md"
    probe.write_text(VALID_LESSON, encoding="utf-8")
    subprocess.run(["git", "add", "lessons/contrib/zz-probe-drift.md"],
                   cwd=clone, check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t",
                    "commit", "--quiet", "-m", "add a lesson, forget the generators"],
                   cwd=clone, check=True, capture_output=True)

    snapshot = clone.parent / "d1-snapshot-with-probe"
    build_test_snapshot(clone / "lessons", snapshot, repo_root=clone)
    _run("scripts/update_lessons_json.py", cwd=clone, snapshot=snapshot)
    _run("scripts/build_lesson_pages.py", cwd=clone, snapshot=snapshot)
    changed = subprocess.run(["git", "status", "--porcelain"], cwd=clone,
                             capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    assert changed.strip(), "the generators produced nothing for a new lesson — this check is blind"
    for expected in ("data/lessons.json", "docs/data/lessons.json"):
        assert expected in changed, f"{expected} is not among the stale files:\n{changed}"
    # The lesson gate is happy with the same file, which is the point: nothing else caught this.
    gate_result = subprocess.run(
        [sys.executable, "scripts/lesson_gate.py", "lessons/contrib/zz-probe-drift.md"],
        cwd=clone, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    assert gate_result.returncode == 0, (
        f"the content gate accepts it, so the generator check is the only thing standing between "
        f"this lesson and being invisible:\n{gate_result.stdout}"
    )


def test_regenerating_first_makes_the_tree_clean(sandbox: Path) -> None:
    """The fix the failure message prints, verified in the same shape CI uses.

    Self-contained (#2954): creates its own probe lesson instead of depending on another test's
    leftovers. The old `pytest.skip("depends on the previous test's probe")` wrote the ordering
    dependency into the code — and, once the sandbox stopped being shared, would have turned this
    test into a permanent skip that reports green while checking nothing.
    """
    clone, _snapshot = sandbox
    probe = clone / "lessons" / "contrib" / "zz-probe-drift.md"
    probe.write_text(VALID_LESSON, encoding="utf-8")
    subprocess.run(["git", "add", "lessons/contrib/zz-probe-drift.md"],
                   cwd=clone, check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t",
                    "commit", "--quiet", "-m", "add a lesson, forget the generators"],
                   cwd=clone, check=True, capture_output=True)
    snapshot = clone.parent / "d1-snapshot-with-probe"
    build_test_snapshot(clone / "lessons", snapshot, repo_root=clone)
    _run("scripts/update_lessons_json.py", cwd=clone, snapshot=snapshot)
    _run("scripts/build_lesson_pages.py", cwd=clone, snapshot=snapshot)
    subprocess.run(["git", "add", "-A"], cwd=clone, check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t",
                    "commit", "--quiet", "-m", "regenerate"], cwd=clone, check=True,
                   capture_output=True)
    changed = subprocess.run(["git", "status", "--porcelain"], cwd=clone,
                             capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
    assert changed == "", f"the commands the gate prints did not make the tree clean:\n{changed}"


def test_the_sandbox_is_not_shared_across_tests() -> None:
    """A regression guard for #2954: the three sandbox tests must not share one mutable clone.

    The fixture was `scope="module"`, so `test_a_lesson_without_regenerated_output_is_caught` —
    which writes a probe lesson and runs the generators — left its residue in the same clone that
    `test_the_generators_are_a_no_op_on_an_unchanged_corpus` then inspected. The baseline reported
    "the committed corpus does not match its own generators" for a corpus that matched, and whether
    it did depended on pytest's execution order. `pytest-randomly` reshuffles every run, so the same
    commit went green and red.

    This runs the three tests in the order that used to fail, in a subprocess so the outer session's
    fixtures are irrelevant. If the sandbox is ever shared again, the baseline sees the probe's
    residue and this goes red. Asserting "3 passed" with no skips also catches the old
    `pytest.skip("depends on the previous test's probe")` quietly not running — a skip that looks
    green while checking nothing is the same failure mode one level up.
    """
    rel = Path(__file__).resolve().relative_to(REPO).as_posix()
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:randomly", "-q",
         f"{rel}::test_a_lesson_without_regenerated_output_is_caught",
         f"{rel}::test_the_generators_are_a_no_op_on_an_unchanged_corpus",
         f"{rel}::test_regenerating_first_makes_the_tree_clean"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
        env={k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"},
    )
    assert result.returncode == 0, (
        f"the order-dependent failure is back:\n{result.stdout}\n{result.stderr}"
    )
    assert "3 passed" in result.stdout and "skipped" not in result.stdout, (
        f"expected three tests to pass with no skips:\n{result.stdout}"
    )


# ── the rule is actually wired up ────────────────────────────────────────────────────────────────

def test_the_generator_check_is_wired_into_the_lesson_gate(monkeypatch, capsys) -> None:
    """A rule nothing runs documents an intention.

    Read off the parsed workflow's `run:` blocks rather than by substring over the file:
    `tests/test_workflow_env_is_used.py` records that a comment in a workflow satisfied a substring
    assertion five times in this repository, and this test is written after that was learned.

    **Rewritten 2026-10-16, with the `dist` split.** The gate used to run `update_lessons_json.py`
    + `build_lesson_pages.py` and fail on any `git diff`. That rule cannot survive the generated
    site leaving `main`: `build_lesson_pages.py` writes `docs/lessons/**`, which after the cutover
    must *not* be in the pull request, and `git diff` is blind to the untracked files it writes — so
    the old rule would have gone permanently green while checking nothing, which is the failure mode
    this whole file exists for one level up. The assertion is now "no generated file that stays on
    `main` is stale", computed by `scripts/ci/check_dist_diff.py main-side`; the two path lists live
    in that script, and `docs/maintainer/dist-branch-cutover.md` §1 is the evidence for each entry.
    """
    yaml = pytest.importorskip("yaml", reason="PyYAML reads the workflow")
    workflow = yaml.safe_load(
        (REPO / ".github" / "workflows" / "lesson-gate.yml").read_text(encoding="utf-8")
    )
    job = next(j for j in workflow["jobs"].values() if "steps" in j)
    runs = "\n".join(step.get("run", "") for step in job["steps"])
    assert "update_lessons_json.py" in runs, "the index generator is not run by the gate"
    assert "check_dist_diff.py main-side" in runs, (
        "running the generators is not the check; the check is whether they changed a file that "
        "stays on `main`"
    )
    assert "build_lesson_pages.py" not in runs, (
        "the page generator writes the generated site, which belongs to `dist` after the cutover — "
        "running it here makes the checkout dirty for the right reason and the gate red for the "
        "wrong one"
    )

    # The verdict and the fix moved into the script the step calls. Both halves are still required:
    # a check that cannot go red is not a check, and a failure that does not say what to do is the
    # round trip this contract exists to remove.
    sys.path.insert(0, str(REPO / "scripts" / "ci"))
    import check_dist_diff as cdd  # noqa: PLC0415  (path inserted above)

    monkeypatch.setattr(cdd, "_git", lambda *args: " M data/lessons.json\n?? new-file\n")
    assert cdd.run_main_side() == 1, "a stale main-side generated file must fail the required check"
    message = capsys.readouterr().out
    assert "Fix: run" in message and "update_lessons_json.py" in message, (
        f"the failure must name the commands that fix it:\n{message}"
    )
    # …and the same check has to stay quiet about what `dist` owns.
    monkeypatch.setattr(cdd, "_git", lambda *args: "?? docs/lessons/zz-probe/index.html\n")
    assert cdd.run_main_side() == 0, "the main-side check now fails on a file the publisher owns"
