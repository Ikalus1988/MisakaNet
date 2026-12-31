#!/usr/bin/env python3
"""冻结开关：分开「Git→D1 写回冻结」与「D1→站点发布冻结」。

D1 唯一源迁移（docs/maintainer/decision-2026-12-27-d1-sole-source.md、Stage 4 S4-5）：

* `vars.CORPUS_FREEZE`（旧开关）与 `vars.CORPUS_WRITE_FREEZE` 冻结 6 个仍会写 Git/D1 语料的
  旧 workflow。旧变量继续被检查，保证当前生产 `CORPUS_FREEZE=1` 在滚动发布期间仍然是
  fail-closed 的写回冻结（缺省/空/`0`/`false` 不冻结，只有精确的 `'1'` 冻结）。
* `vars.SITE_PUBLISH_FREEZE` 单独冻结 `publish-dist.yml`。它只读已校验的 D1 snapshot、在临时
  runner 构建并直接部署站点，不写 `main`，所以 Git→D1 写回冻结期间可以继续发布；反之写回
  workflow 也不再检查发布冻结变量。
* `d1-backup.yml`、`d1-restore-drill.yml`、`intake-auto-review.yml`、`issue-intake-triage.yml`、
  `publish-snapshots.yml`、`lesson-review.yml` 不写 Git 语料，必须保持可运行（尤其备份、恢复演练
  与 D1 审核发布），不能带任何冻结守卫。

形状由测试钉住：每个写回 workflow 同时带旧/新写回守卫，发布 workflow 只带发布守卫且不出现写回
变量，备份/演练/审核不被误伤。回滚 = revert 本改动，恢复单一 `CORPUS_FREEZE` 守卫；需要同时停
写回与发布时，设置两个冻结变量即可（`gh variable set CORPUS_FREEZE --body 1` 与
`gh variable set SITE_PUBLISH_FREEZE --body 1`）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="PyYAML parses the workflows")

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"

# 6 个必须被 Git→D1 写回冻结守卫覆盖的 workflow → 它的作业 id。
WRITE_GUARDED = {
    "sync-d1.yml": "sync",
    "update-lessons.yml": "update",
    "build-feed.yml": "build-feed",
    "intake-batch-convert.yml": "convert",  # 唯一被冻结的 intake workflow：只有它会写语料 PR
    "auto-merge-lessons.yml": "auto-merge-lessons",
    "auto-draft.yml": "auto-draft",
}

# 发布 workflow 单独守卫；不是写回 workflow。
PUBLISH_WORKFLOW = "publish-dist.yml"
PUBLISH_JOB = "publish"

# 冻结期间必须仍然可用的 workflow：备份、恢复演练、D1 快照发布与 D1 审核发布都不写 Git 语料。
NOT_GUARDED = (
    "d1-backup.yml",
    "d1-restore-drill.yml",
    "intake-auto-review.yml",
    "issue-intake-triage.yml",
    "publish-snapshots.yml",
    "lesson-review.yml",
)

LEGACY_WRITE_GUARD = "vars.CORPUS_FREEZE != '1'"
WRITE_FREEZE_GUARD = "vars.CORPUS_WRITE_FREEZE != '1'"
WRITE_FREEZE_CONJUNCTION = f"{LEGACY_WRITE_GUARD} && {WRITE_FREEZE_GUARD}"
PUBLISH_FREEZE_GUARD = "vars.SITE_PUBLISH_FREEZE != '1'"

# 已有条件的 workflow 必须保留的原条件关键子串。
PRESERVED_SUBSTRINGS = {
    "update-lessons.yml": (
        "github.event_name != 'workflow_run'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
        "github.event.workflow_run.conclusion == 'success'",
    ),
    "auto-merge-lessons.yml": (
        "github.event_name == 'workflow_dispatch'",
        "contains(github.event.pull_request.labels.*.name, 'auto-merge-lesson')",
    ),
}
PUBLISH_PRESERVED_SUBSTRINGS = (
    "github.event_name != 'workflow_run'",
    "github.event.workflow_run.head_repository.full_name == github.repository",
)


def _load(filename: str) -> dict:
    return yaml.safe_load((WORKFLOWS / filename).read_text(encoding="utf-8"))


def _job(filename: str, job_id: str) -> dict:
    document = _load(filename)
    jobs = document.get("jobs") or {}
    return jobs[job_id]


def _condition(filename: str, job_id: str) -> str:
    return str(_job(filename, job_id).get("if") or "")


def _evaluate_guard_clause(clause: str, values: dict[str, str]) -> bool:
    """Evaluate our simple `vars.NAME != '1'` conjunction without dynamic execution.

    This reads the same guard text that is pinned in the workflows and checks its direction; it is
    deliberately not a general expression evaluator.
    """
    results = []
    for part in clause.split("&&"):
        match = re.fullmatch(r"\s*vars\.([A-Z0-9_]+) != '1'\s*", part)
        assert match, f"unexpected guard clause: {part!r}"
        results.append(values.get(match.group(1), "") != "1")
    return all(results)


@pytest.mark.parametrize("filename", sorted(WRITE_GUARDED))
def test_every_corpus_writer_has_the_write_freeze_guards(filename: str):
    condition = _condition(filename, WRITE_GUARDED[filename])
    assert LEGACY_WRITE_GUARD in condition, (
        f"{filename}:{WRITE_GUARDED[filename]} 缺少旧写回守卫 `{LEGACY_WRITE_GUARD}`，"
        "当前生产 `CORPUS_FREEZE=1` 会无法阻止它写语料")
    assert WRITE_FREEZE_GUARD in condition, (
        f"{filename}:{WRITE_GUARDED[filename]} 缺少新写回守卫 `{WRITE_FREEZE_GUARD}`")
    assert WRITE_FREEZE_CONJUNCTION in condition, (
        f"{filename}:{WRITE_GUARDED[filename]} 的写回守卫必须以 `&&` 合取，"
        "任意一个变量为 1 都应冻结")


@pytest.mark.parametrize("filename", sorted(WRITE_GUARDED))
def test_write_workflows_are_not_tied_to_the_publish_freeze(filename: str):
    condition = _condition(filename, WRITE_GUARDED[filename])
    assert "SITE_PUBLISH_FREEZE" not in condition, (
        f"{filename}: 写回工作流不能检查发布冻结变量")


def test_publish_workflow_has_only_the_publish_freeze_guard():
    condition = _condition(PUBLISH_WORKFLOW, PUBLISH_JOB)
    assert PUBLISH_FREEZE_GUARD in condition, (
        "publish-dist.yml 缺少独立的 `SITE_PUBLISH_FREEZE` 守卫")
    assert "CORPUS_FREEZE" not in condition and "CORPUS_WRITE_FREEZE" not in condition, (
        "publish-dist.yml 不能被 Git→D1 写回冻结误挡：它只读 D1 snapshot、不写 main")


def test_publish_workflow_header_names_the_publish_freeze():
    text = (WORKFLOWS / PUBLISH_WORKFLOW).read_text(encoding="utf-8")
    assert "Site publish freeze switch" in text or "site publish freeze switch" in text, (
        "publish-dist.yml 文件头要说明这是独立的发布冻结开关")
    assert "see docs/agents/repo-operations.md" in text


@pytest.mark.parametrize("filename", sorted(WRITE_GUARDED))
def test_header_comment_points_to_the_runbook(filename: str):
    text = (WORKFLOWS / filename).read_text(encoding="utf-8")
    assert "corpus write freeze switch — see docs/agents/repo-operations.md" in text, (
        f"{filename} 的文件头缺少冻结开关说明注释")


@pytest.mark.parametrize("filename", sorted(PRESERVED_SUBSTRINGS))
def test_existing_conditions_are_preserved(filename: str):
    condition = _condition(filename, WRITE_GUARDED[filename])
    for substring in PRESERVED_SUBSTRINGS[filename]:
        assert substring in condition, (
            f"{filename}: 原条件 `{substring}` 被冻结守卫改坏了")


def test_publish_condition_preserves_the_fork_guard():
    condition = _condition(PUBLISH_WORKFLOW, PUBLISH_JOB)
    for substring in PUBLISH_PRESERVED_SUBSTRINGS:
        assert substring in condition, (
            f"{PUBLISH_WORKFLOW}: 原条件 `{substring}` 被冻结守卫改坏了")


@pytest.mark.parametrize("filename", NOT_GUARDED)
def test_backup_drill_and_d1_publication_are_not_frozen(filename: str):
    text = (WORKFLOWS / filename).read_text(encoding="utf-8")
    for var in ("CORPUS_FREEZE", "CORPUS_WRITE_FREEZE", "SITE_PUBLISH_FREEZE"):
        assert var not in text, (
            f"{filename} 不能被冻结开关（{var}）拦住：冻结期间仍要能备份、演练与发布 D1 数据")
    document = _load(filename)
    triggers = document.get("on", document.get(True)) or {}
    assert isinstance(triggers, dict) and "workflow_dispatch" in triggers, (
        f"{filename} 必须保留手动 dispatch，冻结期间才能按需触发")


def test_the_restore_drill_can_still_be_dispatched_manually():
    document = _load("d1-restore-drill.yml")
    triggers = document.get("on", document.get(True)) or {}
    assert "workflow_dispatch" in triggers
    for job in (document.get("jobs") or {}).values():
        condition = str(job.get("if") or "")
        for var in ("CORPUS_FREEZE", "CORPUS_WRITE_FREEZE", "SITE_PUBLISH_FREEZE"):
            assert var not in condition, "d1-restore-drill 的作业不能被冻结守卫拦住"


@pytest.mark.parametrize("value", [None, "", "0", "false", "true"])
def test_write_guards_are_not_frozen_by_anything_but_exact_one(value):
    """缺省/空/`0`/`false` 不冻结；只有精确的 `'1'` 冻结（旧变量与新变量一致）。"""
    values = {
        "CORPUS_FREEZE": "" if value is None else value,
        "CORPUS_WRITE_FREEZE": "",
    }
    assert _evaluate_guard_clause(WRITE_FREEZE_CONJUNCTION, values) is True


def test_either_write_freeze_variable_freezes_the_conjunction():
    for values in (
        {"CORPUS_FREEZE": "1", "CORPUS_WRITE_FREEZE": ""},
        {"CORPUS_FREEZE": "", "CORPUS_WRITE_FREEZE": "1"},
        {"CORPUS_FREEZE": "1", "CORPUS_WRITE_FREEZE": "1"},
    ):
        assert _evaluate_guard_clause(WRITE_FREEZE_CONJUNCTION, values) is False


@pytest.mark.parametrize("value,expected_allowed", [
    (None, True),
    ("", True),
    ("0", True),
    ("false", True),
    ("true", True),
    ("1", False),
])
def test_publish_freeze_direction_is_fail_safe(value, expected_allowed):
    values = {"SITE_PUBLISH_FREEZE": "" if value is None else value}
    assert _evaluate_guard_clause(PUBLISH_FREEZE_GUARD, values) is expected_allowed


def test_guards_are_job_level_if_not_step_level():
    """守卫必须落在作业级 `if:`，否则调度时仍会占用 runner 并可能执行其他步骤。"""
    for filename, job_id in WRITE_GUARDED.items():
        document = _load(filename)
        job = document["jobs"][job_id]
        condition = str(job.get("if") or "")
        assert LEGACY_WRITE_GUARD in condition and WRITE_FREEZE_GUARD in condition, (
            f"{filename}:{job_id} 的写回冻结守卫不在作业级 `if:`")
    document = _load(PUBLISH_WORKFLOW)
    assert PUBLISH_FREEZE_GUARD in str(document["jobs"][PUBLISH_JOB].get("if") or ""), (
        f"{PUBLISH_WORKFLOW}:{PUBLISH_JOB} 的发布冻结守卫不在作业级 `if:`")
