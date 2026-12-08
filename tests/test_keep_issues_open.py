#!/usr/bin/env python3
"""`keep` means "a surface, not a backlog item" — prove that both halves hold.

A label that promises "never closed" is only worth what enforces it, so the tests are written as the
two ways that promise can fail:

* a **closer** ignoring it — `close_settled_intakes.NEVER_CLOSE` must contain `keep`, and an issue
  carrying it must stay open even when every closing rule applies;
* a **close that already happened** — a bot, a bulk edit, a mis-click — must be undone by the
  reopener, which is the half that does not depend on every closer behaving.

The reopener's own failure direction is the other half of the contract: a list it cannot read exits 2
rather than reporting "nothing to reopen", and a thread it cannot read is reopened but not
re-commented (guessing "no comments" is how a duplicate appears).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import close_settled_intakes as csi  # noqa: E402
from scripts import keep_issues_open as kio  # noqa: E402

WORKFLOWS = REPO / ".github" / "workflows"


def an_issue(number, state="closed", *labels, pull_request=False):
    row = {"number": number, "title": f"issue {number}", "state": state,
           "closed_at": "2026-12-05T20:59:32Z",
           "labels": [{"name": name} for name in labels]}
    if pull_request:
        row["pull_request"] = {"url": "https://example.invalid"}
    return row


# ── the convention, at the closer ────────────────────────────────────────────────────────────────

def test_keep_is_a_guarded_label():
    assert kio.LABEL in csi.NEVER_CLOSE, (
        "`keep` is not in NEVER_CLOSE: close_settled_intakes.py would close a `keep` issue that "
        "also carries `answered` or `auto-rejected` — that is how #6077 disappeared on 2026-12-05")


@pytest.mark.parametrize("rule_label", ["answered", "auto-rejected"])
def test_a_keep_issue_survives_every_closing_rule(rule_label):
    result = csi.plan([an_issue(6077, "closed", "keep", rule_label)])
    assert result["total"] == 0, f"a `keep` issue was closeable by the {rule_label} rule"


# ── the reopener's selection ─────────────────────────────────────────────────────────────────────

def test_a_closed_keep_issue_is_a_candidate():
    result = kio.plan([an_issue(6077, "closed", "keep", "zero-bounty")])
    assert [row["number"] for row in result["reopen"]] == [6077]


def test_an_open_keep_issue_is_not_a_candidate():
    assert kio.plan([an_issue(6077, "open", "keep")])["total"] == 0


def test_a_closed_issue_without_keep_is_not_a_candidate():
    assert kio.plan([an_issue(5, "closed", "zero-bounty")])["total"] == 0


def test_a_pull_request_is_not_an_issue():
    assert kio.plan([an_issue(9, "closed", "keep", pull_request=True)])["total"] == 0


def test_the_plan_is_sorted_so_two_runs_agree():
    result = kio.plan([an_issue(30, "closed", "keep"), an_issue(7, "closed", "keep")])
    assert [row["number"] for row in result["reopen"]] == [7, 30]


def test_an_empty_plan_says_so_without_implying_failure():
    text = kio.format_plan(kio.plan([]))
    assert "would reopen    : 0" in text
    assert "这不是失败" in text


# ── the reopener's write path, through the real functions ────────────────────────────────────────

class FakeGh:
    """Records the argv of every `gh` call and answers per endpoint."""

    def __init__(self, comments=None, fail_comments=False, fail_patch=False):
        self.calls: list[tuple[str, ...]] = []
        self.comments = comments or []
        self.fail_comments = fail_comments
        self.fail_patch = fail_patch

    def __call__(self, *args):
        self.calls.append(tuple(args))
        joined = " ".join(args)
        if "/comments" in joined and "POST" not in args and "POST" not in joined:
            if self.fail_comments:
                return SimpleNamespace(returncode=1, stdout="", stderr="boom")
            return SimpleNamespace(returncode=0, stdout=json.dumps(self.comments), stderr="")
        return SimpleNamespace(returncode=1 if self.fail_patch else 0, stdout="", stderr="")


def test_apply_reopens_only_the_candidates(monkeypatch):
    fake = FakeGh()
    monkeypatch.setattr(kio, "_gh", fake)
    result = kio.apply(kio.plan([an_issue(7, "closed", "keep"), an_issue(8, "open", "keep")]))

    assert result["reopened"] == [7]
    patched = [call for call in fake.calls if "PATCH" in call]
    assert patched and all("issues/7" in " ".join(call) for call in patched), fake.calls
    assert all("issues/8" not in " ".join(call) for call in fake.calls)


def test_apply_explains_once_and_never_again(monkeypatch):
    first = FakeGh()
    monkeypatch.setattr(kio, "_gh", first)
    result = kio.apply(kio.plan([an_issue(7, "closed", "keep")]))
    assert result["commented"] == [7]
    assert any("/comments" in " ".join(call) and kio.MARKER in " ".join(call) for call in first.calls)

    second = FakeGh(comments=[{"body": f"{kio.MARKER}\n\nreopened"}])
    monkeypatch.setattr(kio, "_gh", second)
    result = kio.apply(kio.plan([an_issue(7, "closed", "keep")]))
    assert result["commented"] == [], "a re-close/reopen cycle must not stack comments"
    assert result["reopened"] == [7], "the reopen still happens — only the comment is skipped"


def test_an_unreadable_thread_is_reopened_but_not_explained(monkeypatch):
    """Cannot-tell is not "no comments": reopening is safe, guessing the comment is not."""
    fake = FakeGh(fail_comments=True)
    monkeypatch.setattr(kio, "_gh", fake)
    result = kio.apply(kio.plan([an_issue(7, "closed", "keep")]))
    assert result["reopened"] == [7]
    assert result["commented"] == []
    assert [row["number"] for row in result["unreadable_threads"]] == [7]


# ── the contract: a run that cannot see is not a run that found nothing ─────────────────────────

def test_an_unreadable_list_exits_two(monkeypatch, capsys):
    def boom(*args):
        return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 502")
    monkeypatch.setattr(kio, "_gh", boom)
    assert kio.main(["--json"]) == 2
    assert "could not read" in capsys.readouterr().err


def test_a_missing_jsonl_file_exits_two(tmp_path, capsys):
    assert kio.main(["--jsonl", str(tmp_path / "absent.json")]) == 2
    assert "could not read" in capsys.readouterr().err


def test_a_dry_run_writes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "rows.jsonl"
    path.write_text(json.dumps(an_issue(7, "closed", "keep")) + "\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(kio, "_gh", lambda *args: calls.append(args) or SimpleNamespace(
        returncode=0, stdout="[]", stderr=""))
    assert kio.main(["--jsonl", str(path)]) == 0
    assert calls == [], "`--jsonl` is offline and a dry run is a dry run: no API call at all"


def test_apply_explains_the_label_is_the_switch():
    """The comment must tell a maintainer how to close it for good, or the loop is a mystery box."""
    assert kio.LABEL in kio.COMMENT
    assert "remove the `keep` label" in kio.COMMENT


# ── published in the inventory the repository reads ─────────────────────────────────────────────

def test_the_workflow_is_authenticated_bounded_and_manual():
    document = yaml.safe_load((WORKFLOWS / "protect-pinned-issues.yml").read_text(encoding="utf-8"))
    triggers = document.get("on", document.get(True)) or {}
    assert "schedule" in triggers and "workflow_dispatch" in triggers, (
        "the reopener needs a cron (an `issues` event raised by GITHUB_TOKEN starts no workflow, so "
        "an automated close can be invisible) and a manual entry")
    assert "issues" in triggers, "the immediate half: six hours of a missing surface is six hours"
    job = document["jobs"]["reopen"]
    assert job.get("timeout-minutes")
    env = {**job.get("env", {})}
    assert "GH_TOKEN" in env, "gh without GH_TOKEN exits 4 — the silent failure this repo paid for"
    text = (WORKFLOWS / "protect-pinned-issues.yml").read_text(encoding="utf-8")
    # Comments are prose, not code: the file *explains* that it has neither of these, and an
    # assertion over the raw text would fail on its own explanation (the failure mode
    # `tests/test_doctor_reach.py` hit with a string inside a comment).
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "keep_issues_open.py --apply" in code
    assert "|| true" not in code, "a run that cannot read the list must not exit 0"
    assert "continue-on-error" not in code
