"""Git lessons/ PR entry is closed during the D1 sole-source switch freeze.

The guard lives inside the already-required `gate` check of lesson-gate.yml, so a new lessons PR
cannot merge while CORPUS_FREEZE=1; the message points contributors to the D1 review queue.
"""
from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "lesson-gate.yml"


def test_lessons_pr_guard_fails_the_required_gate_with_migration_guidance():
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = spec["jobs"]["gate"]["steps"]
    names = [step.get("name") for step in steps]
    guard_name = "Reject Git corpus/derived artifacts or retired writeback workflows"
    assert guard_name in names
    step = next(s for s in steps if s.get("name") == guard_name)
    assert "steps.changed.outputs.any_changed == 'true'" in step["if"]
    script = step["run"]
    assert "misakanet_write_lesson" not in script
    assert "submit_intake" in script
    assert "anti-backflow" in script
    assert "exit 1" in script
    guard_index = names.index(step["name"])
    changed_index = names.index("Get blocked corpus/derived/workflow changes")
    assert guard_index > changed_index, "the guard needs the changed-files output it tests"
    assert guard_index == changed_index + 1, (
        "the guard runs right after changed-file detection so a lessons/ PR fails before any other step"
    )
    assert "continue-on-error" not in step, "the anti-backflow guard must fail the required gate"


def test_legacy_git_lesson_quality_gate_steps_are_retired():
    """Stage 4 / S4-3: the Git lessons/ PR quality-gate branches and main-side generator check are gone.

    D1 is the sole corpus source; keeping the legacy strict/advisory `lesson_gate.py` runs, the
    A/M classification and the main-side generator freshness check would keep CI logic alive for a
    PR flow that is closed (`CORPUS_FREEZE=1`). The server-side gate (`lesson_gate_server.py`) is
    what evaluates candidates now.
    """
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = spec["jobs"]["gate"]["steps"]
    names = [step.get("name") for step in steps]
    for retired in (
        "Classify added vs modified lesson files",
        "Run lesson quality gate (strict — NEW files)",
        "Run lesson quality gate (advisory — modified existing files)",
        "Main-side generated files must match the corpus",
        "Comment gate result on PR",
    ):
        assert retired not in names, f"{retired!r} served the closed Git lessons/ PR flow and must be gone"
    scripts = "\n".join(step.get("run", "") for step in steps)
    for retired in (
        "python3 scripts/lesson_gate.py",
        "scripts/update_lessons_json.py",
        "scripts/export_okf.py",
        "scripts/sync_lesson_count.py",
        "scripts/rebuild_lessons_index.py",
        "scripts/ci/check_dist_diff.py",
    ):
        assert retired not in scripts, f"the closed Git lessons/ PR gate still runs {retired!r}"
    permissions = spec.get("permissions") or {}
    assert permissions.get("contents") == "read"
    assert "issues" not in permissions and "pull-requests" not in permissions, (
        "with the PR comment step retired, the gate no longer needs issues/pull-requests write"
    )


def test_no_lessons_pr_still_reports_success_with_migration_notice():
    """A required status check must always report on every PR (#1920), even with no lessons/ change."""
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    triggers = spec.get("on") or spec.get(True) or {}
    assert "pull_request" in triggers, "the required gate must run on every pull request"
    pr_trigger = triggers.get("pull_request") or {}
    assert "paths" not in pr_trigger and "paths-ignore" not in pr_trigger, (
        "a paths filter would leave PRs without lessons/ changes waiting forever for this context"
    )
    job = spec["jobs"]["gate"]
    assert "if" not in job, "the gate job must not be able to skip itself"
    steps = job["steps"]
    step = next(s for s in steps if s.get("name") == "No protected changes — nothing for this gate to check")
    assert "steps.changed.outputs.any_changed != 'true'" in step["if"]
    script = step["run"]
    assert "still reports success on purpose" in script
    assert "submit_intake" in script
    assert "exit 1" not in script, (
        "the no-lessons branch is what keeps the required check green/reporting on ordinary PRs"
    )
    assert "continue-on-error" not in step


def test_contribution_guide_points_contributors_away_from_git_lesson_prs():
    text = (REPO / "docs" / "agents" / "retrieval-and-contribution.md").read_text(encoding="utf-8")
    assert "Git `lessons/` PR 入口关闭" in text
    assert "misakanet_submit_intake" in text and "misakanet_write_lesson" in text  # retired note stays documented


def test_changed_file_detection_covers_corpus_derived_paths_and_retired_workflows():
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = spec["jobs"]["gate"]["steps"]
    step = next(s for s in steps if s.get("name") == "Get blocked corpus/derived/workflow changes")
    patterns = [line.strip() for line in step["with"]["files"].splitlines() if line.strip()]
    for expected in (
        "lessons/**",
        "docs/lessons/**",
        "docs/topics/**",
        "docs/sitemap.xml",
        "docs/_redirects",
        "docs/.generated-pages.json",
        "docs/data/lessons.json",
        "docs/data/lessons-lite.json",
        "data/lessons.json",
        "data/okf/lessons.jsonl",
        "docs/llms-full.txt",
        ".github/workflows/sync-d1.yml",
        ".github/workflows/update-lessons.yml",
        ".github/workflows/build-feed.yml",
        ".github/workflows/intake-batch-convert.yml",
        ".github/workflows/auto-draft.yml",
        ".github/workflows/auto-merge-lessons.yml",
    ):
        assert expected in patterns, f"anti-backflow changed-files filter misses {expected!r}"


def test_ci_only_unported_shell_regex_path_is_retired():
    """Stage 4 / S4-3: retire the shell regex CI path that only served Git lessons/ PRs.

    `lesson_gate_server.py` keeps `ci_only_unported` as an explicit non-blocking, not_applicable
    gate marker (parity-tested), while the CI-side shell scan step in `lesson-security.yml` no
    longer runs. The ported injection scan stays in the security workflow.
    """
    security = (REPO / ".github" / "workflows" / "lesson-security.yml").read_text(encoding="utf-8")
    spec = yaml.safe_load(security)
    steps = [step for job in spec["jobs"].values() for step in job.get("steps") or []]
    names = [step.get("name") for step in steps]
    assert "Scan for dangling shell commands outside code blocks" not in names, (
        "the ci_only_unported dangling-shell regex was retired with the Git lessons/ PR flow"
    )
    scripts = "\n".join(step.get("run", "") for step in steps)
    assert "dangling" not in scripts.lower()
    assert "scripts/injection_scan.py --dir lessons" in scripts, (
        "the prompt-injection scan (ported into the server gate) must remain in lesson-security.yml"
    )
