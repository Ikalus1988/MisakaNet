#!/usr/bin/env python3
"""Boundary and degradation tests for the remaining local stdio MCP handlers.

Covers the four handlers outside #6808's `search` / `get_lesson` pair:

* ``me_events`` caught only ``RemoteError`` while the sibling ``me_inbox``
  already degraded on every read failure (`McpReplyUnreadable`, `McpRpcError`,
  `OSError`). An undecodable reply or a socket timeout used to escape as a
  JSON-RPC ``-32603`` internal error instead of an honest
  ``hosted_endpoint_unavailable`` answer, and non-string references were
  coerced with ``str()`` into meaningless network lookups.
* ``write_lesson`` crashed on non-string required fields (``join``) and on a
  non-string token (``startswith``), while whitespace-only strings passed the
  required-field checks.
* ``submit_intake`` let a non-string ``problem`` reach the local fallback's
  ``problem[:200]`` slice and let whitespace bypass the required check;
  ``submit_usage`` had the same gap on ``lesson_id``.
* ``preflight`` passed non-string / blank ``intent`` (and non-string
  ``context``) into ``preflight_check()`` and crashed.

Every invalid input must produce a structured error without calling
``submit_contribution``, ``remote.call`` or the network.
"""
from __future__ import annotations

from unittest.mock import Mock, patch

import pytest

from misakanet import remote
from misakanet.mcp_reply import McpReplyUnreadable, McpRpcError
from misakanet.server import _config
from misakanet.server.handlers.me_events import handle_me_events
from misakanet.server.handlers.preflight import handle_preflight
from misakanet.server.handlers.submit import (
    handle_submit_intake,
    handle_submit_usage,
)
from misakanet.server.handlers.write import _tag_text, handle_write_lesson

_REMOTE_CALL = "misakanet.remote.call"
_LOCAL_SUBMIT = "scripts.contribution_queue.submit_contribution"
_URLOPEN = "urllib.request.urlopen"
_PREFLIGHT = "scripts.mcp_preflight.preflight_check"


# ── me_events: all read failures degrade, non-strings never reach the wire ──────────────────────

_ME_EVENTS_FAILURES = [
    remote.RemoteError("https://misakanet.org/mcp unreachable (network is down)"),
    McpReplyUnreadable("reply was not JSON", status=502),
    McpRpcError({"code": -32603, "message": "hosted boom"}),
    OSError("connection timed out"),
]


@pytest.mark.parametrize("failure", _ME_EVENTS_FAILURES, ids=lambda exc: type(exc).__name__)
def test_me_events_degrades_on_every_read_failure(failure, monkeypatch):
    seen = []

    def fail(*args, **kwargs):
        seen.append(args)
        raise failure

    monkeypatch.setattr(_REMOTE_CALL, fail)
    result = handle_me_events({"lesson_id": "dco-auto-fix-workflow"})

    assert seen, "the proxy did not attempt the hosted read"
    assert isinstance(result, dict)
    assert result.get("code") == "hosted_endpoint_unavailable", result
    assert result.get("error"), result
    assert result.get("tool") == "misakanet_me_events"
    assert "events" not in result, "an offline read must not look like an empty evidence list"


@pytest.mark.parametrize("field", ["lesson_id", "lesson_path"])
@pytest.mark.parametrize("value", [123, ["a"], {"a": 1}, True])
def test_me_events_refuses_non_string_references_without_a_call(field, value, monkeypatch):
    call = Mock()
    monkeypatch.setattr(_REMOTE_CALL, call)

    result = handle_me_events({field: value})

    assert isinstance(result, dict)
    assert result.get("error"), result
    assert result.get("code") == "invalid_lesson_reference", result
    assert call.call_count == 0, "a non-string reference must not become a network lookup"


