"""L1 search cache regressions: full-result storage + thread safety.

Two defects lived in `engine._search_cached`:

1. It stored `result[:MAX_FETCH_N]` (120 rows), so the first call (a miss) returned the full
   ranking while the second call (a hit) returned at most 120 rows. Callers that need more
   than the cached prefix — `search_knowledge.py --top`, the post-rank domain filter in
   `MisakaNetSearchEngine.search`, `cli/heal.py` — silently lost results on the second call.
2. `_L1_CACHE` was read, written and evicted without `_CACHE_LOCK`, so concurrent callers
   (e.g. `langchain_tool.py` via `asyncio.to_thread`) could hit
   `RuntimeError: dictionary changed size during iteration` or `KeyError`.
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from misakanet.search import engine  # noqa: E402


def _make_docs(n: int) -> list[engine.CachedDoc]:
    return [
        engine.CachedDoc(
            filename=f"doc{i}.md",
            filepath=engine.REPO / "lessons" / "core" / f"doc{i}.md",
            content=f"alpha beta gamma token{i} shared body",
            title=f"alpha lesson {i}",
            domain="testing",
            status="published",
            source="test",
        )
        for i in range(n)
    ]


def _ids(result):
    return [engine._doc_cache_id(d) for _, d in result]


def test_same_query_twice_returns_identical_results(monkeypatch):
    monkeypatch.setattr(engine, "_L1_CACHE", {})
    docs = _make_docs(10)
    first = engine._search_cached("alpha beta", docs)
    second = engine._search_cached("alpha beta", docs)
    assert first, "expected non-empty ranking"
    assert len(first) == len(second)
    assert _ids(first) == _ids(second)
    assert [round(s, 6) for s, _ in first] == [round(s, 6) for s, _ in second]


def test_cache_hit_does_not_truncate_results_over_max_fetch_n(monkeypatch):
    monkeypatch.setattr(engine, "_L1_CACHE", {})
    docs = _make_docs(150)
    first = engine._search_cached("alpha beta", docs)
    second = engine._search_cached("alpha beta", docs)
    assert len(first) > engine.MAX_FETCH_N
    assert len(second) == len(first)
    assert _ids(second) == _ids(first)


def test_concurrent_searches_are_safe_and_lengths_stable(monkeypatch):
    monkeypatch.setattr(engine, "_L1_CACHE", {})
    docs = _make_docs(12)
    queries = [f"alpha q{i}" for i in range(80)]  # > _L1_MAX (50) exercises eviction

    baseline = {q: _ids(engine._search_cached(q, docs)) for q in queries}
    monkeypatch.setattr(engine, "_L1_CACHE", {})

    def run(q):
        return q, _ids(engine._search_cached(q, docs))

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(run, queries))

    for q, got in results:
        assert got == baseline[q]
    assert len(engine._L1_CACHE) <= engine._L1_MAX
