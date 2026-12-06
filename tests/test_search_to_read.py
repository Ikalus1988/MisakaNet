#!/usr/bin/env python3
"""`search_to_read.py` must be able to say "0%" and "cannot tell" and never confuse them.

The whole point of this script is to replace a counter that was *always* zero (`activate_24h`). A
reader-replacement that also prints 0 when it has no data would be the same defect with a longer
name — so the contract under test is:

* **zero is a measurement** — sessions that searched and read nothing produce `rate == 0.0`,
  `measured == True`, exit 0;
* **nothing is a refusal** — no rows, no usable rows, or no sessions containing a search produce
  `rate is None`, exit 2, and **no percentage character in the text output**;
* the pairing is *searches-then-reads inside a window*, not "any read in the session": a read that
  happens before the first search, or after the window, is not a matched pair.

The session key is a proxy, and the tests say so where it matters: two different `ip`s are two
sessions even with the same `user_agent`, and our own `misakanet-*` probes are excluded rather than
counted as demand.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import search_to_read as s2r  # noqa: E402  (需要先插入仓库根目录)


def row(event, *, ip="10.0.0.0", ua="client/1.0", when="2026-12-05 10:00:00",
        query=None, lesson=None):
    return {"event": event, "ip": ip, "user_agent": ua, "created_at": when,
            "query": query, "lesson_id": lesson}


# ── the pairing ────────────────────────────────────────────────────────────────────────────────

def test_a_search_then_a_read_inside_the_window_is_a_pair():
    result = s2r.analyse([
        row("search", when="2026-12-05 10:00:00", query="pip install timeout"),
        row("get_lesson", when="2026-12-05 10:04:00", lesson="lessons/x.md"),
    ])
    assert result["measured"] is True
    assert result["search_sessions"] == 1
    assert result["read_after_search"] == 1
    assert result["rate"] == 1.0
    assert result["median_minutes_to_read"] == 4.0


def test_a_read_after_the_window_is_not_a_pair():
    """The window is the difference between 'fetched what it just found' and 'came back later'."""
    result = s2r.analyse([
        row("search", when="2026-12-05 10:00:00"),
        row("get_lesson", when="2026-12-05 12:00:00"),
    ], window_min=30)
    assert result["search_sessions"] == 1
    assert result["read_after_search"] == 0
    assert result["rate"] == 0.0, "a session that searched and did not read is a *measurement* of 0"


def test_a_read_before_the_search_does_not_count_as_reading_the_result():
    result = s2r.analyse([
        row("get_lesson", when="2026-12-05 09:00:00"),
        row("search", when="2026-12-05 10:00:00"),
    ])
    assert result["read_after_search"] == 0
    assert result["rate"] == 0.0


def test_no_match_counts_as_a_search():
    """A miss is still a caller who asked: excluding misses would flatter the rate."""
    result = s2r.analyse([
        row("no_match", when="2026-12-05 10:00:00"),
        row("get_lesson", when="2026-12-05 10:01:00"),
    ])
    assert result["search_sessions"] == 1
    assert result["read_after_search"] == 1


def test_different_ips_are_different_sessions():
    """The key is (ip, user_agent) — one client's search must not lend its read to another."""
    result = s2r.analyse([
        row("search", ip="10.0.0.0", when="2026-12-05 10:00:00"),
        row("get_lesson", ip="10.0.1.0", when="2026-12-05 10:01:00"),
    ])
    assert result["sessions"] == 2
    assert result["search_sessions"] == 1
    assert result["read_after_search"] == 0


def test_same_ip_different_user_agent_are_different_sessions():
    result = s2r.analyse([
        row("search", ua="a/1", when="2026-12-05 10:00:00"),
        row("get_lesson", ua="b/1", when="2026-12-05 10:01:00"),
    ])
    assert result["sessions"] == 2
    assert result["read_after_search"] == 0


def test_reads_without_any_search_are_reported_separately():
    """Deep links and local stdio are normal, so they must not be counted as failures."""
    result = s2r.analyse([
        row("search", when="2026-12-05 10:00:00"),
        row("get_lesson", when="2026-12-05 10:01:00"),
        row("get_lesson", ip="10.9.9.0", when="2026-12-05 11:00:00"),
    ])
    assert result["reads_without_search"] == 1
    assert result["read_after_search"] == 1


# ── our own probes are not demand ─────────────────────────────────────────────────────────────

def test_probe_rows_are_excluded_and_counted():
    result = s2r.analyse([
        row("search", ua="misakanet-ttfb-bench", when="2026-12-05 10:00:00"),
        row("get_lesson", ua="misakanet-body-probe", when="2026-12-05 10:00:30"),
        row("search", ua="real-agent/1", when="2026-12-05 10:01:00"),
        row("get_lesson", ua="real-agent/1", when="2026-12-05 10:02:00"),
    ])
    assert result["probe_rows"] == 2
    assert result["sessions"] == 1, "the probes must not form sessions at all"
    assert result["rate"] == 1.0