@pytest.mark.parametrize("args", [{}, {"lesson_id": ""}, {"lesson_path": "   "}, {"lesson_id": None}])
def test_me_events_still_refuses_blank_references_before_network(args, monkeypatch):
    call = Mock()
    monkeypatch.setattr(_REMOTE_CALL, call)

    result = handle_me_events(args)

    assert result.get("code") == "missing_lesson_reference", result
    assert call.call_count == 0


def test_me_events_forwards_valid_strings_unchanged(monkeypatch):
    payload = {"lesson_id": "dco-auto-fix-workflow", "events": [], "evidence": "E3"}
    call = Mock(return_value=payload)
    monkeypatch.setattr(_REMOTE_CALL, call)

    result = handle_me_events({"lesson_id": "  dco-auto-fix-workflow  "})

    assert result == payload
    sent = call.call_args.args[1]
    assert call.call_args.args[0] == "misakanet_me_events"
    assert sent == {"lesson_id": "dco-auto-fix-workflow"}
    assert call.call_args.kwargs["timeout"] > 0


# ── write_lesson: non-strings and whitespace are refused before submission ─────────────────────

_VALID_WRITE = {
    "title": "pip install times out behind a proxy",
    "domain": "python",
    "problem": "pip install hangs until the default timeout.",
    "root_cause": "The proxy does not forward the default index and pip never retries.",
    "fix": "Raise --timeout and pin the index URL.",
    "verification": "Run pip install behind the proxy and observe completion.",
    "tags": "pip, network",
    "source": "test",
    "token": "mcp_testtoken",
}


def _write_call(args):
    submit_mock = Mock(return_value={"id": "contrib_1", "quality_score": 90, "status": "pending"})
    urlopen = Mock()
    with patch(_LOCAL_SUBMIT, submit_mock), patch(_URLOPEN, urlopen):
        result = handle_write_lesson(args)
    return result, submit_mock, urlopen


@pytest.mark.parametrize("field", ["title", "domain", "problem", "root_cause", "fix"])
@pytest.mark.parametrize("value", [123, ["a"], {"a": 1}, True])
def test_write_lesson_non_string_required_fields_are_structured_errors(field, value):
    args = dict(_VALID_WRITE, **{field: value})

    result, submit_mock, urlopen = _write_call(args)

    assert isinstance(result, dict)
    assert result.get("submitted") is False, result
    assert result.get("error"), result
    submit_mock.assert_not_called()
    urlopen.assert_not_called()


@pytest.mark.parametrize("field", ["title", "domain", "problem", "root_cause", "fix"])
def test_write_lesson_whitespace_required_fields_are_missing(field):
    args = dict(_VALID_WRITE, **{field: "   "})

    result, submit_mock, urlopen = _write_call(args)

    assert result.get("submitted") is False, result
    assert "Missing required fields" in result.get("error", ""), result
    assert field in result.get("error", ""), result
    submit_mock.assert_not_called()
    urlopen.assert_not_called()


@pytest.mark.parametrize(
    "field,value",
    [
        ("token", 123),
        ("verification", 123),
        ("source", 123),
        ("tags", 123),
        ("tags", {"a": 1}),
    ],
)
def test_write_lesson_non_string_optional_fields_do_not_crash_or_submit(field, value):
    args = dict(_VALID_WRITE, **{field: value})

    result, submit_mock, urlopen = _write_call(args)

    assert result.get("submitted") is False, result
    assert result.get("error"), result
    submit_mock.assert_not_called()
    urlopen.assert_not_called()


def test_write_lesson_blank_or_anonymous_token_is_refused_before_submission():
    for token in ("", "   ", "anon:test"):
        args = dict(_VALID_WRITE, token=token)
        result, submit_mock, _ = _write_call(args)
        assert result.get("submitted") is False, result
        assert "token required" in result.get("error", "").lower(), result
        submit_mock.assert_not_called()


