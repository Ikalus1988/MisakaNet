#!/usr/bin/env python3
"""The receipt for a **digest question** (#6390 stage 4).

A `kind="question"` intake has no issue of its own any more: it is one comment on the week's
`Questions — YYYY-Www` digest, and the caller holds `q-<dedup8>`. When such a question later gets a
lesson, the receipt cannot be posted on "the intake issue" — there is none — so it is posted on the
digest thread and paired with the question by its marker:

    <!-- intake-receipt-for: <dedup8> -->

which names the same eight characters as the question's `<!-- question:<dedup8> -->` marker, the
caller's `q-<dedup8>` id, and `digest_questions.dedup_hash`. If those drift, the receipt is stored
against nothing — which is the same failure shape as #6383, where a receipt was read back as an
answer.

The citation rule is `_cites`' rule, one shape over: `q-<8 hex>` and nothing else. A bare hex run
is a commit sha or a checksum in far more places than it is a question id.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "intake_receipt.py"


def load_module():
    spec = importlib.util.spec_from_file_location("intake_receipt", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _digest_tree(tmp_path, citation: str) -> Path:
    """A one-lesson tree whose `provenance.issue` names a digest question."""
    tree = tmp_path / "lessons"
    (tree / "contrib").mkdir(parents=True, exist_ok=True)
    (tree / "contrib" / "q_answer.md").write_text(
        '---\ntitle: "answer to a digest question"\ndomain: test\nstatus: published\n'
        f'evidence_level: "E1"\nprovenance:\n  issue: "{citation}"\n---\n\n## Problem\n\nTest.\n',
        encoding="utf-8")
    return tree


def test_a_digest_question_is_cited_by_its_q_id(tmp_path):
    mod = load_module()
    found = mod.lessons_citing_digest("1a2b3c4d", lessons_dir=_digest_tree(tmp_path, "q-1a2b3c4d"))
    assert [row["path"] for row in found] == ["contrib/q_answer.md"], found

    receipt = mod.compose_digest("1a2b3c4d", source="mcp", lessons=found)
    assert receipt["emitted"] is True
    assert receipt["intake"] == "q-1a2b3c4d"
    assert receipt["receipt_marker"] == "<!-- intake-receipt-for: 1a2b3c4d -->"
    assert receipt["mcp"]["issue"] == "q-1a2b3c4d"


def test_the_digest_receipt_starts_with_the_marker_that_pairs_it(tmp_path):
    mod = load_module()
    found = mod.lessons_citing_digest("1a2b3c4d", lessons_dir=_digest_tree(tmp_path, "q-1a2b3c4d"))
    body = mod.render(mod.compose_digest("1a2b3c4d", lessons=found))
    assert body.splitlines()[0] == "<!-- intake-receipt-for: 1a2b3c4d -->", body.splitlines()[:2]
    assert "q-1a2b3c4d" in body


def test_a_bare_hex_run_is_not_a_digest_citation(tmp_path):
    mod = load_module()
    tree = _digest_tree(tmp_path, "1a2b3c4d")   # no `q-` prefix
    assert mod.lessons_citing_digest("1a2b3c4d", lessons_dir=tree) == []


def test_a_digest_question_with_no_lesson_emits_nothing(tmp_path):
    mod = load_module()
    receipt = mod.compose_digest("1a2b3c4d", lessons=[])
    assert receipt["emitted"] is False
    assert "nothing to receipt" in receipt["reason"]
