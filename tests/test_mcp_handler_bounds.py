#!/usr/bin/env python3
"""Boundary and recall tests for the local stdio MCP handlers.

Covers the `search` / `get_lesson` handler edges found in the 2026-12-18
handler-bounds review:

* ``kind`` filtering used to run *after* ``results[:top]``, so when the first
  ``top`` hits were all `lessons` an explicit ``kind="evidence"`` returned 0
  results even though the backend had over-fetched 3x and evidence sat at
  positions 4-6.
* ``top`` had no upper bound and accepted booleans / negative / non-integer
  values, which could crash or send an unbounded fetch to the backend.
* Non-string ``query`` crashed inside ``_detect_kind``.
* ``get_lesson`` crashed on NUL bytes and non-string identifiers, and built a
  ``suggestion`` string by raw concatenation that broke JSON for quotes or
  backslashes.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from misakanet.search import engine as search_engine  # noqa: E402
from misakanet.server.handlers.get_lesson import handle_get_lesson  # noqa: E402
from misakanet.server.handlers.search import (  # noqa: E402
    MAX_SEARCH_QUERY_LENGTH,
    handle_search,
)


class _RecordingSag:
    """Stub `sag_search` that records the `top` it was asked for."""

    def __init__(self, results):
        self.results = results
        self.calls = []

    def __call__(self, db, query, domain=None, top=5):
        self.calls.append({"db": db, "query": query, "domain": domain, "top": top})
        # Mirror a real top-bounded backend; returning the full fixture regardless
        # of `top` would let handler truncation hide an over-fetch bug.
        return list(self.results)[:top]


def _lesson(i: int) -> dict:
    return {
        "id": f"lesson{i}",
        "title": f"Lesson {i}",
        "path": f"lessons/core/lesson{i}.md",
        "status": "published",
        "summary": f"lesson summary {i}",
    }


def _evidence(i: int) -> dict:
    return {
        "id": f"evidence{i}",
        "title": f"Evidence {i}",
        "path": f"lessons/core/evidence{i}.md",
        "status": "published",
        "summary": f"evidence summary {i}",
        "evidence_refs": [f"ref-{i}"],
        "evidence_level": "verified",
    }


def _state(sag):
    # handle_search expects (HAS_SAG, SAG_DB, HAS_BM25, sag_search)
    return (True, "stub-db", False, sag)


def _assert_valid_error_with_json_suggestion(resp: dict) -> None:
    assert isinstance(resp, dict)
    assert resp.get("error"), resp
    suggestion = resp.get("suggestion")
    assert isinstance(suggestion, str), resp
    prefix = "Try searching with: "
    assert suggestion.startswith(prefix), suggestion
    parsed = json.loads(suggestion[len(prefix):])
    assert isinstance(parsed, dict) and isinstance(parsed.get("query"), str)


def test_kind_filter_runs_before_top_truncation():
    """Top=3, kind=evidence with lessons first must return 3 evidence hits."""
    results = [_lesson(i) for i in (1, 2, 3)]
    results += [_evidence(i) for i in (1, 2, 3)]
    results += [_lesson(i) for i in (4, 5, 6)]
    sag = _RecordingSag(results)

    resp = handle_search(
        {"query": "x", "top": 3, "kind": "evidence"},
        search_state=_state(sag),
    )

    assert "error" not in resp, resp
    assert [r["id"] for r in resp["results"]] == [
        "evidence1", "evidence2", "evidence3",
    ]
    # The backend was asked for the over-fetch budget, not the final top.
    assert sag.calls and sag.calls[0]["top"] == 9


def test_top_is_clamped_to_hosted_max_and_fetch_is_bounded():
    """top=9999 must clamp to 40 (fetch <= 120) and return at most 40."""
    results = [_lesson(i) for i in range(200)]
    sag = _RecordingSag(results)

    resp = handle_search(
        {"query": "x", "top": 9999},
        search_state=_state(sag),
    )

    assert "error" not in resp, resp
    assert sag.calls, "stub backend was not called"
    assert sag.calls[0]["top"] <= 120
    assert len(resp["results"]) <= 40


@pytest.mark.parametrize(
    "top",
    [
        True, False, 0, -5, "abc", 1.5, None, 999,
        "nan", "inf", "-inf", float("nan"), float("inf"),
    ],
)
def test_malformed_top_values_never_raise(top):
    results = [_lesson(i) for i in range(100)]
    sag = _RecordingSag(results)

    resp = handle_search(
        {"query": "x", "top": top},
        search_state=_state(sag),
    )

    assert isinstance(resp, dict)
    assert "error" not in resp, resp
    assert sag.calls, "stub backend was not called"
    assert 1 <= sag.calls[0]["top"] <= 120
    assert len(resp["results"]) <= 40


def test_missing_top_uses_default_five():
    sag = _RecordingSag([_lesson(i) for i in range(50)])

    resp = handle_search({"query": "x"}, search_state=_state(sag))

    assert "error" not in resp, resp
    assert sag.calls[0]["top"] == 15  # default 5 * over-fetch 3
    assert len(resp["results"]) == 5


@pytest.mark.parametrize("query", [None, "", "   ", 123, ["a"]])
def test_invalid_query_is_rejected_without_raising(query):
    sag = _RecordingSag([_lesson(1)])

    resp = handle_search({"query": query, "top": 3}, search_state=_state(sag))

    assert isinstance(resp, dict)
    assert resp.get("error") == "query is required", resp
    assert not sag.calls, "backend must not run for an empty/invalid query"


def test_query_is_stripped_before_use():
    sag = _RecordingSag([_lesson(1)])

    resp = handle_search({"query": "  pip install timeout  ", "top": 3}, search_state=_state(sag))

    assert "error" not in resp, resp
    assert sag.calls[0]["query"] == "pip install timeout"


@pytest.mark.parametrize("detail", [123, None, ["full"], {"x": 1}])
def test_malformed_detail_falls_back_to_compact(detail):
    sag = _RecordingSag([_lesson(1)])

    resp = handle_search({"query": "x", "top": 3, "detail": detail}, search_state=_state(sag))

    assert "error" not in resp, resp
    assert resp["detail"] == "compact"
    assert resp["results"]


@pytest.mark.parametrize(
    "args",
    [
        {"path": "a\x00b.md"},
        {"id": 123},
        {"path": "../../etc/passwd"},
        {"id": 'foo"bar'},
        {"id": 'foo"bar\\baz'},
    ],
)
def test_get_lesson_invalid_inputs_are_structured_errors(args):
    resp = handle_get_lesson(args)

    _assert_valid_error_with_json_suggestion(resp)


def test_get_lesson_empty_input_reports_required():
    for args in ({}, {"path": ""}, {"id": ""}):
        resp = handle_get_lesson(args)
        assert resp.get("error") == "path or id is required", resp


@pytest.mark.live_corpus
def test_get_lesson_still_reads_valid_lesson():
    lesson = REPO_ROOT / "lessons" / "core" / "a-security-fix-that-turns-tests-red-is-the-fix-working.md"
    assert lesson.exists(), f"fixture lesson missing: {lesson}"

    by_path = handle_get_lesson({"path": str(lesson.relative_to(REPO_ROOT))})
    assert "error" not in by_path, by_path
    assert by_path.get("content"), by_path

    by_id = handle_get_lesson({"id": lesson.stem})
    assert "error" not in by_id, by_id
    assert by_id.get("content"), by_id


def _install_synthetic_bm25_corpus(monkeypatch, tmp_path, count=36):
    """Point the BM25 search path at an in-memory corpus larger than 25 docs."""
    lessons = tmp_path / "lessons"
    docs = []
    for i in range(count):
        filepath = lessons / "core" / f"lesson{i}.md"
        docs.append(search_engine.CachedDoc(
            filename=filepath.name,
            filepath=filepath,
            content=f"x marker body for lesson {i} x",
            title=f"Lesson {i}",
            domain="core",
            status="published",
            tags=["x"],
            evidence_level="E2",
            is_lesson=True,
        ))
    monkeypatch.setattr(search_engine, "REPO", tmp_path)
    monkeypatch.setattr(search_engine, "LESSONS", lessons)
    monkeypatch.setattr(search_engine, "_load_docs_cached", lambda *a, **k: list(docs))
    monkeypatch.setattr(search_engine, "_L1_CACHE", {})
    return docs


def test_bm25_cache_miss_and_hit_both_return_exact_top_25(monkeypatch, tmp_path):
    _install_synthetic_bm25_corpus(monkeypatch, tmp_path, count=36)
    state = (False, None, True, None)

    miss = handle_search(
        {"query": "x", "top": 25, "kind": "lessons"},
        search_state=state,
    )
    hit = handle_search(
        {"query": "x", "top": 25, "kind": "lessons"},
        search_state=state,
    )

    assert "error" not in miss, miss
    assert "error" not in hit, hit
    assert len(miss["results"]) == 25, miss
    assert len(hit["results"]) == 25, hit
    assert [r["id"] for r in hit["results"]] == [r["id"] for r in miss["results"]]


def test_bm25_nonfinite_weight_overrides_are_ignored(monkeypatch, tmp_path):
    _install_synthetic_bm25_corpus(monkeypatch, tmp_path, count=8)
    state = (False, None, True, None)
    baseline = handle_search({"query": "x", "top": 5}, search_state=state)
    assert baseline["results"]

    for bad in ("nan", "inf", "-inf", float("nan"), float("inf")):
        resp = handle_search(
            {
                "query": "x",
                "top": 5,
                "bm25_weight": bad,
                "metadata_weight": bad,
                "baseline_weight": bad,
            },
            search_state=state,
        )
        assert "error" not in resp, resp
        assert resp["results"], resp
        assert all(
            isinstance(r.get("score"), (int, float))
            and math.isfinite(r["score"])
            for r in resp["results"]
        ), resp["results"]
        assert [r.get("score") for r in resp["results"]] == [
            r.get("score") for r in baseline["results"]
        ]


@pytest.mark.parametrize("domain", [123, 1.5, ["core"], {"name": "core"}, True])
def test_fallback_ignores_non_string_domain_without_crashing(domain):
    state = (False, None, False, None)
    resp = handle_search(
        {"query": "pip install timeout", "domain": domain, "top": 3},
        search_state=state,
    )
    baseline = handle_search(
        {"query": "pip install timeout", "top": 3},
        search_state=state,
    )

    assert isinstance(resp, dict)
    assert "error" not in resp, resp
    assert resp["source"] == "fallback", resp
    assert resp["results"], resp
    assert [r.get("id") or r.get("path") for r in resp["results"]] == [
        r.get("id") or r.get("path") for r in baseline["results"]
    ]


@pytest.mark.parametrize("top, expected", [("nan", 5), ("inf", 5), ("-1", 1)])
def test_string_top_nan_inf_and_negative_are_normalized(top, expected):
    sag = _RecordingSag([_lesson(i) for i in range(50)])
    resp = handle_search({"query": "x", "top": top}, search_state=_state(sag))
    assert "error" not in resp, resp
    assert len(resp["results"]) == expected, resp


def test_overlong_query_is_rejected_before_backend():
    sag = _RecordingSag([_lesson(1)])
    resp = handle_search(
        {"query": "x" * (MAX_SEARCH_QUERY_LENGTH + 1)},
        search_state=_state(sag),
    )
    assert resp.get("error") == "query is too long", resp
    assert not sag.calls


@pytest.mark.parametrize(
    "args",
    [
        {"path": "a" * 2000 + ".md"},
        {"id": "a" * 2000},
    ],
)
def test_get_lesson_overlong_identifier_is_structured_error(args):
    resp = handle_get_lesson(args)
    assert resp.get("error") == "path or id is too long", resp
    _assert_valid_error_with_json_suggestion(resp)
