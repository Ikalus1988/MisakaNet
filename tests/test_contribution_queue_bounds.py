#!/usr/bin/env python3
"""Bounds tests for the local contribution queue (scripts/contribution_queue.py).

Covers three persistence/robustness defects:

* ``_save_queue`` rewrote the queue in place with ``open(..., "w")`` — an error
  mid-write truncated the file and lost every pending contribution. It now
  writes a sibling temp file and swaps it in with ``os.replace``.
* ``_load_queue`` only caught ``JSONDecodeError``; a valid non-object line
  (``[]``, ``"str"``, ``123``, ``null``) reached ``item.get(...)`` /
  ``_dedup_key(item)`` and crashed the whole queue with ``AttributeError``.
* ``_dedup_key`` / ``_quick_quality_check`` / ``submit_contribution`` assumed
  string fields and crashed on ints/lists.

All tests use ``tmp_path``; nothing touches the repository's ``data/``.
"""
from __future__ import annotations

import hashlib
import json

import pytest

from scripts import contribution_queue as cq


@pytest.fixture(autouse=True)
def isolated_queue(tmp_path, monkeypatch):
    queue_file = tmp_path / "contribution_queue.jsonl"
    monkeypatch.setattr(cq, "QUEUE_FILE", queue_file)
    return queue_file


def _temp_files(directory):
    return sorted(p.name for p in directory.iterdir() if p.name.endswith(".tmp"))


# ── Atomic save ───────────────────────────────────────────────────────────────────────────────

def test_save_queue_keeps_original_bytes_when_write_fails_midway(isolated_queue, monkeypatch):
    original = (
        json.dumps({"id": "contrib_keep", "title": "existing", "status": "pending"}, ensure_ascii=False)
        + "\n"
    ).encode("utf-8")
    isolated_queue.write_bytes(original)

    real_dumps = cq.json.dumps
    calls = 0

    def failing_dumps(obj, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("disk full")
        return real_dumps(obj, *args, **kwargs)

    monkeypatch.setattr(cq.json, "dumps", failing_dumps)

    with pytest.raises(OSError):
        cq._save_queue([{"id": "one"}, {"id": "two"}])

    assert isolated_queue.read_bytes() == original
    assert _temp_files(isolated_queue.parent) == []


def test_save_queue_keeps_original_bytes_when_replace_fails(isolated_queue, monkeypatch):
    original = (
        json.dumps({"id": "contrib_keep", "title": "existing", "status": "pending"}, ensure_ascii=False)
        + "\n"
    ).encode("utf-8")
    isolated_queue.write_bytes(original)

    def failing_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(cq.os, "replace", failing_replace)

    with pytest.raises(OSError):
        cq._save_queue([{"id": "new"}])

    assert isolated_queue.read_bytes() == original
    assert _temp_files(isolated_queue.parent) == []


def test_save_queue_success_leaves_no_temp_and_round_trips(isolated_queue):
    items = [
        {"id": "contrib_a", "title": "first", "status": "pending"},
        {"id": "contrib_b", "title": "second", "status": "accepted"},
    ]
    cq._save_queue(items)

    assert cq._load_queue() == items
    assert _temp_files(isolated_queue.parent) == []


# ── Corrupt / non-dict load tolerance ─────────────────────────────────────────────────────────

def test_load_queue_skips_corrupt_and_non_dict_lines_then_submit_and_list_still_work(isolated_queue):
    valid = {
        "id": "contrib_valid",
        "type": "intake",
        "status": "pending",
        "title": "Valid entry",
        "message": "valid entry",
        "dedup_key": "validkey",
    }
    raw_lines = [
        json.dumps(valid),
        '{"id": "truncated", "title":',
        "[]",
        '"str"',
        "123",
        "null",
        "",
    ]
    payload = ("\n".join(raw_lines).encode("utf-8") + b"\n\xff\xfe\n")
    isolated_queue.write_bytes(payload)

    assert cq._load_queue() == [valid]
    assert cq.list_contributions() == [valid]
    assert cq.get_contribution("contrib_valid") == valid
    assert cq.get_contribution("contrib_missing") is None
    assert cq.get_contribution("truncated") is None

    result = cq.submit_contribution(contrib_type="intake", message="a fresh pending contribution")
    assert result.get("submitted") is True, result
    items = cq.list_contributions()
    assert len(items) == 2
    assert all(isinstance(i, dict) for i in items)


def test_update_status_tolerates_dict_missing_review_history(isolated_queue):
    isolated_queue.write_text(
        json.dumps({"id": "contrib_legacy", "status": "pending"}) + "\n",
        encoding="utf-8",
    )

    updated = cq.update_status("contrib_legacy", "accepted", "ok", "maintainer")

    assert updated is not None
    assert updated["status"] == "accepted"
    assert isinstance(updated["review_history"], list) and len(updated["review_history"]) == 1


# ── Non-string field hardening ────────────────────────────────────────────────────────────────

def test_non_string_fields_do_not_crash_helpers_or_submit(isolated_queue):
    assert cq._dedup_key({"title": 123}) == hashlib.sha256(b"123").hexdigest()[:16]
    dk = cq._dedup_key({"title": ["a"], "message": {"k": 1}})
    assert isinstance(dk, str) and len(dk) == 16

    score, notes = cq._quick_quality_check(
        {"title": 123, "problem": ["a"], "fix": {"x": 1}, "verification": 456}
    )
    assert isinstance(score, int)
    assert isinstance(notes, list)

    result = cq.submit_contribution(contrib_type="lesson", title=123, problem=["a"])
    assert result.get("submitted") is True, result

    stored = cq._load_queue()[-1]
    assert stored["title"] == "123"
    assert isinstance(stored["problem"], str)
    assert isinstance(stored["dedup_key"], str)

    bad_type = cq.submit_contribution(contrib_type=["intake"], message="x")
    assert bad_type.get("error")
