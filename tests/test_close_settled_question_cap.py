#!/usr/bin/env python3
"""Capacity gate for closing `question`-labelled intakes (750 / 800 pagination redline).

`workers/register-proxy-sw.js` paginates closed `question` issues in
`QUESTION_BOARD_CLOSED_QUESTION_PAGES = 8` pages of 100. Crossing 800 degrades `/question-board`,
so `close_settled_intakes.py` may only spend the remaining headroom below the safety cap (750).
These tests pin both directions:

* 5 closable `question` rows + 3 non-`question` `auto-rejected` rows at closed=748 / cap=750 close
  at most the 2 `question` rows that fit, defer the other 3 to `deferred_for_question_cap`, and
  still close all 3 non-`question` rows;
* at closed=750 (or above) zero `question` rows close, while non-`question` cleanup is untouched;
* `--apply` never sends `gh api PATCH` for a deferred `question` issue, and an omitted count in
  live mode is read read-only (or fails closed when unreadable) instead of being assumed zero.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import close_settled_intakes as csi  # noqa: E402


def issue(number, *labels, title="t"):
    return {"number": number, "title": title, "body": "",
            "labels": [{"name": name} for name in labels]}


def offline_rows():
    questions = [issue(number, "question", "auto-rejected",
                       title=f"[Question] how do I X ({number})")
                 for number in range(101, 106)]
    non_questions = [issue(number, "auto-rejected", title=f"[Intake] settled ({number})")
                     for number in range(201, 204)]
    return questions + non_questions


def _write(tmp_path, rows):
    path = tmp_path / "rows.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def _closed_numbers(payload):
    return sorted(row["number"] for rows in payload["close"].values() for row in rows)


class Proc:
    def __init__(self, returncode=0, stdout="[]", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


# ── offline CLI: headroom spends on `question` rows only ────────────────────────────────────────

def test_offline_748_of_750_closes_two_questions_and_defers_three(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(csi, "_gh", lambda *a: pytest.fail("offline run must not call gh"))
    path = _write(tmp_path, offline_rows())
    assert csi.main(["--jsonl", str(path), "--json", "--closed-question-count", "748"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert _closed_numbers(payload) == [101, 102, 201, 202, 203]
    assert [row["number"] for row in payload["deferred_for_question_cap"]] == [103, 104, 105]
    assert payload["total"] == 5, "2 question closures + 3 non-question closures"
    assert payload["closed_question_count"] == 748
    assert payload["closed_question_cap"] == 750
    assert payload["question_headroom"] == 2


@pytest.mark.parametrize("closed", [750, 800])
def test_at_or_above_cap_closes_zero_questions_but_all_non_questions(tmp_path, capsys, closed):
    path = _write(tmp_path, offline_rows())
    assert csi.main(["--jsonl", str(path), "--json", "--closed-question-count", str(closed)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert _closed_numbers(payload) == [201, 202, 203]
    assert [row["number"] for row in payload["deferred_for_question_cap"]] == [101, 102, 103, 104, 105]
    assert payload["total"] == 3
    assert payload["question_headroom"] == 0


def test_custom_cap_changes_headroom(tmp_path, capsys):
    path = _write(tmp_path, offline_rows())
    assert csi.main(["--jsonl", str(path), "--json", "--closed-question-count", "748",
                     "--closed-question-cap", "749"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert _closed_numbers(payload) == [101, 201, 202, 203]
    assert payload["question_headroom"] == 1
    assert [row["number"] for row in payload["deferred_for_question_cap"]] == [102, 103, 104, 105]


def test_offline_text_plan_prints_warning_and_names_deferred(tmp_path, capsys):
    path = _write(tmp_path, offline_rows())
    assert csi.main(["--jsonl", str(path), "--closed-question-count", "749"]) == 0
    out = capsys.readouterr().out
    assert "告警" in out and "deferred_for_question_cap" in out
    assert "余量 1" in out
    for number in (102, 103, 104, 105):
        assert f"#{number}" in out, "rows over headroom are named, not just counted"
    assert "#101" in out, "the single row that fits is still planned"


def test_offline_without_injected_count_fails_closed_and_calls_no_gh(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(csi, "_gh", lambda *a: pytest.fail("offline run must not call gh"))
    path = _write(tmp_path, offline_rows())
    assert csi.main(["--jsonl", str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert _closed_numbers(payload) == [201, 202, 203]
    assert payload["closed_question_count"] is None
    assert payload["question_headroom"] == 0
    assert [row["number"] for row in payload["deferred_for_question_cap"]] == [101, 102, 103, 104, 105]


# ── `--apply`: deferred rows never reach gh api PATCH ───────────────────────────────────────────

def test_apply_at_cap_never_patches_question_issues(monkeypatch, capsys):
    calls: list[tuple] = []
    monkeypatch.setattr(csi, "fetch_open", lambda: offline_rows())
    monkeypatch.setattr(csi, "_gh", lambda *a: calls.append(a) or Proc())
    assert csi.main(["--apply", "--closed-question-count", "750"]) == 0
    capsys.readouterr()
    patches = [args for args in calls if "-X" in args and "PATCH" in args]
    patched_numbers = sorted(int(next(a for a in args if "/issues/" in a).rsplit("/", 1)[-1])
                             for args in patches)
    assert patched_numbers == [201, 202, 203]
    for number in range(101, 106):
        assert all(f"/issues/{number}" not in " ".join(args) for args in calls), (
            f"deferred question #{number} must not receive any comment or close call")


def test_apply_with_two_headroom_patches_exactly_two_questions(monkeypatch, capsys):
    calls: list[tuple] = []
    monkeypatch.setattr(csi, "fetch_open", lambda: offline_rows())
    monkeypatch.setattr(csi, "_gh", lambda *a: calls.append(a) or Proc())
    assert csi.main(["--apply", "--closed-question-count", "748"]) == 0
    capsys.readouterr()
    patches = [args for args in calls if "-X" in args and "PATCH" in args]
    patched_numbers = sorted(int(next(a for a in args if "/issues/" in a).rsplit("/", 1)[-1])
                             for args in patches)
    assert patched_numbers == [101, 102, 201, 202, 203]
    for number in (103, 104, 105):
        assert all(f"/issues/{number}" not in " ".join(args) for args in calls)


# ── live mode: omitted count is read read-only, never assumed zero ──────────────────────────────

def test_live_mode_reads_count_when_flag_is_omitted(monkeypatch, capsys):
    monkeypatch.setattr(csi, "fetch_open", lambda: offline_rows())
    monkeypatch.setattr(csi, "fetch_closed_question_count", lambda: 749)
    assert csi.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert _closed_numbers(payload) == [101, 201, 202, 203]
    assert [row["number"] for row in payload["deferred_for_question_cap"]] == [102, 103, 104, 105]


def test_live_mode_unreadable_count_fails_closed_but_keeps_non_questions(monkeypatch, capsys):
    monkeypatch.setattr(csi, "fetch_open", lambda: offline_rows())
    monkeypatch.setattr(csi, "fetch_closed_question_count", lambda: None)
    assert csi.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert _closed_numbers(payload) == [201, 202, 203]
    assert payload["closed_question_count"] is None
    assert payload["question_headroom"] == 0
    assert len(payload["deferred_for_question_cap"]) == 5


def test_fetch_closed_question_count_reads_read_only_and_treats_failures_as_unknown(monkeypatch):
    seen: list[tuple] = []

    def ok(*args):
        seen.append(args)
        return Proc(stdout=json.dumps([{"number": 1}, {"number": 2}, {"number": 3}]))

    monkeypatch.setattr(csi, "_gh", ok)
    assert csi.fetch_closed_question_count() == 3
    assert seen and seen[0][0] == "issue" and "list" in seen[0]
    assert "--state" in seen[0] and "closed" in seen[0]
    assert "--label" in seen[0] and "question" in seen[0]
    assert all("PATCH" not in arg and "-X" not in arg for arg in seen[0])

    monkeypatch.setattr(csi, "_gh", lambda *a: Proc(returncode=1, stderr="403"))
    assert csi.fetch_closed_question_count() is None
    monkeypatch.setattr(csi, "_gh", lambda *a: Proc(stdout="not json"))
    assert csi.fetch_closed_question_count() is None
    monkeypatch.setattr(csi, "_gh", lambda *a: Proc(stdout='{"not": "a list"}'))
    assert csi.fetch_closed_question_count() is None


# ── contract and alignment ─────────────────────────────────────────────────────────────────────

def test_default_cap_is_750_and_matches_worker_pagination_redline():
    worker = (REPO / "workers" / "register-proxy-sw.js").read_text(encoding="utf-8")
    match = re.search(r"QUESTION_BOARD_CLOSED_QUESTION_PAGES\s*=\s*(\d+)", worker)
    assert match, "Worker closed-question pagination constant disappeared"
    assert csi.QUESTION_BOARD_CLOSED_QUESTION_PAGES == int(match.group(1))
    assert csi.CLOSED_QUESTION_HARD_LIMIT == csi.QUESTION_BOARD_CLOSED_QUESTION_PAGES * 100
    assert csi.DEFAULT_CLOSED_QUESTION_CAP == 750
    assert csi.DEFAULT_CLOSED_QUESTION_CAP < csi.CLOSED_QUESTION_HARD_LIMIT


@pytest.mark.parametrize("flag", ["--closed-question-count", "--closed-question-cap"])
def test_negative_capacity_flags_are_rejected(flag):
    with pytest.raises(SystemExit):
        csi.main([flag, "-1"])


def test_help_lists_both_capacity_flags(capsys):
    with pytest.raises(SystemExit) as exc:
        csi.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--closed-question-count" in out
    assert "--closed-question-cap" in out
    assert "750" in out
