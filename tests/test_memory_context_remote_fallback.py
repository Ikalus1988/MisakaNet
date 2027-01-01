"""`misakanet_memory_context` is a deprecated thin wrapper over hosted search."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from misakanet.server.handlers.memory_context import handle_memory_context

REMOTE_CALL = "misakanet.remote.call"


def _payload(results):
    return {"results": results, "source": "d1"}


def test_proxies_hosted_search_and_assembles_shape():
    seen = {}

    def fake(tool, arguments, **kwargs):
        seen["tool"] = tool
        seen["arguments"] = arguments
        return _payload([{
            "id": "x", "title": "X", "path": "lessons/core/x.md",
            "status": "published", "problem": "p", "fix": "f",
            "summary": "s", "tags": ["a"], "score": 1.2,
            "content": "should be dropped",
        }])

    with patch(REMOTE_CALL, fake):
        result = handle_memory_context({"task": "do x", "domain": "python", "top_n": 3})
    assert seen["tool"] == "misakanet_search"
    assert seen["arguments"] == {
        "query": "do x", "top": 3, "detail": "summary", "domain": "python"}
    assert result["task"] == "do x"
    assert result["lesson_count"] == 1
    assert result["lessons"][0]["id"] == "x"
    assert "content" not in result["lessons"][0]
    assert result["deprecated"] is True
    assert result["deprecation_notice"]
    assert "X" in result["context_block"]


def test_domain_omitted_when_absent():
    seen = {}
    with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.update(arguments) or _payload([])):
        handle_memory_context({"task": "t"})
    assert "domain" not in seen
    assert seen["detail"] == "summary"


@pytest.mark.parametrize("top_n,expected", [(None, 5), (0, 1), (99, 10), ("3", 3),
                                            (True, 5), ("nan", 5)])
def test_top_n_normalization(top_n, expected):
    seen = {}
    with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.update(arguments) or _payload([])):
        handle_memory_context({"task": "t", "top_n": top_n})
    assert seen["top"] == expected


def test_path_becomes_id_when_hosted_result_lacks_id():
    with patch(REMOTE_CALL, return_value=_payload([
        {"path": "lessons/core/x.md", "title": "X", "status": "published"},
    ])):
        result = handle_memory_context({"task": "t"})
    assert result["lessons"][0]["id"] == "lessons/core/x.md"


def test_drafts_are_excluded_and_truncated():
    results = [{"id": f"p{i}", "status": "published"} for i in range(4)]
    results.insert(0, {"id": "d", "status": "draft"})
    with patch(REMOTE_CALL, return_value=_payload(results)):
        result = handle_memory_context({"task": "t", "top_n": 2})
    assert [r["id"] for r in result["lessons"]] == ["p0", "p1"]


def test_empty_remote_result_is_zero_with_notice():
    with patch(REMOTE_CALL, return_value=_payload([])):
        result = handle_memory_context({"task": "t"})
    assert result["lesson_count"] == 0
    assert "(No matching lessons found)" in result["context_block"]


@pytest.mark.parametrize("exc", [OSError("down"), RuntimeError("boom")])
def test_remote_failure_is_structured_error(exc):
    with patch(REMOTE_CALL, side_effect=exc):
        result = handle_memory_context({"task": "t"})
    assert result["code"] == "hosted_endpoint_unavailable"
    assert result["deprecated"] is True
    assert "lesson_count" not in result


def test_hosted_error_payload_is_passed_through_as_error():
    with patch(REMOTE_CALL, return_value={"error": "bad query"}):
        result = handle_memory_context({"task": "t"})
    assert result["error"] == "bad query"
    assert "lesson_count" not in result


@pytest.mark.parametrize("args", [{}, {"task": ""}, {"task": "  "}, {"task": 123},
                                  {"task": "t", "domain": 3}])
def test_validation_failures_make_zero_remote_calls(args):
    with patch(REMOTE_CALL) as call:
        result = handle_memory_context(args)
    assert result["code"] == "invalid_arguments"
    call.assert_not_called()


def test_local_only_refuses_without_remote(monkeypatch):
    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
    with patch(REMOTE_CALL) as call:
        result = handle_memory_context({"task": "t"})
    assert result["code"] == "local_only"
    call.assert_not_called()


@pytest.mark.parametrize("value", ["1", "true", "yes", "on", "TRUE"])
def test_local_only_env_truthy(monkeypatch, value):
    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", value)
    with patch(REMOTE_CALL) as call:
        handle_memory_context({"task": "t"})
    call.assert_not_called()
