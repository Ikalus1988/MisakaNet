#!/usr/bin/env python3
"""Tests for the deprecated `handle_submit_usage` REST routing."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from misakanet.server.handlers.submit import handle_submit_usage  # noqa: E402


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def _fake_urlopen(status=200, body=None):
    body = body if body is not None else {}
    return mock.patch("urllib.request.urlopen", return_value=FakeResponse(status, body))


def test_solved_posts_helpful_vote_and_is_marked_deprecated():
    with _fake_urlopen(status=200, body={"lesson_id": "dco-x", "count": 3}) as m:
        result = handle_submit_usage({"lesson_id": "dco-x", "outcome": "solved"})
    assert result["status"] == "submitted"
    assert result["remote"] == "helpful"
    assert result["helpful_count"] == 3
    assert result["deprecated"] is True
    assert result["deprecation_notice"]
    req = m.call_args[0][0]
    assert req.full_url == "https://misakanet.org/api/helpful"
    assert json.loads(req.data) == {"lesson_id": "dco-x"}


def test_partial_posts_too_basic_feedback():
    with _fake_urlopen(status=200, body={"accepted": 1}) as m:
        result = handle_submit_usage({"lesson_id": "dco-x", "outcome": "partial", "query": "dco signoff"})
    assert result["status"] == "submitted"
    assert result["feedback"] == "too_basic"
    payload = json.loads(m.call_args[0][0].data)
    assert payload["lesson_id"] == "dco-x"
    assert payload["feedback"] == "too_basic"
    assert payload["query"] == "dco signoff"


def test_not_helpful_posts_irrelevant_feedback():
    with _fake_urlopen(status=200, body={"accepted": 1}) as m:
        result = handle_submit_usage({"lesson_id": "dco-x", "outcome": "not-helpful"})
    assert result["status"] == "submitted"
    payload = json.loads(m.call_args[0][0].data)
    assert payload["feedback"] == "irrelevant"
    assert payload["query"] == "dco-x"


def test_unknown_outcome_is_error_no_network():
    with mock.patch("urllib.request.urlopen") as m:
        result = handle_submit_usage({"lesson_id": "x", "outcome": "wat"})
    assert result["status"] == "error"
    m.assert_not_called()


def test_missing_lesson_id_rejected():
    result = handle_submit_usage({"outcome": "solved"})
    assert "error" in result
    assert result["deprecated"] is True


def test_offline_is_unknown_and_never_claims_local_record():
    with mock.patch("urllib.request.urlopen", side_effect=OSError("network down")):
        result = handle_submit_usage({"lesson_id": "x", "outcome": "solved"})
    assert result["status"] == "unknown"
    assert result["side_effect"] == "unknown"
    assert "NOT stored locally" in result["note"]
    assert "recorded locally" not in result["note"].lower()


def test_local_only_refuses_without_network(monkeypatch):
    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
    with mock.patch("urllib.request.urlopen") as m:
        result = handle_submit_usage({"lesson_id": "x", "outcome": "solved"})
    assert result["code"] == "local_only"
    assert result["side_effect"] == "none"
    m.assert_not_called()


def test_api_base_override(monkeypatch):
    monkeypatch.setenv("MISAKANET_API_BASE", "http://127.0.0.1:9999")
    with _fake_urlopen(status=200, body={"count": 1}) as m:
        handle_submit_usage({"lesson_id": "x", "outcome": "solved"})
    req = m.call_args[0][0]
    assert req.full_url == "http://127.0.0.1:9999/api/helpful"
