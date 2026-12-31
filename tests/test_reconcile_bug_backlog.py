#!/usr/bin/env python3
"""Tests for `scripts/migrations/reconcile_bug_backlog.py` (offline, strictly read-only bug reconciliation).

The core contract is anti-false-positive: stronger closing evidence must be separated from bare
mentions, cross-repo references and squash-merge PR tails must never mark an issue fixed, protected
issues must never be auto-closable, and offline mode must perform zero subprocess calls and zero
file writes unless `--out` is explicitly requested.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts.migrations import reconcile_bug_backlog as rbb  # noqa: E402


def issue(number, *labels, title="bug title", **extra):
    row = {
        "number": number,
        "title": title,
        "labels": [{"name": name} for name in labels],
    }
    row.update(extra)
    return row


def commit(sha, subject="", body="", date="2026-12-18T00:00:00Z"):
    return {"sha": sha, "subject": subject, "body": body, "date": date}


def write_json(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def by_number(result: dict) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for bucket in ("likely_fixed", "mentioned_only", "unmatched"):
        for record in result[bucket]:
            out[record["number"]] = record
    return out


# ── evidence separation ──────────────────────────────────────────────────────────────────────

def test_strong_closing_forms_are_likely_fixed():
    rows = [
        issue(2998, "bug"),
        issue(2948, "type:bug"),
        issue(3000, "type:bug"),
        issue(3001, "bug"),
    ]
    commits = [
        commit("a" * 40, "fix: close duplicate", "Fixes #2998"),
        commit("b" * 40, "fix: repo-qualified", "Closes Ikalus1988/MisakaNet#2948"),
        commit("c" * 40, "fix: multiple", "Resolves: #3000, #3001"),
    ]
    result = rbb.reconcile(rows, commits)
    assert result["summary"]["likely_fixed"] == 4
    assert result["summary"]["mentioned_only"] == 0
    assert result["summary"]["unmatched"] == 0
    records = by_number(result)
    for number in (2998, 2948, 3000, 3001):
        assert records[number]["evidence"] == "likely_fixed"
        assert records[number]["closing_commits"]
        assert records[number]["suggested_action"] == rbb.ACTION_LIKELY_FIXED
    assert records[3000]["closing_commits"][0]["sha"] == "c" * 40
    assert records[3001]["closing_commits"][0]["sha"] == "c" * 40


def test_weak_mention_is_mentioned_only_and_never_likely_fixed():
    rows = [issue(2998, "bug")]
    commits = [
        commit("d" * 40, "docs: note", "related to #2998 in the discussion"),
        commit("e" * 40, "docs: url", "see https://github.com/Ikalus1988/MisakaNet/issues/2998"),
    ]
    result = rbb.reconcile(rows, commits)
    record = by_number(result)[2998]
    assert record["evidence"] == "mentioned_only"
    assert record["closing_commits"] == []
    assert len(record["mention_commits"]) == 2
    assert record["suggested_action"] == rbb.ACTION_MENTIONED_ONLY
    assert "do not treat as fixed" in record["suggested_action"]
    assert result["summary"]["likely_fixed"] == 0
    assert result["summary"]["mentioned_only"] == 1


def test_no_reference_is_unmatched():
    rows = [issue(3323, "type:bug")]
    result = rbb.reconcile(rows, [commit("f" * 40, "chore: unrelated", "nothing here")])
    record = by_number(result)[3323]
    assert record["evidence"] == "unmatched"
    assert record["suggested_action"] == rbb.ACTION_UNMATCHED
    assert result["summary"]["unmatched"] == 1


def test_cross_repo_and_squash_pr_tail_are_not_fixed_evidence():
    rows = [
        issue(2998, "bug"),
        issue(2948, "bug"),
        issue(3323, "type:bug"),
        issue(4000, "type:bug"),
        issue(5000, "type:bug"),
    ]
    commits = [
        commit("1" * 40, "fix: other repo", "Fixes external/repo#2998"),
        commit("2" * 40, "docs: other url", "see https://github.com/other/repo/issues/2948"),
        commit("3" * 40, "chore: bump (#3323)"),
        commit("4" * 40, "docs: own mention", "related to #4000"),
        commit("5" * 40, "docs: fragments", "abc#5000 and #5000abc"),
    ]
    result = rbb.reconcile(rows, commits)
    records = by_number(result)
    # Cross-repo references are ignored completely.
    assert records[2998]["evidence"] == "unmatched"
    assert records[2998]["mention_commits"] == []
    assert records[2948]["evidence"] == "unmatched"
    assert records[2948]["mention_commits"] == []
    # Squash-merge PR tail is stripped and cannot become likely_fixed or mentioned noise.
    assert records[3323]["evidence"] == "unmatched"
    assert records[3323]["closing_commits"] == []
    # Genuine own-repo mention still lands in mentioned_only.
    assert records[4000]["evidence"] == "mentioned_only"
    # Word fragments are not references.
    assert records[5000]["evidence"] == "unmatched"
    assert result["summary"]["likely_fixed"] == 0


def test_subject_tail_pr_number_does_not_suppress_a_real_closing_ref():
    rows = [issue(2998, "bug"), issue(9999, "bug")]
    commits = [commit("6" * 40, "fix: real fix (#9999)", "Fixes #2998")]
    result = rbb.reconcile(rows, commits)
    records = by_number(result)
    assert records[2998]["evidence"] == "likely_fixed"
    assert records[9999]["evidence"] == "unmatched"


# ── issue filtering / label compatibility ────────────────────────────────────────────────────

def test_type_bug_and_plain_bug_are_both_reconciled_and_skips_are_counted():
    rows = [
        issue(2998, "bug"),                                    # string dict labels shape
        issue(3323, "type:bug", state="open"),
        {"number": 2126, "title": "both labels", "labels": ["bug", "type:bug"]},
        issue(4000, "bounty"),                                 # non-bug
        issue(4001, "type:bug", state="closed"),               # closed
        {"number": 4002, "title": "closed uppercase",
         "labels": [{"name": "bug"}], "state": "CLOSED"},
        {"number": 4003, "title": "a PR", "labels": [{"name": "bug"}],
         "pull_request": {"url": "https://api.github.com/repos/x/y/pulls/4003"}},
        "not-a-dict",
        {"number": "abc", "title": "bad number", "labels": ["bug"]},
    ]
    result = rbb.reconcile(rows, [])
    records = by_number(result)
    assert sorted(records) == [2126, 2998, 3323]
    assert result["summary"]["bug_open"] == 3
    assert result["skipped"] == {
        "non_dict": 1,
        "pull_requests": 1,
        "invalid_number": 1,
        "closed": 2,
        "non_bug": 1,
    }
    assert records[2126]["labels"] == ["bug", "type:bug"]


def test_rest_and_gh_field_shapes_are_accepted():
    rows = [
        {"number": 1, "title": "gh shape", "labels": [{"name": "bug"}],
         "url": "https://github.com/Ikalus1988/MisakaNet/issues/1",
         "createdAt": "2026-12-01T00:00:00Z", "state": "OPEN"},
        {"number": 2, "title": "rest shape", "labels": ["type:bug"],
         "html_url": "https://github.com/Ikalus1988/MisakaNet/issues/2",
         "created_at": "2026-12-02T00:00:00Z", "state": "open"},
    ]
    result = rbb.reconcile(rows, [])
    records = by_number(result)
    assert records[1]["url"].endswith("/issues/1")
    assert records[2]["url"].endswith("/issues/2")


# ── guard labels / question family ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("label", sorted(rbb.GUARD_LABELS | rbb.QUESTION_FAMILY_LABELS))
def test_guard_and_question_labels_block_auto_close_even_when_likely_fixed(label):
    rows = [issue(77, "type:bug", label)]
    commits = [commit("7" * 40, "fix: done", "Fixes #77")]
    result = rbb.reconcile(rows, commits)
    record = by_number(result)[77]
    assert record["evidence"] == "likely_fixed"
    assert record["guarded"] is True
    assert record["protected_reason"]
    assert record["suggested_action"] == rbb.GUARDED_ACTION
    assert "DO NOT auto-close" in record["suggested_action"]
    assert result["summary"]["guarded"] == 1
    assert result["summary"]["guarded_likely_fixed"] == 1
    assert result["warnings"]


def test_guarded_sets_are_reported_separately_and_unguarded_issue_keeps_normal_action():
    rows = [
        issue(1, "type:bug", "keep"),
        issue(2, "bug", "question"),
        issue(3, "type:bug", "do-not-merge", "needs-answer"),
        issue(4, "type:bug"),
    ]
    commits = [
        commit("8" * 40, "fix: one", "Fixes #1"),
        commit("9" * 40, "fix: two", "Fixes #2"),
        commit("a" * 40, "fix: three", "Fixes #3"),
        commit("b" * 40, "fix: four", "Fixes #4"),
    ]
    result = rbb.reconcile(rows, commits)
    records = by_number(result)
    assert records[1]["guarded_labels"] == ["keep"]
    assert records[2]["question_family_labels"] == ["question"]
    assert records[3]["guarded_labels"] == ["do-not-merge"]
    assert records[3]["question_family_labels"] == ["needs-answer"]
    assert records[4]["guarded"] is False
    assert records[4]["protected_reason"] is None
    assert records[4]["suggested_action"] == rbb.ACTION_LIKELY_FIXED
    assert result["summary"]["guarded"] == 3
    assert result["summary"]["guarded_likely_fixed"] == 3


# ── CLI offline / zero writes / fallbacks ────────────────────────────────────────────────────

def _offline_inputs(tmp_path):
    issues = write_json(tmp_path / "issues.json", [
        issue(2998, "bug"),
        issue(3323, "type:bug"),
    ])
    log = write_json(tmp_path / "commits.json", [
        commit("a" * 40, "fix: done", "Fixes #2998"),
        commit("b" * 40, "docs: note", "related to #3323"),
    ])
    return issues, log


def test_offline_cli_makes_zero_subprocess_calls_and_writes_no_files(tmp_path, monkeypatch, capsys):
    issues, log = _offline_inputs(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())
    calls = []

    def boom(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("offline mode must not invoke subprocess.run")

    monkeypatch.setattr(rbb.subprocess, "run", boom)
    writes = []
    original_write_text = Path.write_text

    def spy_write_text(self, *args, **kwargs):
        writes.append(self)
        return original_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", spy_write_text)

    code = rbb.main(["--issues", str(issues), "--git-log", str(log), "--json", "--dry-run"])
    assert code == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["read_only"] is True and payload["mode"] == "dry-run"
    assert payload["summary"]["likely_fixed"] == 1
    assert payload["summary"]["mentioned_only"] == 1
    assert calls == []
    assert writes == []
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_live_fallbacks_are_read_only_and_only_called_when_file_absent(tmp_path, monkeypatch, capsys):
    import subprocess

    issues, log = _offline_inputs(tmp_path)
    commands: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        commands.append(list(cmd))
        if cmd[0] == "gh":
            return subprocess.CompletedProcess(cmd, 0, json.dumps([issue(2998, "bug")]), "")
        if cmd[0] == "git":
            text = "a" * 40 + "\x1f2026-12-18T00:00:00Z\x1fFixes #2998\x1f\x1e"
            return subprocess.CompletedProcess(cmd, 0, text, "")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(rbb.subprocess, "run", fake_run)

    # Both files supplied: no calls at all.
    assert rbb.main(["--issues", str(issues), "--git-log", str(log), "--json"]) == 0
    capsys.readouterr()
    assert commands == []

    # Only --issues supplied: git log fallback runs, never gh.
    assert rbb.main(["--issues", str(issues), "--json"]) == 0
    capsys.readouterr()
    assert [cmd[0] for cmd in commands] == ["git"]
    git_cmd = commands[-1]
    assert "log" in git_cmd and "--no-merges" in git_cmd
    assert "origin/main" in git_cmd and "-n" in git_cmd and "2000" in git_cmd
    assert not any(word in " ".join(git_cmd).lower() for word in (" push", " reset", " gc", " reflog"))

    # Only --git-log supplied: gh issue list fallback runs read-only, never git.
    commands.clear()
    assert rbb.main(["--git-log", str(log), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["bug_open"] == 1
    assert [cmd[0] for cmd in commands] == ["gh"]
    gh_cmd = commands[-1]
    assert "issue" in gh_cmd and "list" in gh_cmd and "--state" in gh_cmd and "open" in gh_cmd
    assert rbb.REPO_SLUG in gh_cmd
    joined = " ".join(gh_cmd).lower()
    assert " close" not in joined and " edit" not in joined and " comment" not in joined


def test_out_writes_only_explicit_destination_and_default_is_stdout(tmp_path, capsys):
    issues, log = _offline_inputs(tmp_path)
    out_path = tmp_path / "nested" / "report.md"
    assert rbb.main(["--issues", str(issues), "--git-log", str(log),
                     "--out", str(out_path)]) == 0
    assert capsys.readouterr().out == ""
    text = out_path.read_text(encoding="utf-8")
    assert "# MisakaNet bug backlog reconciliation" in text
    assert "likely_fixed" in text and "mentioned_only" in text

    json_out = tmp_path / "nested" / "report.json"
    assert rbb.main(["--issues", str(issues), "--git-log", str(log),
                     "--json", "--out", str(json_out)]) == 0
    assert capsys.readouterr().out == ""
    assert json.loads(json_out.read_text(encoding="utf-8"))["summary"]["likely_fixed"] == 1


def test_jsonl_issues_and_delimited_git_log_input_shapes(tmp_path, capsys):
    issue_jsonl = tmp_path / "issues.jsonl"
    issue_jsonl.write_text(
        "\n".join([
            json.dumps({"number": 2998, "title": "plain bug", "labels": ["bug"],
                        "html_url": "https://github.com/Ikalus1988/MisakaNet/issues/2998"}),
            '"non-dict row is skipped"',
            json.dumps(issue(3323, "type:bug")),
        ]) + "\n",
        encoding="utf-8",
    )
    git_log = tmp_path / "gitlog.txt"
    git_log.write_text(
        "a" * 40 + "\x1f2026-12-18T01:00:00Z\x1f"
        "fix: close 2998\x1fFixes #2998\x1e\n"
        + "b" * 40 + "\x1f2026-12-18T02:00:00Z\x1f"
        "docs: mention 3323\x1frelated to #3323\x1e\n",
        encoding="utf-8",
    )
    code = rbb.main(["--issues", str(issue_jsonl), "--git-log", str(git_log), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    records = by_number(payload)
    assert sorted(records) == [2998, 3323]
    assert records[2998]["evidence"] == "likely_fixed"
    assert records[2998]["url"].endswith("/issues/2998")
    assert records[3323]["evidence"] == "mentioned_only"
    assert payload["skipped"]["non_dict"] == 1
    assert payload["commits_examined"] == 2


# ── bad input / exit codes / determinism / static guard ─────────────────────────────────────

def test_bad_inputs_exit_2(tmp_path, capsys):
    good_issues, good_log = _offline_inputs(tmp_path)

    # Missing issues file.
    assert rbb.main(["--issues", str(tmp_path / "absent.json"),
                     "--git-log", str(good_log)]) == 2
    assert "error:" in capsys.readouterr().err

    # Empty issues file is not an empty backlog.
    empty = tmp_path / "empty.json"
    empty.write_text("", encoding="utf-8")
    assert rbb.main(["--issues", str(empty), "--git-log", str(good_log)]) == 2
    capsys.readouterr()

    # Malformed JSON.
    broken = tmp_path / "broken.json"
    broken.write_text('[{"number": 1,', encoding="utf-8")
    assert rbb.main(["--issues", str(broken), "--git-log", str(good_log)]) == 2
    capsys.readouterr()

    # Non-list top-level JSON.
    non_list = write_json(tmp_path / "nonlist.json", {"issues": []})
    assert rbb.main(["--issues", str(non_list), "--git-log", str(good_log)]) == 2
    capsys.readouterr()

    # Malformed JSONL line.
    bad_jsonl = tmp_path / "bad.jsonl"
    bad_jsonl.write_text(
        json.dumps(issue(1, "bug")) + "\n{not json}\n", encoding="utf-8"
    )
    assert rbb.main(["--issues", str(bad_jsonl), "--git-log", str(good_log)]) == 2
    capsys.readouterr()

    # Missing git-log file.
    assert rbb.main(["--issues", str(good_issues),
                     "--git-log", str(tmp_path / "absent-log.txt")]) == 2
    capsys.readouterr()

    # Malformed delimited log.
    bad_log = tmp_path / "badlog.txt"
    bad_log.write_text("not a delimited git log", encoding="utf-8")
    assert rbb.main(["--issues", str(good_issues), "--git-log", str(bad_log)]) == 2
    capsys.readouterr()

    # Non-object commit record.
    bad_commits = write_json(tmp_path / "bad_commits.json", [123])
    assert rbb.main(["--issues", str(good_issues), "--git-log", str(bad_commits)]) == 2
    capsys.readouterr()


def test_empty_json_list_is_valid_and_exits_0(tmp_path, capsys):
    issues = write_json(tmp_path / "issues.json", [])
    log = write_json(tmp_path / "log.json", [])
    assert rbb.main(["--issues", str(issues), "--git-log", str(log), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["bug_open"] == 0
    assert payload["likely_fixed"] == []
    assert payload["mentioned_only"] == []
    assert payload["unmatched"] == []


def test_json_output_is_byte_identical_and_order_independent(tmp_path, capsys):
    issues, log = _offline_inputs(tmp_path)
    args = ["--issues", str(issues), "--git-log", str(log), "--json"]
    assert rbb.main(args) == 0
    first = capsys.readouterr().out
    assert rbb.main(args) == 0
    second = capsys.readouterr().out
    assert first.encode("utf-8") == second.encode("utf-8")

    # Reordering raw rows/commits must not change the canonical report.
    reordered_issues = write_json(tmp_path / "issues_rev.json", list(reversed(
        json.loads(issues.read_text(encoding="utf-8"))
    )))
    reordered_log = write_json(tmp_path / "log_rev.json", list(reversed(
        json.loads(log.read_text(encoding="utf-8"))
    )))
    assert rbb.main(["--issues", str(reordered_issues), "--git-log", str(reordered_log),
                     "--json"]) == 0
    third = capsys.readouterr().out
    assert first.encode("utf-8") == third.encode("utf-8")


def test_source_has_no_write_surface_or_apply_flag():
    source = (REPO / "scripts" / "migrations" / "reconcile_bug_backlog.py").read_text(encoding="utf-8").lower()
    for forbidden in ("--apply", "issue close", "issue edit", "issue comment",
                      "gh issue close", "gh issue edit", "gh issue comment"):
        assert forbidden not in source, f"read-only script contains forbidden text: {forbidden}"
