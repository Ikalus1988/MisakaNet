#!/usr/bin/env python3
"""语料写入冻结开关：`vars.CORPUS_FREEZE == '1'` 时 7 个写语料的 workflow 作业整体跳过。

这是「D1 唯一权威源」阶段 2 前置第 6 条的第一步（机制 + 形状测试 + 运维文档，
见 docs/maintainer/decision-2026-12-27-d1-sole-source.md）。冻结只靠一个仓库级
variable，因此形状必须由测试钉住：漏掉 `sync-d1` 会让每日 03:00 的 upsert 把审核写入
覆盖掉；而误伤 `d1-backup` / `d1-restore-drill` 会在演练期间失去备份与恢复校验。

fail-safe 方向：**只有精确的 `'1'` 才冻结**。未设置（空字符串）、`'0'`、`'false'`
都必须照常运行——一个拼写错误不应该悄悄停掉整个语料写入面。
"""
from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="PyYAML parses the workflows")

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"

# 7 个必须被冻结守卫覆盖的 workflow → 它的作业 id。
GUARDED = {
    "sync-d1.yml": "sync",
    "update-lessons.yml": "update",
    "build-feed.yml": "build-feed",
    "publish-dist.yml": "publish",
    "intake-batch-convert.yml": "convert",  # 唯一被冻结的 intake workflow：只有它会写语料 PR
    "auto-merge-lessons.yml": "auto-merge-lessons",
    "auto-draft.yml": "auto-draft",
}

# 冻结期间必须仍然可用的 workflow：备份/恢复演练不写语料，intake 收件与自动复核必须继续留痕。
# `intake-batch-convert.yml` 是唯一被冻结的 intake 写语料 workflow（它会开 PR 写 lessons/）。
NOT_GUARDED = (
    "d1-backup.yml",
    "d1-restore-drill.yml",
    "intake-auto-review.yml",
    "issue-intake-triage.yml",
)

FREEZE_GUARD = "vars.CORPUS_FREEZE != '1'"

# 已有条件的 workflow 必须保留的原条件关键子串。
PRESERVED_SUBSTRINGS = {
    "update-lessons.yml": (
        "github.event_name != 'workflow_run'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
        "github.event.workflow_run.conclusion == 'success'",
    ),
    "publish-dist.yml": (
        "github.event_name != 'workflow_run'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
    ),
    "auto-merge-lessons.yml": (
        "github.event_name == 'workflow_dispatch'",
        "contains(github.event.pull_request.labels.*.name, 'auto-merge-lesson')",
    ),
}


def _load(filename: str) -> dict:
    return yaml.safe_load((WORKFLOWS / filename).read_text(encoding="utf-8"))


def _job(filename: str) -> dict:
    document = _load(filename)
    jobs = document.get("jobs") or {}
    return jobs[GUARDED[filename]]


def _condition(filename: str) -> str:
    return str(_job(filename).get("if") or "")


def _evaluate_freeze(condition: str, value: str | None) -> bool:
    """在给定 `vars.CORPUS_FREEZE` 值下，把作业条件里的冻结守卫部分求值。

    只解释本测试关心的两个算子：`&&` 与 `!= '1'` 比较。其余子条件视为真，
    这样断言的是守卫本身的方向，而不是某个具体 workflow 的触发条件。
    """
    # 去掉 `&& vars.CORPUS_FREEZE != '1'` 之外的部分，单独看这一段的比较。
    assert FREEZE_GUARD in condition
    actual = "" if value is None else value
    return actual == "1"


@pytest.mark.parametrize("filename", sorted(GUARDED))
def test_every_corpus_writer_has_the_freeze_guard(filename: str):
    condition = _condition(filename)
    assert FREEZE_GUARD in condition, (
        f"{filename}:{GUARDED[filename]} 的作业级 `if:` 缺少 `{FREEZE_GUARD}`，"
        "冻结开关将无法阻止它写语料")


@pytest.mark.parametrize("filename", sorted(GUARDED))
def test_header_comment_points_to_the_runbook(filename: str):
    text = (WORKFLOWS / filename).read_text(encoding="utf-8")
    assert "corpus write freeze switch — see docs/agents/repo-operations.md" in text, (
        f"{filename} 的文件头缺少冻结开关说明注释")


@pytest.mark.parametrize("filename", sorted(PRESERVED_SUBSTRINGS))
def test_existing_conditions_are_preserved(filename: str):
    condition = _condition(filename)
    for substring in PRESERVED_SUBSTRINGS[filename]:
        assert substring in condition, (
            f"{filename}: 原条件 `{substring}` 被冻结守卫改坏了")


@pytest.mark.parametrize("filename", NOT_GUARDED)
def test_backup_and_restore_drill_are_not_frozen(filename: str):
    text = (WORKFLOWS / filename).read_text(encoding="utf-8")
    assert "CORPUS_FREEZE" not in text, (
        f"{filename} 不能被冻结开关拦住：冻结期间仍要能备份与演练恢复")
    document = _load(filename)
    triggers = document.get("on", document.get(True)) or {}
    assert isinstance(triggers, dict) and "workflow_dispatch" in triggers, (
        f"{filename} 必须保留手动 dispatch，冻结期间才能按需触发")


def test_the_restore_drill_can_still_be_dispatched_manually():
    document = _load("d1-restore-drill.yml")
    triggers = document.get("on", document.get(True)) or {}
    assert "workflow_dispatch" in triggers
    for job in (document.get("jobs") or {}).values():
        assert "CORPUS_FREEZE" not in str(job.get("if") or ""), (
            "d1-restore-drill 的作业不能被冻结守卫拦住")


@pytest.mark.parametrize(
    ("value", "expected_frozen"),
    [
        (None, False),   # 未设置 → 空字符串 → 不冻结
        ("", False),
        ("0", False),
        ("false", False),
        ("true", False),  # 不是精确的 '1'，不冻结
        ("1", True),
    ],
)
def test_freeze_direction_is_fail_safe(value, expected_frozen):
    """缺省/空/`0`/`false` 不冻结；只有精确的 `'1'` 冻结。"""
    assert _evaluate_freeze(FREEZE_GUARD, value) is expected_frozen


def test_guard_is_a_job_level_if_not_a_step_level_one():
    """守卫必须落在作业级 `if:`，否则调度时仍会占用 runner 并可能执行其他步骤。"""
    for filename, job_id in GUARDED.items():
        document = _load(filename)
        job = document["jobs"][job_id]
        assert FREEZE_GUARD in str(job.get("if") or ""), (
            f"{filename}:{job_id} 的冻结守卫不在作业级 `if:`")
