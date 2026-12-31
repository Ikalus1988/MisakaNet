#!/usr/bin/env python3
"""Tests for `scripts/benchmarks/backlog_triage_report.py` — offline, read-only backlog triage report.

The report's job is to make the 2026-12-18 cleanup plan executable without touching GitHub:
classify the five priority label dimensions, keep question-family issues out of direct-close
lists, count the closed-question headroom against the Worker's 800-page redline, and stay
deterministic/offline when given a local JSON export.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts.benchmarks import backlog_triage_report as btr  # noqa: E402  (需要先插入仓库根目录)


def issue(number, *labels, title="t", **extra):
    row = {
        "number": number,
        "title": title,
        "labels": [{"name": name} for name in labels],
    }
    row.update(extra)
    return row


def _write(tmp_path, rows, name="issues.json"):
    path = tmp_path / name
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


# ── classification rules ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("category", btr.CATEGORY_LABELS)
def test_each_priority_label_is_classified_into_its_cleanup_lane(category):
    result = btr.analyze([issue(1, category)])
    assert result["category_label_counts"][category] == 1
    assert result["primary_category_counts"][category] == 1
    assert [r["number"] for r in result["cleanup"][category]] == [1]
    assert result["cleanup_total"] == 1
    assert result["cleanup"][category][0]["suggested_action"] == btr.ACTION_TEXT[category]


def test_all_five_dimensions_are_counted_and_ordered_deterministically():
    rows = [issue(5, "type:bug"), issue(1, "auto-rejected"), issue(3, "bounty"),
            issue(2, "ready"), issue(4, "needs-ac")]
    result = btr.analyze(rows)
    assert result["category_label_counts"] == {
        "auto-rejected": 1, "ready": 1, "needs-ac": 1, "bounty": 1, "type:bug": 1,
    }
    assert [r["number"] for r in result["issues"]] == [1, 2, 3, 4, 5]
    assert result["cleanup_total"] == 5
    assert result["cleanup_label_totals"] == {
        "auto-rejected": 1, "ready": 1, "needs-ac": 1, "bounty": 1, "type:bug": 1,
    }


def test_label_combinations_keep_all_dimensions_but_pick_one_primary_lane():
    rows = [
        issue(10, "auto-rejected", "type:bug"),
        issue(11, "ready", "bounty"),
        issue(12, "needs-ac", "type:bug"),
    ]
    result = btr.analyze(rows)
    by_number = {r["number"]: r for r in result["issues"]}
    assert by_number[10]["primary_category"] == "auto-rejected"
    assert by_number[10]["categories"] == ["auto-rejected", "type:bug"]
    assert by_number[11]["primary_category"] == "ready"
    assert by_number[11]["categories"] == ["ready", "bounty"]
    assert by_number[12]["primary_category"] == "needs-ac"
    assert by_number[12]["categories"] == ["needs-ac", "type:bug"]
    # Non-exclusive label counts vs one exclusive primary lane per issue.
    assert result["category_label_counts"]["type:bug"] == 2
    assert result["primary_category_counts"]["type:bug"] == 0
    assert result["cleanup_total"] == 3
    assert [r["number"] for r in result["cleanup"]["type:bug"]] == [10, 12]
    assert result["cleanup"]["auto-rejected"][0]["suggested_action"] == \
        btr.ACTION_TEXT["auto-rejected"]
    assert result["cleanup_by_primary"]["type:bug"] == []


def test_missing_or_odd_labels_are_tolerated_and_never_crash():
    rows = [
        {"number": 1, "title": "no labels"},
        {"number": 2, "title": "none labels", "labels": None},
        {"number": 3, "title": "string labels", "labels": ["ready", "type:bug"]},
        {"number": 4, "title": "mixed labels",
         "labels": [{"name": "bounty"}, "type:bug", None, {}]},
    ]
    result = btr.analyze(rows)
    by_number = {r["number"]: r for r in result["issues"]}
    assert by_number[1]["labels"] == [] and by_number[1]["primary_category"] == "other"
    assert by_number[2]["labels"] == [] and by_number[2]["primary_category"] == "other"
    assert by_number[3]["labels"] == ["ready", "type:bug"]
    assert by_number[4]["labels"] == ["bounty", "type:bug"]
    assert result["examined"] == 4


# ── boundaries ────────────────────────────────────────────────────────────────────────────────

def test_empty_list_is_a_valid_empty_report():
    result = btr.analyze([])
    assert result["examined"] == 0
    assert result["cleanup_total"] == 0
    assert result["question_protection"]["question_label_count"] == 0
    assert result["question_protection"]["status"] == "unknown"
    text = btr.format_markdown(result)
    assert "open issues examined: **0**" in text
    assert "UNKNOWN" in text


def test_non_dict_and_invalid_and_pr_rows_are_skipped_and_counted():
    rows = [
        None,
        "not-a-dict",
        123,
        {"title": "no number"},
        {"number": "abc", "title": "bad number"},
        {"number": 7, "title": "a PR", "labels": [{"name": "auto-rejected"}],
         "pull_request": {"url": "x"}},
        issue(8, "auto-rejected"),
    ]
    result = btr.analyze(rows)
    assert result["examined"] == 1
    assert result["skipped"] == {"pull_requests": 1, "non_dict": 3, "invalid": 2}
    assert [r["number"] for r in result["cleanup"]["auto-rejected"]] == [8]
    assert any("跳过" in warning for warning in result["warnings"])


def test_string_number_is_accepted():
    result = btr.analyze([{"number": "42", "title": "x", "labels": [{"name": "ready"}]}])
    assert [r["number"] for r in result["issues"]] == [42]


# ── question protection ───────────────────────────────────────────────────────────────────────

def test_question_label_is_explicitly_counted_and_never_mixed_into_cleanup():
    rows = [
        issue(20, "question", "needs-answer", "auto-rejected"),
        issue(21, "question", "ready"),
        issue(22, "type:question", "auto-rejected"),
        issue(23, "needs-answer"),
        issue(24, "auto-rejected"),
    ]
    result = btr.analyze(rows)
    prot = result["question_protection"]
    assert prot["question_label_count"] == 2
    assert prot["type_question_label_count"] == 1
    assert prot["needs_answer_label_count"] == 2
    assert prot["question_family_count"] == 4
    assert prot["protected_without_question_label_count"] == 2
    assert [r["number"] for r in result["question_protected"]] == [20, 21, 22, 23]
    assert [r["number"] for r in result["cleanup"]["auto-rejected"]] == [24]
    assert [r["number"] for r in result["cleanup"]["ready"]] == []
    assert all(r["protected"] and r["primary_category"] == "question"
               for r in result["question_protected"])
    # Label counts still expose the underlying labels for transparency.
    assert result["category_label_counts"]["auto-rejected"] == 3
    assert result["primary_category_counts"]["auto-rejected"] == 1


def test_question_protection_headroom_and_status_thresholds():
    rows = [issue(1, "question"), issue(2, "question"), issue(3, "ready")]
    ok = btr.analyze(rows, closed_question_count=438)["question_protection"]
    assert ok["hard_limit"] == 800 and ok["safe_threshold"] == 750
    assert ok["hard_headroom"] == 362 and ok["safe_headroom"] == 312
    assert ok["status"] == "ok"
    assert ok["projected_closed_question_count"] == 440
    assert ok["projected_status"] == "ok"

    warning = btr.analyze(rows, closed_question_count=750)["question_protection"]
    assert warning["status"] == "warning"
    assert warning["safe_headroom"] == 0

    blocked = btr.analyze(rows, closed_question_count=800)["question_protection"]
    assert blocked["status"] == "blocked"
    assert blocked["hard_headroom"] == 0

    unknown = btr.analyze(rows, closed_question_count=None)
    assert unknown["question_protection"]["status"] == "unknown"
    assert unknown["question_protection"]["hard_headroom"] is None
    assert any("已关闭 question 计数" in w for w in unknown["warnings"])


def test_question_projection_warns_before_the_hard_limit_is_reached():
    rows = [issue(i, "question") for i in range(1, 101)]
    result = btr.analyze(rows, closed_question_count=700)
    assert result["question_protection"]["status"] == "ok"
    assert result["question_protection"]["projected_closed_question_count"] == 800
    assert result["question_protection"]["projected_status"] == "blocked"
    assert any("预计已关闭 800" in w for w in result["warnings"])


def test_closed_question_count_rejects_negative_or_non_int():
    with pytest.raises(ValueError):
        btr.analyze([], closed_question_count=-1)
    with pytest.raises(ValueError):
        btr.analyze([], closed_question_count=True)
    with pytest.raises(ValueError):
        btr.analyze([], closed_question_count="438")


def test_guard_labels_are_reported_without_hiding_the_batch_lane():
    result = btr.analyze([issue(30, "ready", "keep"), issue(31, "decision", "bounty")])
    by_number = {r["number"]: r for r in result["issues"]}
    assert by_number[30]["guards"] == ["keep"]
    assert "GUARDED" in by_number[30]["suggested_action"]
    assert by_number[31]["guards"] == ["decision"]
    assert [r["number"] for r in result["cleanup"]["ready"]] == [30]
    assert [r["number"] for r in result["cleanup"]["bounty"]] == [31]


def test_hard_limit_matches_worker_closed_question_pages_constant():
    worker = (REPO / "workers" / "register-proxy-sw.js").read_text(encoding="utf-8")
    match = re.search(r"QUESTION_BOARD_CLOSED_QUESTION_PAGES\s*=\s*(\d+)", worker)
    assert match, "worker constant not found"
    assert btr.QUESTION_BOARD_CLOSED_QUESTION_PAGES == int(match.group(1))
    assert btr.CLOSED_QUESTION_HARD_LIMIT == int(match.group(1)) * 100 == 800


# ── determinism / output ─────────────────────────────────────────────────────────────────────

def test_output_is_deterministic_across_input_order():
    rows = [
        issue(9, "bounty", "ready", title="z"),
        issue(2, "question", "needs-answer"),
        issue(5, "type:bug"),
        issue(1, "auto-rejected", "type:bug"),
    ]
    first = btr.build_report(rows, closed_question_count=438)
    second = btr.build_report(list(reversed(rows)), closed_question_count=438)
    assert first == second
    assert json.dumps(first, ensure_ascii=False, sort_keys=True) == \
        json.dumps(second, ensure_ascii=False, sort_keys=True)
    assert btr.format_markdown(first) == btr.format_markdown(second)


def test_markdown_separates_cleanup_and_question_protected_sections():
    rows = [issue(1, "auto-rejected", title="cleanup-me"),
            issue(2, "question", "auto-rejected", title="protected-me")]
    result = btr.build_report(rows, closed_question_count=438)
    text = btr.format_markdown(result)
    assert "## Question protection (closed-question 800 pagination redline)" in text
    assert "open `question` label: **1**" in text
    assert "closed `question` count: **438**" in text
    assert "headroom to hard limit (800 - closed): 362" in text
    assert "headroom to safe threshold (750 - closed): 312" in text
    assert "dry-run / read-only" in text
    cleanup_section = text.split("## Question-protected list")[0]
    protected_section = text.split("## Question-protected list")[1].split("## Other")[0]
    assert "#1 " in cleanup_section and "cleanup-me" in cleanup_section
    assert "#2 " not in cleanup_section
    assert "#2 " in protected_section and "protected-me" in protected_section


# ── CLI contract: dry-run, offline, no writes ────────────────────────────────────────────────

def test_offline_cli_dry_run_makes_no_gh_calls_at_all(tmp_path, capsys, monkeypatch):
    calls = []
    monkeypatch.setattr(btr, "_gh", lambda *a: calls.append(a) or pytest.fail("gh called"))
    path = _write(tmp_path, [issue(50, "auto-rejected"), issue(51, "question")])
    code = btr.main(["--dry-run", "--input", str(path), "--closed-question-count", "438"])
    assert code == 0
    out = capsys.readouterr().out
    assert "dry-run / read-only" in out
    assert calls == [], "offline --input mode must make zero gh calls (read or write)"


def test_live_mode_uses_read_only_gh_calls_only(capsys, monkeypatch):
    calls = []

    def fake_gh(*args):
        calls.append(args)
        if "closed" in args:
            payload = [{"number": 900 + i} for i in range(438)]
        else:
            payload = [issue(60, "auto-rejected"), issue(61, "question")]
        return type("P", (), {"returncode": 0, "stdout": json.dumps(payload), "stderr": ""})()

    monkeypatch.setattr(btr, "_gh", fake_gh)
    code = btr.main(["--repo", "Ikalus1988/MisakaNet", "--dry-run", "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["examined"] == 2
    assert payload["question_protection"]["closed_question_count"] == 438
    assert payload["question_protection"]["hard_headroom"] == 362
    assert len(calls) == 2
    for args in calls:
        assert args[:2] == ("issue", "list")
        assert not {"-X", "-f", "--method", "PATCH", "POST", "DELETE"} & set(args)


def test_cli_json_output_contract(tmp_path, capsys):
    path = _write(tmp_path, [issue(70, "ready", "bounty"), issue(71, "question")])
    code = btr.main(["--input", str(path), "--json", "--closed-question-count", "438"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "dry-run" and payload["read_only"] is True
    assert payload["examined"] == 2
    assert payload["category_label_counts"]["ready"] == 1
    assert payload["cleanup"]["ready"][0]["number"] == 70
    assert payload["question_protection"]["question_label_count"] == 1
    assert payload["question_protection"]["safe_headroom"] == 312
    assert payload["input"] == str(path)


def test_closed_questions_file_supplies_headroom(tmp_path, capsys):
    issues = _write(tmp_path, [issue(1, "question")])
    closed = tmp_path / "closed.json"
    closed.write_text(json.dumps([{"number": i} for i in range(3)]), encoding="utf-8")
    code = btr.main(["--input", str(issues), "--closed-questions-file", str(closed), "--json"])
    assert code == 0
    prot = json.loads(capsys.readouterr().out)["question_protection"]
    assert prot["closed_question_count"] == 3
    assert prot["safe_headroom"] == 747


def test_out_writes_markdown_and_json_without_stdout(tmp_path, capsys):
    issues = _write(tmp_path, [issue(1, "auto-rejected")])
    md_out = tmp_path / "report.md"
    json_out = tmp_path / "nested" / "report.json"
    assert btr.main(["--input", str(issues), "--closed-question-count", "438",
                     "--out", str(md_out)]) == 0
    assert capsys.readouterr().out == ""
    assert "# MisakaNet backlog triage report" in md_out.read_text(encoding="utf-8")
    assert btr.main(["--input", str(issues), "--closed-question-count", "438",
                     "--json", "--out", str(json_out)]) == 0
    assert capsys.readouterr().out == ""
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["cleanup"]["auto-rejected"][0]["number"] == 1


def test_missing_or_invalid_input_exits_2_not_empty_backlog(tmp_path, capsys):
    code = btr.main(["--input", str(tmp_path / "absent.json")])
    assert code == 2
    err = capsys.readouterr().err
    assert "无法读取 issue 列表" in err
    assert "不能当成" in err

    bad = tmp_path / "bad.json"
    bad.write_text('{"foo": 1}', encoding="utf-8")
    assert btr.main(["--input", str(bad)]) == 2
    capsys.readouterr()

    empty_file = tmp_path / "empty.json"
    empty_file.write_text("", encoding="utf-8")
    assert btr.main(["--input", str(empty_file)]) == 2
    capsys.readouterr()


def test_empty_json_list_via_cli_is_valid_and_exits_0(tmp_path, capsys):
    path = _write(tmp_path, [])
    code = btr.main(["--input", str(path), "--json", "--closed-question-count", "438"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["examined"] == 0
    assert payload["cleanup_total"] == 0
    assert payload["question_protection"]["question_label_count"] == 0


def test_jsonl_and_object_wrapped_input_shapes(tmp_path, capsys):
    jsonl = tmp_path / "rows.jsonl"
    jsonl.write_text(
        json.dumps(issue(1, "auto-rejected")) + "\n" + json.dumps(issue(2, "ready")) + "\n",
        encoding="utf-8",
    )
    assert btr.main(["--input", str(jsonl), "--json", "--closed-question-count", "438"]) == 0
    assert json.loads(capsys.readouterr().out)["examined"] == 2

    wrapped = tmp_path / "wrapped.json"
    wrapped.write_text(json.dumps({"issues": [issue(3, "bounty")]}), encoding="utf-8")
    assert btr.main(["--input", str(wrapped), "--json", "--closed-question-count", "438"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["cleanup"]["bounty"][0]["number"] == 3


def test_mutually_exclusive_closed_count_options(tmp_path):
    path = _write(tmp_path, [])
    with pytest.raises(SystemExit) as exc:
        btr.main(["--input", str(path), "--closed-question-count", "1",
                  "--closed-questions-file", str(path)])
    assert exc.value.code == 2


# ── plain `bug` alias: backward-compatible 5-key schema, no double counting ──────────────────

def test_plain_bug_label_is_folded_into_type_bug_without_double_counting():
    assert btr.CATEGORY_LABELS == (
        "auto-rejected", "ready", "needs-ac", "bounty", "type:bug"
    )
    rows = [
        issue(101, "bug"),
        issue(102, "type:bug"),
        issue(103, "bug", "type:bug"),
        issue(104, "bug", "needs-ac"),
        issue(105, "bug", "question"),
    ]
    result = btr.analyze(rows)
    by_number = {r["number"]: r for r in result["issues"]}

    # The plain `bug` label feeds the existing `type:bug` dimension; `bug`+`type:bug` counts once.
    assert result["category_label_counts"]["type:bug"] == 5
    assert result["category_protected_counts"]["type:bug"] == 1
    assert result["cleanup_label_totals"]["type:bug"] == 4
    assert [r["number"] for r in result["cleanup"]["type:bug"]] == [101, 102, 103, 104]
    assert all(r["number"] != 105 for r in result["cleanup"]["type:bug"])

    # Primary lane precedence is unchanged: `needs-ac` wins over `type:bug`, question protects all.
    assert by_number[101]["primary_category"] == "type:bug"
    assert by_number[101]["categories"] == ["type:bug"]
    assert by_number[104]["primary_category"] == "needs-ac"
    assert by_number[104]["categories"] == ["needs-ac", "type:bug"]
    assert [r["number"] for r in result["cleanup"]["needs-ac"]] == [104]
    assert by_number[105]["primary_category"] == "question"
    assert by_number[105]["protected"] is True

    assert result["bug_label_breakdown"] == {
        "type_bug_only": 1,
        "bug_only": 3,
        "both": 1,
        "total": 5,
    }
    assert result["cleanup_total"] == 4

    text = btr.format_markdown(result)
    assert "### `type:bug` / plain `bug` label breakdown" in text
    assert "- `type:bug` only: **1**" in text
    assert "- plain `bug` only: **3**" in text
    assert "- both `type:bug` and `bug`: **1**" in text
    assert "- bug-family union (no double count): **5**" in text


# ── auto-rejected needs-salvage sub-buckets ───────────────────────────────────────────────────

def test_auto_rejected_subbuckets_are_conserved_and_question_protected_stays_out():
    rows = [
        issue(201, "auto-rejected", "needs-salvage"),
        issue(202, "auto-rejected"),
        issue(203, "auto-rejected", "needs-salvage", "type:question"),
    ]
    result = btr.analyze(rows)
    sub = result["auto_rejected_subbuckets"]
    with_rows = sub["with_needs_salvage"]
    without_rows = sub["without_needs_salvage"]

    assert [r["number"] for r in with_rows] == [201]
    assert [r["number"] for r in without_rows] == [202]
    assert not ({r["number"] for r in with_rows} & {r["number"] for r in without_rows})
    assert {r["number"] for r in with_rows} | {r["number"] for r in without_rows} == {
        r["number"] for r in result["cleanup"]["auto-rejected"]
    }
    assert all(not r["protected"] for r in with_rows + without_rows)
    assert 203 not in {r["number"] for r in with_rows + without_rows}

    assert sub["counts"] == {
        "cleanup_with_needs_salvage": 1,
        "cleanup_without_needs_salvage": 1,
        "protected_with_needs_salvage": 1,
        "protected_without_needs_salvage": 0,
    }
    # Conservation against the existing category counts.
    assert sub["counts"]["cleanup_with_needs_salvage"] + \
        sub["counts"]["cleanup_without_needs_salvage"] == \
        result["cleanup_label_totals"]["auto-rejected"]
    assert sub["counts"]["protected_with_needs_salvage"] + \
        sub["counts"]["protected_without_needs_salvage"] == \
        result["category_protected_counts"]["auto-rejected"]

    text = btr.format_markdown(result)
    assert (
        "Sub-buckets (cleanup only): with `needs-salvage` = **1**, "
        "without `needs-salvage` = **1**"
    ) in text
    assert "7-day `salvage_expired` rescue window" in text
    assert "protected counts" in text and "salvage_expired" in text


def test_auto_rejected_subbuckets_without_salvage_label_are_listed_separately():
    rows = [
        issue(210, "auto-rejected"),
        issue(211, "auto-rejected", "needs-info"),
        issue(212, "auto-rejected", "needs-salvage"),
    ]
    sub = btr.analyze(rows)["auto_rejected_subbuckets"]
    assert [r["number"] for r in sub["without_needs_salvage"]] == [210, 211]
    assert [r["number"] for r in sub["with_needs_salvage"]] == [212]


# ── strict read-only / offline guards ─────────────────────────────────────────────────────────

def test_offline_mode_never_spawns_a_subprocess_at_all(tmp_path, capsys, monkeypatch):
    def _forbidden(*args, **kwargs):
        pytest.fail(f"offline --input mode spawned a subprocess: {args!r}")

    monkeypatch.setattr(btr.subprocess, "run", _forbidden)
    monkeypatch.setattr(btr, "_gh", _forbidden)
    path = _write(tmp_path, [issue(301, "auto-rejected", "needs-salvage")])
    assert btr.main(["--input", str(path), "--closed-question-count", "438"]) == 0
    out = capsys.readouterr().out
    assert "dry-run / read-only" in out


def test_script_source_stays_read_only_and_has_no_apply_or_gh_write_commands():
    import ast

    source = (REPO / "scripts" / "benchmarks" / "backlog_triage_report.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    docstring_nodes: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) \
                    and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docstring_nodes.add(id(body[0].value))
    literals = [
        node.value for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and id(node) not in docstring_nodes
    ]
    assert "--apply" not in literals, "script must not expose/implement an --apply flag"
    for literal in literals:
        lowered = literal.strip().lower()
        assert lowered not in {
            "close", "edit", "comment", "create", "delete", "patch", "post", "put"
        }, f"unexpected write-ish literal in source: {literal!r}"
    assert not re.search(
        r'["\']issue["\']\s*,\s*["\'](?:close|edit|comment|create|delete)["\']', source
    )
    assert '"issue", "list"' in source or "'issue', 'list'" in source
    # The only subprocess entry point is _gh; make sure no stray raw Popen/run was added.
    assert source.count("subprocess.run") == 1
