"""L1 search cache must key on the whole corpus and its content, not just names.

Defect (2026-12-27 scan, B3): `_search_cached` built its corpus fingerprint from
`tuple(sorted(d.filepath.name for d in docs[:100]))`. Editing a file in place kept the
same names, so the cache returned the old score/hits; additions or edits past the first
100 docs were invisible to the key as well.

These tests reproduce both stalenesses on the pre-fix code and pin the positive control
(an unchanged corpus is still served from L1 without re-ranking).
"""
from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from misakanet.search import engine  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_l1(monkeypatch):
    monkeypatch.setattr(engine, "_L1_CACHE", {})


def _doc(name: str, body: str, *, domain: str = "testing") -> engine.CachedDoc:
    return engine.CachedDoc(
        filename=f"{name}.md",
        filepath=engine.REPO / "lessons" / "core" / f"{name}.md",
        content=body,
        title=f"lesson {name}",
        domain=domain,
        status="published",
        source="test",
    )


def _ids(result):
    return [engine._doc_cache_id(d) for _, d in result]


def _doc_id(doc: engine.CachedDoc) -> str:
    return engine._doc_cache_id(doc)


def _score_of(result, name: str) -> float:
    for score, doc in result:
        if doc.filename == f"{name}.md":
            return score
    return 0.0


def test_same_path_content_change_must_invalidate_l1(monkeypatch):
    """Editing one file in place (same path, different body) must change the ranking."""
    docs = [_doc("alpha", "alphaterm only"), _doc("omega", "omegaterm original")]
    first = engine._search_cached("omegaterm", docs)
    old_score = _score_of(first, "alpha")
    assert _ids(first)[0] != _doc_id(docs[0])

    # Same filename/filepath, new content — exactly what an in-place lesson edit looks like.
    docs[0].content = "omegaterm is now here omegaterm"
    second = engine._search_cached("omegaterm", docs)
    new_score = _score_of(second, "alpha")
    assert new_score > old_score, (
        "L1 served the stale ranking for the same path after its content changed: "
        f"alpha score stayed {new_score} (was {old_score})"
    )
    assert _ids(second)[0] == _doc_id(docs[0])


def test_edit_past_the_first_100_docs_invalidates_l1(monkeypatch):
    """A change to doc #101+ must invalidate the key (old key only looked at docs[:100])."""
    docs = [_doc(f"doc{i:03d}", f"filler token{i}") for i in range(105)]
    first = engine._search_cached("omegaonly", docs)
    old_score = _score_of(first, "doc104")

    docs[104].content = "omegaonly now lives in the tail document"
    second = engine._search_cached("omegaonly", docs)
    assert _score_of(second, "doc104") > old_score, (
        "editing a document beyond the first 100 did not invalidate the L1 cache"
    )


def test_adding_a_document_past_the_first_100_invalidates_l1(monkeypatch):
    docs = [_doc(f"doc{i:03d}", f"filler token{i}") for i in range(105)]
    first = engine._search_cached("omegaonly", docs)
    assert _doc_id(_doc("doc105", "x")) not in _ids(first)

    added = _doc("doc105", "omegaonly added as the 106th lesson")
    second = engine._search_cached("omegaonly", docs + [added])
    assert _ids(second).count(_doc_id(added)) == 1, (
        "adding a document past the first 100 did not invalidate the L1 cache"
    )
    assert _score_of(second, "doc105") > _score_of(first, "doc000")


def test_unchanged_corpus_still_hits_l1_without_reranking(monkeypatch):
    """Positive control: no change -> L1 hit, results identical, ranker not re-run."""
    docs = [_doc("alpha", "alpha beta shared body"), _doc("beta", "alpha beta shared body")]
    calls = {"n": 0}
    real_rank = engine._rank_docs_impl

    def counting_rank(*args, **kwargs):
        calls["n"] += 1
        return real_rank(*args, **kwargs)

    monkeypatch.setattr(engine, "_rank_docs_impl", counting_rank)
    first = engine._search_cached("alpha beta", docs)
    second = engine._search_cached("alpha beta", docs)
    assert calls["n"] == 1, f"unchanged corpus was re-ranked: {calls['n']} calls"
    assert _ids(first) == _ids(second)
    assert [round(s, 9) for s, _ in first] == [round(s, 9) for s, _ in second]


LESSON = textwrap.dedent("""\
    ---
    title: {title}
    domain: testing
    status: published
    evidence_level: E1
    ---

    ## Problem

    {body}

    ## Root Cause

    A reason.

    ## Solution

    A fix.

    ## Verification

    `pytest -q`
    """)


def test_file_edit_flows_through_loader_and_invalidates_l1(tmp_path, monkeypatch):
    """End-to-end: edit a real file in the corpus directory, reload, re-search."""
    lessons_root = tmp_path / "lessons"
    core = lessons_root / "core"
    core.mkdir(parents=True)
    target = core / "alpha.md"
    target.write_text(LESSON.format(title="alpha lesson", body="alpha only"), encoding="utf-8")

    monkeypatch.setattr(engine, "REPO", tmp_path)
    monkeypatch.setattr(engine, "LESSONS", lessons_root)
    monkeypatch.setattr(engine, "_CACHE_DB", tmp_path / "cache" / "search_cache.db")
    monkeypatch.setattr(engine, "_L2_CONN", None)
    monkeypatch.setattr(engine, "_L2_CONN_PATH", None)

    docs = engine._load_docs_cached(lessons_root, is_lesson=True)
    first = engine._search_cached("omegaterm", docs)
    old_score = _score_of(first, "alpha")

    target.write_text(LESSON.format(title="alpha lesson", body="omegaterm is now here omegaterm"), encoding="utf-8")
    docs_after = engine._load_docs_cached(lessons_root, is_lesson=True)
    second = engine._search_cached("omegaterm", docs_after)
    assert _score_of(second, "alpha") > old_score, (
        "after editing the lesson file on disk, the L1 cache still returned the old score"
    )
