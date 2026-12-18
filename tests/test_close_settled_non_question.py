#!/usr/bin/env python3
"""`--non-question-only` and UTF-8 output for `close_settled_intakes.py`.

The 2026-12-18 D7 Batch 1 cleanup needs a strict opt-in that keeps every question-family issue out
of a non-question closure batch — including `type:question` / `needs-answer` rows that do not carry
the literal `question` label and unlabelled `[Question]` stale posts. These tests pin both
directions:

* without `--non-question-only`, the existing plan is unchanged (regression guard);
* with it, `close` holds only pure non-question rows, `skipped_question_family` holds the rest in
  ascending issue-number order, `total` matches, and `--apply` never touches a question-family issue;
* `main()` reconfigures stdout/stderr through `force_utf8_streams()` so a GBK console can print
  Chinese/emoji JSON without `UnicodeEncodeError`;
* offline `--jsonl` runs spawn zero `gh` subprocesses.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import close_settled_intakes as csi  # noqa: E402

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def issue(number, *labels, days_ago=10, title="[Intake] settled"):
    when = (datetime.now(UTC) - timedelta(days=days_ago)).isoformat().replace("+00:00", "Z")
    return {"number": number, "title": title, "body": "", "created_at": when,
            "labels": [{"name": name} for name in labels]}


def fixed_issue(number, *labels, days_ago=10, title="[Intake] settled"):
    when = (NOW - timedelta(days=days_ago)).isoformat().replace("+00:00", "Z")
    return {"number": number, "title": title, "body": "", "created_at": when,
            "labels": [{"name": name} for name in labels]}


def fixture_rows():
    """Four required families plus a literal `question` row, with deliberate ordering."""
    return [
        issue(201, "auto-rejected", title="[Intake] pure non-question ✅ 中文"),
        issue(202, "auto-rejected", "type:question", title="only type:question"),
        issue(203, "auto-rejected", "needs-answer", title="needs-answer only"),
        issue(205, "question", "auto-rejected", title="[Question] literal question label"),
        issue(204, days_ago=45, title="[Question] old unlabelled stale post"),
    ]


def _write(tmp_path, rows):
    path = tmp_path / "rows.json"
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return path


def _closed_numbers(payload):
    return sorted(row["number"] for rows in payload["close"].values() for row in rows)


class Proc:
    def __init__(self, returncode=0, stdout="[]", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


# ── default behavior is unchanged ───────────────────────────────────────────────────────────────

def test_default_without_flag_keeps_existing_behavior(tmp_path, capsys):
    path = _write(tmp_path, fixture_rows())
    assert csi.main(["--jsonl", str(path), "--json", "--closed-question-count", "0"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert "skipped_question_family" not in payload
    assert _closed_numbers(payload) == [201, 202, 203, 205]
    assert [row["number"] for row in payload["unreadable"]] == [204]
    assert payload["total"] == 4


# ── opt-in filter: pure function and CLI end to end ─────────────────────────────────────────────

def test_filter_question_family_is_pure_and_covers_stale_rule():
    rows = [
        fixed_issue(1, "auto-rejected", title="[Intake] pure"),
        fixed_issue(2, "auto-rejected", "type:question"),
        fixed_issue(3, "auto-rejected", "needs-answer"),
        fixed_issue(4, "question", "auto-rejected"),
        fixed_issue(5, days_ago=45, title="[Question] old unlabelled"),
    ]
    original = csi.plan(rows, now=NOW)
    filtered = csi.filter_question_family(original)

    assert [r["number"] for r in filtered["close"]["auto-rejected"]] == [1]
    assert [r["number"] for r in filtered["skipped_question_family"]] == [2, 3, 4, 5]
    assert filtered["total"] == 1
    # The input result must not be mutated by the pure filter.
    assert "skipped_question_family" not in original
    assert original["total"] == 5


def test_non_question_only_json_reports_counts_and_filters_every_family(tmp_path, capsys):
    path = _write(tmp_path, fixture_rows())
    assert csi.main(["--jsonl", str(path), "--json", "--non-question-only"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert _closed_numbers(payload) == [201]
    assert [row["number"] for row in payload["skipped_question_family"]] == [202, 203, 204, 205]
    assert payload["total"] == 1
    assert all("204" not in str(row["number"]) for rows in payload["close"].values() for row in rows)
    assert "unreadable" not in payload, "the stale question was filtered before thread verification"
    assert {name for name in payload["close"]} == {"auto-rejected"}


def test_non_question_only_text_plan_reports_skipped_count_and_numbers(tmp_path, capsys):
    path = _write(tmp_path, fixture_rows())
    assert csi.main(["--jsonl", str(path), "--non-question-only"]) == 0
    out = capsys.readouterr().out
    assert "would close     : 1" in out
    assert "skipped_question_family" in out and "(4)" in out
    for number in (202, 203, 204, 205):
        assert f"#{number}" in out
    assert "#201" in out


def test_offline_non_question_only_spawns_zero_gh_subprocesses(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(csi.subprocess, "run",
                        lambda *a, **k: pytest.fail("offline --jsonl must spawn no subprocess"))
    monkeypatch.setattr(csi, "fetch_closed_question_count",
                        lambda: pytest.fail("filtered plan has no question rows; API must be skipped"))
    path = _write(tmp_path, fixture_rows())
    assert csi.main(["--jsonl", str(path), "--json", "--non-question-only"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total"] == 1


def test_apply_never_touches_question_family_issues(monkeypatch, capsys):
    calls: list[tuple] = []

    def fake_gh(*args):
        calls.append(args)
        return Proc(stdout="[]")

    monkeypatch.setattr(csi, "fetch_open", fixture_rows)
    monkeypatch.setattr(csi, "_gh", fake_gh)
    monkeypatch.setattr(csi, "fetch_closed_question_count",
                        lambda: pytest.fail("non-question batch must not read closed question count"))
    assert csi.main(["--apply", "--non-question-only"]) == 0
    capsys.readouterr()

    patches = [args for args in calls if "-X" in args and "PATCH" in args]
    patched_numbers = sorted(int(next(a for a in args if "/issues/" in a).rsplit("/", 1)[-1])
                             for args in patches)
    assert patched_numbers == [201]
    for number in (202, 203, 204, 205):
        assert all(f"/issues/{number}" not in " ".join(args) for args in calls), (
            f"question-family issue #{number} must receive no comment or close call")


# ── UTF-8 console safety ────────────────────────────────────────────────────────────────────────

def test_main_calls_force_utf8_streams(monkeypatch, capsys):
    called = []
    monkeypatch.setattr(csi, "force_utf8_streams", lambda: called.append(True))
    # --help exits before reading input, so it proves the call site without touching filesystem.
    with pytest.raises(SystemExit) as exc:
        csi.main(["--help"])
    assert exc.value.code == 0
    assert called == [True]


def test_main_prints_emoji_json_on_a_gbk_console(tmp_path):
    """A real non-UTF-8 stdout must not die printing Chinese/emoji `--json` output."""
    rows = [issue(301, "auto-rejected", title="✅ 中文标题与 emoji 🚀")]
    path = _write(tmp_path, rows)
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "gbk"
    env["PYTHONUTF8"] = "0"
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "close_settled_intakes.py"),
         "--jsonl", str(path), "--json", "--non-question-only"],
        cwd=REPO, env=env, capture_output=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")[-600:]
    out = proc.stdout.decode("utf-8")
    payload = json.loads(out)
    assert payload["close"]["auto-rejected"][0]["number"] == 301
    assert "✅" in out and "🚀" in out


def test_help_lists_non_question_only_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        csi.main(["--help"])
    assert exc.value.code == 0
    assert "--non-question-only" in capsys.readouterr().out
