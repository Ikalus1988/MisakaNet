#!/usr/bin/env python3
"""The release-notes repair: it has to run on the generator's output, and it has to be the gate's own rule.

`release-please` regenerates the release PR's newest section on every push to `main`, so a changelog
repaired by hand is undone by the next push. `release-please.yml` therefore calls
`scripts/dedupe_release_entries.py` after the action — this file covers the repair itself, and then pins the
two things that make it work in place:

* it must run **after** the step that regenerates the section (deduping before it is a no-op);
* it must push with something other than `GITHUB_TOKEN`, because a bot push creates *held* runs on the
  release PR and `DCO / Signed-off-by` is a required check (#2204's lesson).

The duplicate rule is not re-implemented here: the fixtures are checked against
`tests/test_changelog_shape.py`'s `duplicate_entries()`, which is the function that actually blocks a
release.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

import test_changelog_shape as gate  # noqa: E402

from posix_shell import require_posix_shell  # noqa: E402

from scripts.dedupe_release_entries import (  # noqa: E402
    dedupe,
    newest_section_bounds,
    normalise,
    reference_count,
)

WORKFLOW = REPO / ".github" / "workflows" / "release-please.yml"
SCRIPT = REPO / "scripts" / "dedupe_release_entries.py"

# The shape measured on the 2.35.0 release PR: the branch commit and the merge commit that carried the
# same title, each rendered as its own entry.
TWO_COPIES = """# Changelog

## [2.35.0](https://example/compare/v2.34.0...v2.35.0) (2026-09-25)


### Features