def test_write_lesson_valid_call_still_reaches_the_queue():
    captured = {}

    def fake_submit(**kwargs):
        captured.update(kwargs)
        return {"id": "contrib_1", "quality_score": 90, "status": "pending"}

    with patch(_LOCAL_SUBMIT, fake_submit):
        result = handle_write_lesson(_VALID_WRITE)

    assert result.get("submitted") is True, result
    assert result.get("lesson_id") == "contrib_1"
    assert captured["title"] == _VALID_WRITE["title"]
    assert "Tags: pip, network" in captured["message"]
    assert captured["user"] == "mcp_testtoken"


def test_tag_text_still_accepts_string_and_array_contracts():
    assert _tag_text("pip, network") == "pip, network"
    assert _tag_text(["pip", "network"]) == "pip, network"
    assert _tag_text(None) == ""
    assert _tag_text(123) == ""
    assert _tag_text({"a": 1}) == ""


# ── submit_intake: problem and optional fields are validated before any I/O ────────────────────

_VALID_INTAKE = {
    "kind": "missing_lesson",
    "problem": "pip install times out behind the proxy",
    "source": "test",
}


def _intake_call(args, monkeypatch=None):
    remote_call = Mock(return_value={"submitted": True, "intake_id": "issue-1"})
    submit_mock = Mock(return_value={"id": "contrib_1"})
    urlopen = Mock()
    with patch(_REMOTE_CALL, remote_call), patch(_LOCAL_SUBMIT, submit_mock), patch(_URLOPEN, urlopen):
        result = handle_submit_intake(args)
    return result, remote_call, submit_mock, urlopen


@pytest.mark.parametrize("problem", [123, ["a"], {"a": 1}, True])
def test_submit_intake_non_string_problem_is_refused_without_io(problem):
    result, remote_call, submit_mock, urlopen = _intake_call(dict(_VALID_INTAKE, problem=problem))

    assert result.get("error"), result
    remote_call.assert_not_called()
    submit_mock.assert_not_called()
    urlopen.assert_not_called()


@pytest.mark.parametrize("problem", ["", "   ", None])
def test_submit_intake_blank_problem_is_required_without_io(problem):
    args = dict(_VALID_INTAKE, problem=problem)
    result, remote_call, submit_mock, urlopen = _intake_call(args)

    assert result.get("error") == "problem is required", result
    remote_call.assert_not_called()
    submit_mock.assert_not_called()
    urlopen.assert_not_called()


@pytest.mark.parametrize(
    "field,value",
    [
        ("kind", 123),
        ("error", ["a"]),
        ("what_tried", {"a": 1}),
        ("fix", True),
        ("verification", 123),
        ("trigger", 123),
        ("matched_lesson_id", 123),
        ("source", 123),
        ("contributor", 123),
        ("notify_email", 123),
    ],
)
def test_submit_intake_non_string_optional_fields_are_refused_without_io(field, value):
    args = dict(_VALID_INTAKE, **{field: value})
    result, remote_call, submit_mock, urlopen = _intake_call(args)

    assert result.get("error"), result
    remote_call.assert_not_called()
    submit_mock.assert_not_called()
    urlopen.assert_not_called()


def test_submit_intake_valid_call_still_uses_the_remote_path(monkeypatch):
    monkeypatch.setenv("MISAKANET_INTAKE_DISABLE_REMOTE", "0")
    remote_call = Mock(return_value={"submitted": True, "intake_id": "issue-1"})
    submit_mock = Mock()
    with patch(_REMOTE_CALL, remote_call), patch(_LOCAL_SUBMIT, submit_mock):
        result = handle_submit_intake(_VALID_INTAKE)

    assert result.get("delivery") == "remote", result
    assert result.get("intake_id") == "issue-1"
    remote_call.assert_called_once()
    assert remote_call.call_args.args[0] == "misakanet_submit_intake"
    assert remote_call.call_args.args[1]["problem"] == _VALID_INTAKE["problem"]
    submit_mock.assert_not_called()


# ── submit_usage: lesson_id (and other fields) validated before any network call ───────────────

