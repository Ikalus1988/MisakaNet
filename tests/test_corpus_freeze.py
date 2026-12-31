#!/usr/bin/env python3
"""冻结开关：Stage 5 之后只剩「D1→站点发布冻结」，旧写回 workflow 已退役。

Stage 4 S4-5 split `CORPUS_FREEZE` into Git→D1 write freeze and site publish freeze. Stage 5
(2026-12-31) deleted the Git corpus and every retired writeback workflow, so the persistent
guarantee is now:

* `publish-dist.yml` is gated only by `vars.SITE_PUBLISH_FREEZE != '1'`; it reads the verified D1
  snapshot and builds/deploys in an ephemeral workspace, never writing main;
* the six old Git→D1 writers are gone from `.github/workflows/` (re-adding one is rejected by the
  required `lesson-gate` anti-backflow check);
* backup/drill/D1 publication workflows stay usable during freezes (no freeze variables).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="PyYAML parses the workflows")

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"

RETIRED_WRITEBACK_WORKFLOWS = (
    "sync-d1.yml",
    "update-lessons.yml",
    "build-feed.yml",
    "intake-batch-convert.yml",
    "auto-draft.yml",
    "auto-merge-lessons.yml",
    "auto-merge-sweep.yml",
)

PUBLISH_WORKFLOW = "publish-dist.yml"
PUBLISH_JOB = "publish"
PUBLISH_FREEZE_GUARD = "vars.SITE_PUBLISH_FREEZE != '1'"

# 冻结期间必须仍然可用的 workflow：备份、恢复演练、D1 快照发布、D1 审核发布与静态元数据刷新。
NOT_GUARDED = (
    "d1-backup.yml",
    "d1-restore-drill.yml",
    "intake-auto-review.yml",
    "issue-intake-triage.yml",
    "publish-snapshots.yml",
    "lesson-review.yml",
    "refresh-static-metadata.yml",
)


def _load(filename: str) -> dict:
    return yaml.safe_load((WORKFLOWS / filename).read_text(encoding="utf-8"))


def _condition(filename: str, job_id: str) -> str:
    return str(_load(filename)["jobs"][job_id].get("if") or "")


def _evaluate_guard_clause(clause: str, values: dict[str, str]) -> bool:
    results = []
    for part in clause.split("&&"):
        match = re.fullmatch(r"\s*vars\.([A-Z0-9_]+) != '1'\s*", part)
        assert match, f"unexpected guard clause: {part!r}"
        results.append(values.get(match.group(1), "") != "1")
    return all(results)


@pytest.mark.parametrize("filename", RETIRED_WRITEBACK_WORKFLOWS)
def test_retired_git_d1_writeback_workflows_are_gone(filename: str):
    assert not (WORKFLOWS / filename).exists(), (
        f"{filename} was retired by Stage 5 (D1 sole source); re-adding a Git→D1 writeback path "
        "would reopen a second authority for the corpus")


def test_publish_workflow_has_only_the_publish_freeze_guard():
    condition = _condition(PUBLISH_WORKFLOW, PUBLISH_JOB)
    assert PUBLISH_FREEZE_GUARD in condition, (
        "publish-dist.yml 缺少独立的 `SITE_PUBLISH_FREEZE` 守卫")
    assert "CORPUS_FREEZE" not in condition and "CORPUS_WRITE_FREEZE" not in condition, (
        "publish-dist.yml 不能被 Git→D1 写回冻结误挡：它只读 D1 snapshot、不写 main")


def test_publish_workflow_header_names_the_publish_freeze():
    text = (WORKFLOWS / PUBLISH_WORKFLOW).read_text(encoding="utf-8")
    assert "Site publish freeze switch" in text or "site publish freeze switch" in text
    assert "see docs/agents/repo-operations.md" in text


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


def test_publish_freeze_guard_is_job_level():
    document = _load(PUBLISH_WORKFLOW)
    assert PUBLISH_FREEZE_GUARD in str(document["jobs"][PUBLISH_JOB].get("if") or ""), (
        f"{PUBLISH_WORKFLOW}:{PUBLISH_JOB} 的发布冻结守卫不在作业级 `if:`")