* **intake:** detect intakes whose work is already merged ([c1a3a08](https://example/c1a3a08))
* **tools:** compare the two search implementations ([6868b6b](https://example/6868b6b))
* **intake:** detect intakes whose work is already merged ([a6923ea](https://example/a6923ea))
* **tools:** compare the two search implementations ([#2121](https://example/2121)) ([a1abb31](https://example/a1abb31))
* **site:** a change that appears once ([ddddddd](https://example/ddddddd))
"""


def section_of(text: str) -> str:
    lines = text.splitlines()
    start, end = newest_section_bounds(lines)
    return "\n".join(lines[start:end])


# ── the repair ──────────────────────────────────────────────────────────────────────
def test_the_duplicates_the_gate_refuses_to_release_with_are_removed():
    assert gate.duplicate_entries(section_of(TWO_COPIES)), "the fixture no longer reproduces the failure"
    repaired, dropped = dedupe(TWO_COPIES)
    assert len(dropped) == 2, dropped
    assert gate.duplicate_entries(section_of(repaired)) == [], section_of(repaired)


def test_each_change_survives_exactly_once_and_the_order_holds():
    repaired, _ = dedupe(TWO_COPIES)
    bullets = [line for line in repaired.splitlines() if line.strip().startswith("* ")]
    assert len(bullets) == 3, bullets
    assert [normalise(b) for b in bullets] == [
        "* **intake:** detect intakes whose work is already merged",
        "* **tools:** compare the two search implementations",
        "* **site:** a change that appears once",
    ], bullets


def test_the_copy_carrying_the_pull_request_link_is_the_one_kept():
    """Both copies name the commit; only one names the PR. Dropping that one loses the only link a reader
    can follow to the discussion."""
    repaired, _ = dedupe(TWO_COPIES)
    tool_lines = [line for line in repaired.splitlines() if "compare the two search implementations" in line]
    assert len(tool_lines) == 1, tool_lines
    assert "[#2121]" in tool_lines[0], tool_lines[0]


def test_a_later_copy_does_not_move_the_entry_down_the_list():
    """The kept copy takes the position of the first occurrence: the notes' order is the generator's."""
    repaired, _ = dedupe(TWO_COPIES)
    bullets = [line for line in repaired.splitlines() if line.strip().startswith("* ")]
    assert bullets[0].startswith("* **intake:**"), bullets[0]


def test_a_clean_section_is_returned_unchanged():
    once = TWO_COPIES.replace(
        "* **intake:** detect intakes whose work is already merged ([a6923ea](https://example/a6923ea))\n", ""
    ).replace(
        "* **tools:** compare the two search implementations ([6868b6b](https://example/6868b6b))\n", ""
    )
    assert dedupe(once) == (once, [])
    # …and running it twice changes nothing the second time.
    repaired, _ = dedupe(TWO_COPIES)
    assert dedupe(repaired) == (repaired, [])


def test_older_releases_are_left_alone():
    """Same wording in two *different* releases is normal (a regression fixed again is a new change); the
    gate reads the newest section only, and so does this."""
    text = TWO_COPIES + """
## [2.34.0](https://example/compare/v2.33.0...v2.34.0) (2026-09-21)

* **intake:** detect intakes whose work is already merged ([1111111](https://example/1111111))
* **intake:** detect intakes whose work is already merged ([2222222](https://example/2222222))
"""
    repaired, _ = dedupe(text)
    assert repaired.endswith(text[len(TWO_COPIES):]), "an older release section was rewritten"


def test_the_normalised_key_ignores_reference_groups_only():
    assert normalise("* **a:** b ([#1](x)) ([abc](y))") == "* **a:** b"
    assert reference_count("* **a:** b ([#1](x)) ([abc](y))") == 2
    # A subject that legitimately ends with parentheses must survive intact.
    assert normalise("* **a:** b (not a reference)") == "* **a:** b"
    assert reference_count("* **a:** b (not a reference)") == 1


# ── the CLI the workflow calls ──────────────────────────────────────────────────────
def test_check_mode_reports_and_writes_nothing(tmp_path):
    path = tmp_path / "CHANGELOG.md"
    path.write_text(TWO_COPIES, encoding="utf-8")
    proc = subprocess.run([sys.executable, str(SCRIPT), "--check", str(path)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "2 duplicate entries" in proc.stdout, proc.stdout
    assert path.read_text(encoding="utf-8") == TWO_COPIES, "--check rewrote the file"


def test_running_it_rewrites_and_then_reports_clean(tmp_path):
    path = tmp_path / "CHANGELOG.md"
    path.write_text(TWO_COPIES, encoding="utf-8")
    first = subprocess.run([sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert first.returncode == 0, first.stdout + first.stderr
    assert gate.duplicate_entries(section_of(path.read_text(encoding="utf-8"))) == []
    second = subprocess.run([sys.executable, str(SCRIPT), "--check", str(path)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert second.returncode == 0, second.stdout + second.stderr
    assert "no duplicate entries" in second.stdout


# ── the wiring that makes the repair outlive the next push ──────────────────────────
def steps() -> list[dict]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["release"]["steps"]


def step_running_the_script() -> dict:
    for step in steps():
        if "dedupe_release_entries.py" in (step.get("run") or ""):
            return step
    raise AssertionError(f"no step in {WORKFLOW.name} runs dedupe_release_entries.py")


def test_the_repair_runs_after_the_step_that_regenerates_the_section():
    """Deduping a section that is regenerated two steps later is a no-op, and the release PR stays red."""
    names = [str(s.get("name") or s.get("uses") or "") for s in steps()]
    regenerator = next(i for i, n in enumerate(names) if "release-please-action" in n)
    repair = next(i for i, n in enumerate(names) if n == str(step_running_the_script().get("name")))
    assert repair > regenerator, f"the repair ({repair}) runs before the generator ({regenerator}): {names}"


def test_the_repair_push_does_not_use_the_built_in_token():
    """A `GITHUB_TOKEN` push creates held runs, and `DCO / Signed-off-by` is a required check."""
    run = step_running_the_script()["run"]
    # Both spellings this repository uses: `printf 'x-access-token:%s' "$VAR"` (the header form, which is
    # what a checkout without persisted credentials needs) and `x-access-token:${VAR}` inside a URL.
    header_form = re.findall(r"x-access-token:%s'\s*\"\$(\w+)\"", run)
    url_form = re.findall(r"x-access-token:\$\{?(\w+)\}", run)
    references = set(header_form) | set(url_form)
    assert references, "the push no longer builds its own Authorization header — re-check this rule"
    env = step_running_the_script().get("env") or {}
    for variable in references:
        value = str(env.get(variable, ""))
        assert value, f"{variable} is used to push but is not in the step's env"
        assert "secrets.GITHUB_TOKEN" not in value, (
            f"the repair push authenticates with GITHUB_TOKEN ({variable}={value}); the new head's runs "
            "would be held, and DCO is a required check")


def _checkout_step() -> dict:
    for step in steps():
        if str(step.get("uses", "")).startswith("actions/checkout"):
            return step
    raise AssertionError(f"no checkout in {WORKFLOW.name}")


def test_the_pat_push_has_no_persisted_checkout_credentials_to_fight_with():
    """`actions/checkout` stores `GITHUB_TOKEN` in `http.https://github.com/.extraheader` *and* in a
    credentials file reached through `includeIf`; a push that also carries a PAT then has two identities, and
    the checkout's wins. Measured 2026-09-25 on the 2.35.0 release PR: the repair push was attributed to
    `github-actions[bot]`, so all 13 runs on the repaired head came back `action_required` — held, never
    executed — with the required `DCO / Signed-off-by` among them. Unsetting the header alone was not
    enough, which is why the checkout must not persist credentials at all (`auto-sync-prs.yml`'s setting).
    """
    assert (_checkout_step().get("with") or {}).get("persist-credentials") is False, (
        "the checkout persists credentials, so this workflow's PAT pushes can be attributed to the bot")


def test_the_push_names_its_own_credential_and_clears_any_leftover_header():
    run = step_running_the_script()["run"]
    assert "PUSH_TOKEN" in run and "x-access-token:%s" in run, (
        "the push no longer builds its own Authorization header — re-check this rule")
    unset = run.find("git config --unset-all")
    push = run.find("push origin")
    assert unset != -1 and "extraheader" in run[unset:unset + 120], (
        "the belt-and-braces unset of a persisted header is gone")
    assert push != -1, "the step no longer pushes — re-check this rule"
    assert unset < push, "the header is cleared after the push, which is too late"


def test_every_git_push_in_this_workflow_supplies_a_credential():
    """The checkout no longer persists one, so a bare `git push origin` here would simply fail."""
    for step in steps():
        run = step.get("run") or ""
        for line in run.splitlines():
            if "http.extraheader=" in line and " push " in line:
                continue
            if line.strip().startswith("#"):
                continue
            assert not (line.strip().startswith("git push") or "git push origin" in line), (
                f"`{step.get('name')}` pushes without naming a credential, and the checkout persists "
                f"none:\n{line}")


def test_the_repair_does_not_move_the_shared_workspace():
    """The repair used to run in the checkout, leaving it on the release branch. The step that lands the
    version sync stages with `git add -A` and pushes **HEAD**, so it then shipped the release commit and the
    repair along with its own change: measured 2026-09-25, PR #2210 was titled "docs: sync version to
    v2.34.0" and carried the entire 2.35.0 bump. A worktree keeps the shared checkout where it was.
    """
    run = step_running_the_script()["run"]
    assert "git worktree add" in run, "the repair must not switch the branch the rest of the workflow is on"
    assert "git checkout -B" not in run, run
    assert 'git -C "$WORKTREE"' in run, "the repair's git calls must run inside the worktree"


def test_the_checkout_is_restored_after_the_action_that_moved_it():
    """The release-please action rewrites the release branch in place and leaves the workspace on it."""
    names = [str(s.get("name") or s.get("uses") or "") for s in steps()]
    action = next(i for i, s in enumerate(steps())
                  if str(s.get("uses", "")).startswith("googleapis/release-please-action"))
    restore = next((i for i, n in enumerate(names) if n == "Return the checkout to main"), None)
    assert restore is not None, "nothing returns the checkout to main after the action moves it"
    assert restore > action, f"the restore ({restore}) runs before the action ({action})"
    assert str(steps()[restore]["run"]).strip() == "git checkout --force main", steps()[restore]["run"]
    # …and it must come before anything that stages files for a landing.
    lander = next(i for i, s in enumerate(steps()) if "land_change.py" in str(s.get("run") or ""))
    assert restore < lander, "the lander would still push the branch the action left behind"


def test_the_repair_tool_exists_where_the_workflow_reads_it_from():
    assert SCRIPT.is_file(), f"{WORKFLOW.name} copies {SCRIPT.name} from the #main checkout"
    assert (REPO / "CHANGELOG.md").is_file(), "the file the repair edits must exist in the checkout"


def test_the_current_changelog_on_main_needs_no_repair():
    """If this goes red, `main` itself carries duplicates — the repair is for the release branch, and this
    is the signal that the same shape reached `main` through a path that squashes."""
    text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    assert gate.duplicate_entries(section_of(text)) == []

# The shape 2.42.3 actually shipped (2026-10-09). `9adcef7`'s message ends with `Refs #1648`, and
# release-please renders that as a suffix *after* the commit link — outside any parenthesised group,
# so `_TRAILING_GROUP` could not peel it and the entry never matched its PR-numbered twin. The tool
# reported "no duplicate entries" and was, strictly, correct about what it could see.
ONE_COMMIT_TWO_SHAPES = """# Changelog

## [2.42.3](https://example/compare/v2.42.2...v2.42.3) (2026-10-09)


### Bug Fixes

* **test:** the burst-limit test assumed a clock it does not control ([9adcef7](https://example/9adcef7)), closes [#1648](https://example/1648)
* **test:** the burst-limit test assumed a clock it does not control ([#3066](https://example/3066)) ([9adcef7](https://example/9adcef7))
"""

_SUFFIX_COPY = ONE_COMMIT_TWO_SHAPES.splitlines()[7]
_PR_NUMBERED_COPY = ONE_COMMIT_TWO_SHAPES.splitlines()[8]


def test_a_trailing_closes_suffix_does_not_hide_a_duplicate():
    """One commit rendered two ways must normalise to one entry."""
    assert normalise(_SUFFIX_COPY) == normalise(_PR_NUMBERED_COPY)


def test_the_closes_suffix_copy_is_the_one_dropped():
    """The PR-numbered copy carries more references, so it is the one worth keeping."""
    new, dropped = dedupe(ONE_COMMIT_TWO_SHAPES)
    assert len(dropped) == 1, f"expected one drop, got {dropped}"
    assert "closes [#1648]" in dropped[0][1], "the copy carrying only the issue suffix should go"
    # Counted per line, not as a substring: the kept entry names the SHA twice — once in
    # the link text and once inside its URL.
    listed = [ln for ln in new.splitlines() if "9adcef7" in ln]
    assert len(listed) == 1, f"the commit must be listed once, got {listed}"


# ── every open release PR, not just the first one ─────────────────────────────────────
#
# The step used to end its branch list with `[0] // empty`: it took the *first* open branch whose name
# starts with `release-please--` and walked away. Measured 2026-12-18: three release PRs were open
# (#6827 misakanet-setup 0.10.4, #6813 fatal-guard 0.3.4 and #6727 the root 3.31.0), and the run
# 50304511463 (13:25Z) repaired only #6827 — it reported "no duplicate entries in the newest release
# section" about a branch that had none. The two that happened to be clean looked fine; #6727's 3.31.0
# section carried the duplicates, so `tests/test_changelog_shape.py` and this file failed on it and the
# release PR was blocked. One branch of three is not a repair.
#
# The tests below run the step's *own shell* against a real (local) repository, so what they pin is a
# fact about the script rather than a sentence about it.


def _clean_changelog(version: str) -> str:
    return (
        "# Changelog\n"
        "\n"
        f"## [{version}](https://example/compare/v0.0.0...v{version}) (2026-12-18)\n"
        "\n"
        "### Bug Fixes\n"
        "\n"
        "* **core:** one change ([aaaaaaa](https://example/aaaaaaa))\n"
        "* **core:** another change ([bbbbbbb](https://example/bbbbbbb))\n"
    )


def _dirty_changelog(version: str = "3.31.0") -> str:
    """The shape the gate refuses: one change listed twice, the way a merge commit renders it."""
    return (
        "# Changelog\n"
        "\n"
        f"## [{version}](https://example/compare/v0.0.0...v{version}) (2026-12-18)\n"
        "\n"
        "### Bug Fixes\n"
        "\n"
        "* **core:** the same change twice ([aaaaaaa](https://example/aaaaaaa))\n"
        "* **core:** the same change twice ([bbbbbbb](https://example/bbbbbbb))\n"
    )


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    })
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, check=check)


def _release_checkout(tmp_path: Path, branches: dict[str, str]) -> tuple[Path, Path, dict[str, str]]:
    """A repository with one open release branch per entry of `branches` (name → its changelog).

    The remote is a local bare repository, so the step's own `git fetch` / `git worktree add` /
    `git push` run for real; only `gh` and `python3` are stubbed, and only because the step asks GitHub
    for a list and runs a script by name.
    """
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True, capture_output=True,
                   env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull})
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True, capture_output=True,
                   env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull})
    _git(work, "config", "user.email", "t@example.com")
    _git(work, "config", "user.name", "T")
    # The workflow copies the repair tool out of the checkout, so the checkout has to carry it.
    (work / "scripts").mkdir(exist_ok=True)
    shutil.copy(SCRIPT, work / "scripts" / SCRIPT.name)
    (work / "CHANGELOG.md").write_text(_clean_changelog("0.0.0"), encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "base")
    if _git(work, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != "main":
        _git(work, "branch", "-M", "main")
    _git(work, "push", "-q", "origin", "main")

    shas: dict[str, str] = {}
    for name, changelog in branches.items():
        _git(work, "checkout", "-q", "-b", name)
        (work / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
        _git(work, "add", "CHANGELOG.md")
        _git(work, "commit", "-q", "-m", "chore(main): release")
        _git(work, "push", "-q", "origin", name)
        shas[name] = _git(work, "rev-parse", name).stdout.strip()
    _git(work, "checkout", "-q", "main")
    # `actions/checkout` with `fetch-depth: 0` leaves every branch's remote-tracking ref behind.
    _git(work, "fetch", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*")
    return work, origin, shas


# The step's shell, with `gh` and `python3` stubbed.
#
# `gh` emulates the step's own filter: a `[0]` index truncates the list to a single branch (the shape
# the step used to have) and every other shape lists every match. The stub only decides *what the list
# contains*; coping with a list of several branches is the step's own job, and that is what is tested.
_WRAPPER = r"""#!/usr/bin/env bash
gh() {
  local filter="" previous="" argument
  for argument in "$@"; do
    if [ "$previous" = "--jq" ]; then filter="$argument"; fi
    previous="$argument"
  done
  case "$filter" in
    *"[0]"*) printf '%s\n' "$GH_STUB_FIRST_BRANCH" ;;
    *) printf '%s\n' "$GH_STUB_BRANCHES" ;;
  esac
  return 0
}
# `python3` is not a name every platform has; the interpreter that runs this test is.
python3() { "$PYTHON_STUB" "$@"; }
source "$1"
"""


def _run_repair(tmp_path: Path, branches: dict[str, str], *, listed: list[str] | None = None) -> dict:
    """Run the step's real shell against a local repository and report what came out."""
    work, origin, shas = _release_checkout(tmp_path, branches)
    runner = tmp_path / "runner"
    runner.mkdir()
    summary = tmp_path / "summary.md"
    output = tmp_path / "output.txt"
    step = tmp_path / "step.sh"
    step.write_text(step_running_the_script()["run"], encoding="utf-8")
    wrapper = tmp_path / "wrapper.sh"
    wrapper.write_text(_WRAPPER, encoding="utf-8")
    listed = list(branches) if listed is None else listed

    env = dict(os.environ)
    env.update({
        # Relative paths: the step's own paths are built from these, and a relative one behaves the
        # same on every platform (an absolute path would be a different string on every platform).
        "RUNNER_TEMP": os.path.relpath(runner, work),
        "GITHUB_REPOSITORY": "Ikalus1988/MisakaNet",
        "GITHUB_STEP_SUMMARY": os.path.relpath(summary, work),
        "GITHUB_OUTPUT": os.path.relpath(output, work),
        "GH_TOKEN": "stub-token",
        "PUSH_TOKEN": "stub-token",
        "GH_STUB_BRANCHES": "\n".join(listed),
        "GH_STUB_FIRST_BRANCH": listed[0] if listed else "",
        "PYTHON_STUB": sys.executable.replace("\\", "/"),
    })
    proc = subprocess.run(
        [require_posix_shell(), os.path.relpath(wrapper, work), os.path.relpath(step, work)],
        cwd=work, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return {
        "proc": proc,
        "summary": summary.read_text(encoding="utf-8") if summary.exists() else "",
        "output": output.read_text(encoding="utf-8") if output.exists() else "",
        "origin": origin,
        "shas": shas,
    }


def _origin_changelog(origin: Path, branch: str) -> str:
    return _git(origin, "show", f"{branch}:CHANGELOG.md", check=False).stdout


def _origin_sha(origin: Path, branch: str) -> str:
    return _git(origin, "rev-parse", branch, check=False).stdout.strip()


@pytest.mark.skipif(not shutil.which("git"), reason="the step is a git script; without git it proves nothing")
def test_the_repair_covers_every_open_release_please_branch(tmp_path):
    """Three open release PRs, one of them dirty: all three are checked, the dirty one is repaired."""
    branches = {
        "release-please--branches--main": _dirty_changelog("3.31.0"),
        "release-please--branches--main--components--fatal-guard": _clean_changelog("0.3.4"),
        "release-please--branches--main--components--misakanet-setup": _clean_changelog("0.10.4"),
    }
    result = _run_repair(tmp_path, branches)
    proc, summary, origin = result["proc"], result["summary"], result["origin"]

    assert proc.returncode == 0, proc.stdout + proc.stderr
    for name in branches:
        assert name in summary, f"{name} was never looked at:\n{summary}\n{proc.stdout}"
    # A clean branch is *reported*, not skipped in silence: that is what makes "nothing to repair" a
    # fact about this branch rather than an absence.
    assert summary.count("no duplicate entries") == 2, summary
    assert "Checked 3 open release-please branch(es); repaired 1; failed 0." in summary, summary

    # The dirty branch was repaired and pushed …
    repaired = _origin_changelog(origin, "release-please--branches--main")
    assert repaired.count("the same change twice") == 1, repaired
    assert _origin_sha(origin, "release-please--branches--main") != result["shas"]["release-please--branches--main"], (
        "the repair was never pushed")
    # … and the two clean ones were left exactly as they were.
    for name in ("release-please--branches--main--components--fatal-guard",
                 "release-please--branches--main--components--misakanet-setup"):
        assert _origin_sha(origin, name) == result["shas"][name], f"{name} was pushed for nothing"


@pytest.mark.skipif(not shutil.which("git"), reason="the step is a git script; without git it proves nothing")
def test_a_branch_that_cannot_be_repaired_is_named_and_marks_the_run_failed(tmp_path):
    """A branch that cannot be fetched is reported by name — and it does not hide the other branches."""
    branches = {
        "release-please--branches--main": _dirty_changelog("3.31.0"),
        "release-please--branches--main--components--fatal-guard": _clean_changelog("0.3.4"),
    }
    ghost = "release-please--branches--main--components--ghost"
    result = _run_repair(tmp_path, branches, listed=[*branches, ghost])
    proc, summary, origin = result["proc"], result["summary"], result["origin"]

    # The step itself does not fail: a step that fails skips every step after it, and the steps after
    # this one publish the version the run just tagged.
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert ghost in (proc.stdout + proc.stderr), proc.stdout + proc.stderr
    assert ghost in summary, summary
    assert "failed 1" in summary, summary
    # …but the failure is recorded, so the job can end in red.
    assert "outcome=failure" in result["output"], result["output"]
    # The branch that could be handled was still handled: one broken branch does not stop the others.
    assert _origin_changelog(origin, "release-please--branches--main").count("the same change twice") == 1


def test_the_run_fails_after_the_publishes_when_a_branch_could_not_be_repaired():
    """The red verdict comes at the end of the job, so a tagged release is still published."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    job_steps = workflow["jobs"]["release"]["steps"]
    verdicts = [s for s in job_steps if str(s.get("if") or "") == "steps.repair.outcome == 'failure'"]
    assert verdicts, "nothing fails the run when a release branch could not be repaired"
    verdict = verdicts[0]
    assert "exit 1" in str(verdict.get("run") or ""), verdict

    names = [str(s.get("name") or "") for s in job_steps]
    repair = names.index("Drop the duplicate entries in the pending release section")
    verdict_at = names.index(str(verdict.get("name")))
    assert verdict_at > repair, "the verdict has to come after the repair"
    # Every publish has to run before it: a step that fails skips the steps after it, and these are the
    # ones that publish the version the run just tagged.
    for publish in ("Dispatch the PyPI publish", "Dispatch the npm publish", "Dispatch the MCP registry publish"):
        assert names.index(publish) < verdict_at, f"{publish} runs after the step that fails the run"


def test_the_branch_list_is_not_truncated_to_the_first_match():
    """The filter must list *every* open release branch — `[0]` is the defect, spelled out."""
    run = step_running_the_script()["run"]
    match = re.search(r"--jq '([^']+)'", run)
    assert match, "the step no longer filters the pull request list with jq"
    jq = match.group(1)
    assert "release-please--" in jq, jq
    assert "[0]" not in jq, f"the branch list is truncated to one branch again: {jq}"
    assert "while IFS= read -r BRANCH" in run, "the step must walk the whole list, not take one entry"