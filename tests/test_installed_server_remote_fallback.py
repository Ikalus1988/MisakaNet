"""Thin-proxy behavior for search / get_lesson / preflight (installed and checkout alike)."""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from misakanet.server import _config
from misakanet.server.handlers.get_lesson import handle_get_lesson
from misakanet.server.handlers.preflight import handle_preflight
from misakanet.server.handlers.search import handle_search

REMOTE_CALL = "misakanet.remote.call"


@pytest.fixture()
def installed(monkeypatch):
    monkeypatch.setenv("PYTHONUTF8", "1")
    monkeypatch.delenv("MISAKANET_SERVER_LOCAL_ONLY", raising=False)
    monkeypatch.delenv("MISAKANET_TOKEN", raising=False)
    monkeypatch.delenv("MISAKANET_CLIENT_ID", raising=False)
    return True


def test_search_proxies_validated_query_to_hosted(installed):
    seen = {}
    with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.update(
            tool=tool, arguments=arguments) or {"results": [], "source": "d1"}):
        result = handle_search({"query": "  pip timeout  "})
    assert seen["tool"] == "misakanet_search"
    assert seen["arguments"]["query"] == "pip timeout"
    assert result == {"results": [], "source": "d1"}


def test_search_forwards_finite_weights_and_ignores_nonfinite(installed):
    seen = {}
    with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.update(arguments) or {"results": []}):
        handle_search({
            "query": "q", "top": 99, "detail": "summary", "kind": "lessons",
            "domain": " python ",
            "bm25_weight": 0.5, "metadata_weight": "nan", "baseline_weight": "inf",
        })
    assert seen["top"] == 40
    assert seen["detail"] == "summary"
    assert seen["kind"] == "lessons"
    assert seen["domain"] == "python"
    assert seen["bm25_weight"] == 0.5
    assert "metadata_weight" not in seen
    assert "baseline_weight" not in seen


@pytest.mark.parametrize("args", [
    {}, {"query": ""}, {"query": "x" * 2001}, {"query": "q", "detail": "wat"},
    {"query": "q", "kind": "wat"}, {"query": 3},
])
def test_search_validation_failures_never_touch_remote(installed, args):
    with patch(REMOTE_CALL) as call:
        result = handle_search(args)
    assert result["code"] == "invalid_arguments"
    call.assert_not_called()


def test_deprecated_search_params_are_not_forwarded_and_warned(installed):
    seen = {}
    with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.update(arguments) or {"results": []}):
        result = handle_search({"query": "q", "explain": True, "include_stale": True})
    assert "explain" not in seen and "include_stale" not in seen
    assert result["deprecated_parameters"] == ["explain", "include_stale"]
    assert result["deprecation_notice"]


def test_get_lesson_proxies_path_and_id(installed):
    seen = []
    with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.append((tool, arguments)) or {"content": "x"}):
        handle_get_lesson({"path": "lessons/core/x.md"})
        handle_get_lesson({"id": "x", "path": "lessons/core/y.md"})
    assert seen[0] == ("misakanet_get_lesson", {"path": "lessons/core/x.md"})
    assert seen[1] == ("misakanet_get_lesson", {"path": "lessons/core/y.md"})


@pytest.mark.parametrize("args", [
    {}, {"path": ""}, {"id": "  "}, {"path": 1}, {"id": ["x"]},
    {"id": "x" * 1025}, {"id": "a\x00b"},
])
def test_get_lesson_invalid_inputs_never_touch_remote(installed, args):
    with patch(REMOTE_CALL) as call:
        result = handle_get_lesson(args)
    assert result["code"] == "invalid_arguments"
    call.assert_not_called()


def test_preflight_proxies_intent_and_context(installed):
    seen = {}
    with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.update(
            tool=tool, arguments=arguments) or {"level": "low"}):
        result = handle_preflight({"intent": "rm -rf build", "context": "ci"})
    assert seen == {"tool": "misakanet_preflight",
                    "arguments": {"intent": "rm -rf build", "context": "ci"}}
    assert result["level"] == "low"


@pytest.mark.parametrize("args", [{}, {"intent": ""}, {"intent": 1}, {"intent": "x", "context": []}])
def test_preflight_validation_failures_never_touch_remote(installed, args):
    with patch(REMOTE_CALL) as call:
        result = handle_preflight(args)
    assert result["code"] == "invalid_arguments"
    call.assert_not_called()


def test_remote_timeout_is_configurable(installed, monkeypatch):
    seen = {}
    with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.update(kw) or {"results": []}):
        monkeypatch.setattr(_config, "remote_timeout", lambda: 12.5)
        handle_search({"query": "q"})
    assert seen["timeout"] == 12.5


@pytest.mark.parametrize("handler,args", [
    (handle_search, {"query": "q"}),
    (handle_get_lesson, {"id": "x"}),
    (handle_preflight, {"intent": "x"}),
])
def test_hosted_failure_is_structured_and_not_empty_results(installed, handler, args):
    with patch(REMOTE_CALL, side_effect=OSError("down")):
        result = handler(args)
    assert result["code"] == "hosted_endpoint_unavailable"
    assert result["side_effect"] == "none"
    assert "results" not in result
    assert "content" not in result


@pytest.mark.parametrize("handler,args", [
    (handle_search, {"query": "q"}),
    (handle_get_lesson, {"id": "x"}),
    (handle_preflight, {"intent": "x"}),
])
def test_local_only_disables_remote_for_all_three(installed, monkeypatch, handler, args):
    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
    with patch(REMOTE_CALL) as call:
        result = handler(args)
    assert result["code"] == "local_only"
    call.assert_not_called()


def test_existing_local_corpus_does_not_override_hosted(installed, monkeypatch, tmp_path):
    (tmp_path / "lessons" / "core").mkdir(parents=True)
    (tmp_path / "lessons" / "core" / "x.md").write_text("---\ntitle: X\n---\n", encoding="utf-8")
    monkeypatch.setattr(_config, "REPO_ROOT", tmp_path)
    seen = {}
    with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.update(tool=tool) or {"results": []}):
        handle_search({"query": "q"})
    assert seen["tool"] == "misakanet_search"