@pytest.mark.parametrize("lesson_id", [123, ["a"], {"a": 1}, True])
def test_submit_usage_non_string_lesson_id_is_refused_without_network(lesson_id):
    urlopen = Mock()
    with patch(_URLOPEN, urlopen):
        result = handle_submit_usage({"lesson_id": lesson_id, "outcome": "solved"})

    assert result.get("error"), result
    urlopen.assert_not_called()


@pytest.mark.parametrize("lesson_id", ["", "   ", None])
def test_submit_usage_blank_lesson_id_is_required_without_network(lesson_id):
    urlopen = Mock()
    with patch(_URLOPEN, urlopen):
        result = handle_submit_usage({"lesson_id": lesson_id, "outcome": "solved"})

    assert result.get("error"), result
    urlopen.assert_not_called()


@pytest.mark.parametrize(
    "field,value",
    [("tool", 123), ("outcome", ["solved"]), ("query", {"a": 1})],
)
def test_submit_usage_non_string_other_fields_do_not_reach_network(field, value):
    urlopen = Mock()
    args = {"lesson_id": "dco-x", "outcome": "partial"}
    args[field] = value
    with patch(_URLOPEN, urlopen):
        result = handle_submit_usage(args)

    assert result.get("error"), result
    urlopen.assert_not_called()


def test_submit_usage_valid_call_still_routes():
    with patch(
        "misakanet.server.handlers.submit._post_json",
        return_value=(200, {"count": 2}),
    ) as post:
        result = handle_submit_usage({"lesson_id": "dco-x", "outcome": "solved"})

    assert result.get("status") == "submitted", result
    assert result.get("helpful_count") == 2
    post.assert_called_once()


# ── preflight: intent/context are validated before the checker runs ─────────────────────────────

@pytest.mark.parametrize("intent", [123, ["a"], {"a": 1}, True])
def test_preflight_non_string_intent_is_refused_without_running_check(intent):
    check = Mock()
    with patch(_PREFLIGHT, check):
        result = handle_preflight({"intent": intent})

    assert result.get("error"), result
    assert result.get("voice") == "failure-warning"
    check.assert_not_called()


@pytest.mark.parametrize("intent", ["", "   ", None])
def test_preflight_blank_intent_is_required_without_running_check(intent):
    check = Mock()
    with patch(_PREFLIGHT, check):
        result = handle_preflight({"intent": intent})

    assert result.get("error") == "intent is required", result
    check.assert_not_called()


@pytest.mark.parametrize("context", [123, ["a"], {"a": 1}, True])
def test_preflight_non_string_context_is_refused_without_running_check(context):
    check = Mock()
    with patch(_PREFLIGHT, check):
        result = handle_preflight({"intent": "build a RAG pipeline", "context": context})

    assert result.get("error"), result
    check.assert_not_called()


def test_preflight_valid_call_still_routes_to_the_checker():
    expected = {"risk": "low", "intent": "build a RAG pipeline", "matched_lessons": [], "guards": []}
    with patch(_PREFLIGHT, return_value=expected) as check:
        result = handle_preflight({"intent": "build a RAG pipeline", "context": "WSL, 8GB"})

    assert result == expected
    check.assert_called_once()
    assert check.call_args.args == ("build a RAG pipeline", "WSL, 8GB")
    kwargs = check.call_args.kwargs
    if kwargs:
        assert kwargs == {"data_lessons": _config.local_corpus_root() / "lessons.json"}


# ── non-object arguments are a structured error for all four handlers ───────────────────────────

@pytest.mark.parametrize("bad_args", [None, "text", [1, 2]])
def test_handlers_reject_non_object_arguments(bad_args):
    submit_mock = Mock()
    with patch(_LOCAL_SUBMIT, submit_mock):
        assert handle_write_lesson(bad_args).get("error")
        assert handle_submit_intake(bad_args).get("error")
    assert handle_submit_usage(bad_args).get("error")
    assert handle_preflight(bad_args).get("error")
    assert handle_me_events(bad_args).get("error")
    submit_mock.assert_not_called()