# ── cannot tell is not zero ───────────────────────────────────────────────────────────────────

def test_no_rows_is_a_refusal_not_a_zero(capsys):
    result = s2r.analyse([])
    assert result["measured"] is False
    assert result["rate"] is None
    text = s2r.format_text(result)
    assert "测不出" in text
    assert "\n搜了并读了" not in text, (
        "a refusal must not print the rate line at all — the fixes for '0%' and 'unknown' have to "
        "be different, and a reader must not have to parse the sentence to tell them apart. "
        "(The phrase itself appears in a caveat, which is why the assertion is on a line start.)")
    assert result["rate"] is None


def test_rows_without_any_search_are_a_refusal():
    result = s2r.analyse([row("get_lesson", when="2026-12-05 10:00:00")])
    assert result["measured"] is False
    assert result["rate"] is None
    assert "没有任何会话包含检索" in s2r.format_text(result)


def test_rows_without_a_session_key_are_a_refusal():
    result = s2r.analyse([{"event": "search", "created_at": "2026-12-05 10:00:00"},
                          {"event": "get_lesson", "created_at": "2026-12-05 10:01:00"}])
    assert result["measured"] is False
    assert result["unkeyed_rows"] == 2


def test_a_zero_rate_still_prints_a_percentage():
    """The positive control for the rule above: 0% is a number, and must look like one."""
    result = s2r.analyse([row("search", when="2026-12-05 10:00:00")])
    assert result["measured"] is True
    text = s2r.format_text(result)
    assert "0.0%" in text


# ── the denominator has to be readable ───────────────────────────────────────────────────────

def test_a_single_dominant_query_is_called_out():
    # 60 searches: above the minimum sample, so the warning is about concentration rather than
    # about a window too small to say anything.
    rows = [row("search", ip=f"10.0.{i % 10}.0", ua=f"a/{i % 7}",
                when="2026-12-05 10:00:00", query="loop loop loop") for i in range(59)]
    rows += [row("search", when="2026-12-05 11:00:00", query="pip install timeout")]
    result = s2r.analyse(rows)
    assert result["top_query"] == "loop loop loop"
    assert result["top_query_share"] > 0.8
    assert result["searches_total"] >= s2r.CONCENTRATION_MIN_SEARCHES
    assert "撑大" in s2r.format_text(result), (
        "one query at 86% of searches must be named: every rate computed on this denominator is "
        "about that loop, not about demand")


def test_parse_time_accepts_both_shapes():
    assert s2r.parse_time("2026-12-05 10:00:00") is not None
    assert s2r.parse_time("2026-12-05T10:00:00Z") is not None
    assert s2r.parse_time("") is None
    assert s2r.parse_time("not a date") is None


# ── input shapes and the CLI contract ────────────────────────────────────────────────────────

@pytest.mark.parametrize("payload,expected", [
    (json.dumps([row("search")]), 1),                             # bare array
    (json.dumps(row("search")), 1),                               # one object (JSONL of one)
    (json.dumps({"result": [row("search"), row("get_lesson")]}), 2),   # wrangler envelope
    ("\n".join(json.dumps(row("search")) for _ in range(3)), 3),  # JSONL
])
def test_load_rows_accepts_every_shape(tmp_path, payload, expected):
    path = tmp_path / "rows.json"
    path.write_text(payload, encoding="utf-8")
    assert len(s2r.load_rows(str(path))) == expected


def test_the_cli_exits_2_when_it_cannot_measure(tmp_path, capsys):
    path = tmp_path / "empty.json"
    path.write_text("[]", encoding="utf-8")
    code = s2r.main(["--jsonl", str(path)])
    captured = capsys.readouterr().out
    assert code == 2, "cannot-measure must be distinguishable from success by exit code alone"
    assert "\n搜了并读了" not in captured, "no rate line when there is no rate"
    assert "测不出" in captured


def test_the_cli_exits_0_on_a_real_zero(tmp_path, capsys):
    path = tmp_path / "rows.json"
    path.write_text(json.dumps([row("search")]), encoding="utf-8")
    assert s2r.main(["--jsonl", str(path)]) == 0
    assert "0.0%" in capsys.readouterr().out


def test_the_cli_json_mode_carries_the_null(tmp_path, capsys):
    path = tmp_path / "empty.json"
    path.write_text("[]", encoding="utf-8")
    s2r.main(["--jsonl", str(path), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["rate"] is None and payload["measured"] is False


def test_a_small_window_does_not_cry_wolf():
    """Three searches with one repeated is not concentration, it is a window too small to say so."""
    rows = [row("search", when="2026-12-05 10:00:00", query="same"),
            row("search", when="2026-12-05 10:01:00", query="same"),
            row("search", when="2026-12-05 10:02:00", query="other")]
    result = s2r.analyse(rows)
    assert result["top_query_share"] > 0.6
    assert "撑大" not in s2r.format_text(result), (
        f"only {result['searches_total']} searches — the warning needs at least "
        f"{s2r.CONCENTRATION_MIN_SEARCHES} before it means anything")
