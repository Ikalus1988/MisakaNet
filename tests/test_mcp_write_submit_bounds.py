"""Bounds and contract tests for the stdio intake/usage/preflight handlers."""
from __future__ import annotations

import json
import os
from unittest.mock import Mock, patch

import pytest

from misakanet import remote
from misakanet.server.handlers.me_events import handle_me_events
from misakanet.server.handlers.preflight import handle_preflight
from misakanet.server.handlers.submit import handle_submit_intake, handle_submit_usage
from misakanet.server.handlers.write import handle_write_lesson

REMOTE_CALL = "misakanet.remote.call"


class TestMeEvents:
    @pytest.mark.parametrize(
        "exc",
        [OSError("network down"), remote.RemoteError("HTTP 503"),
         RuntimeError("boom")],
    )
    def test_degrades_on_read_failure(self, exc):
        with patch(REMOTE_CALL, side_effect=exc):
            result = handle_me_events({"lesson_id": "x"})
        assert result["code"] == "hosted_endpoint_unavailable"
        assert "events" not in result

    @pytest.mark.parametrize("field,value", [("lesson_id", 1), ("lesson_path", [])])
    def test_refuses_non_string_references_without_a_call(self, field, value):
        with patch(REMOTE_CALL) as call:
            result = handle_me_events({field: value})
        assert result["code"] == "invalid_lesson_reference"
        call.assert_not_called()

    def test_forwards_valid_strings_unchanged(self):
        captured = {}

        def fake(tool, arguments, **kwargs):
            captured["tool"] = tool
            captured["arguments"] = arguments
            return {"lesson_id": "x", "events": [], "evidence": "E0"}

        with patch(REMOTE_CALL, fake):
            result = handle_me_events({"lesson_id": "x", "lesson_path": "lessons/core/x.md"})
        assert captured["tool"] == "misakanet_me_events"
        assert captured["arguments"] == {
            "lesson_id": "x", "lesson_path": "lessons/core/x.md"}
        assert result["evidence"] == "E0"


class TestSubmitIntake:
    @pytest.mark.parametrize("problem", [None, "", "   ", 123, ["x"]])
    def test_invalid_problem_is_rejected_without_remote(self, problem):
        with patch(REMOTE_CALL) as call:
            result = handle_submit_intake({"problem": problem})
        assert result["outcome"] == "rejected"
        assert result["side_effect"] == "none"
        call.assert_not_called()

    def test_all_hosted_fields_including_root_cause_unknown_are_forwarded(self):
        seen = {}

        def fake(tool, arguments, **kwargs):
            seen["tool"] = tool
            seen["arguments"] = arguments
            return {"submitted": True, "intake_id": "issue-1", "status": "pending_review"}

        args = {
            "kind": "missing_lesson",
            "problem": "boom",
            "error": "E1",
            "what_tried": "retry",
            "fix": "do x",
            "root_cause_unknown": True,
            "trigger": "boom",
            "verification": "re-run: passes",
            "matched_lesson_id": "x",
            "source": "test",
            "contributor": "alice",
            "notify_email": "a@example.com",
        }
        with patch(REMOTE_CALL, fake):
            result = handle_submit_intake(args)
        assert seen["tool"] == "misakanet_submit_intake"
        assert seen["arguments"] == args
        assert result["outcome"] == "accepted"
        assert result["delivery"] == "remote"
        assert result["intake_id"] == "issue-1"

    def test_unknown_extra_keys_are_dropped(self):
        seen = {}
        with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.update(arguments) or {"submitted": True}):
            result = handle_submit_intake({"problem": "x", "bogus": "y"})
        assert "bogus" not in seen
        assert result["outcome"] == "accepted"

    def test_root_cause_unknown_must_be_boolean(self):
        with patch(REMOTE_CALL) as call:
            result = handle_submit_intake({"problem": "x", "root_cause_unknown": "yes"})
        assert result["outcome"] == "rejected"
        assert result["code"] == "invalid_arguments"
        call.assert_not_called()

    def test_hosted_refusal_maps_to_rejected(self):
        body = {"submitted": False, "error": "Not filed: missing trigger"}
        with patch(REMOTE_CALL, return_value=body):
            result = handle_submit_intake({"problem": "x"})
        assert result["outcome"] == "rejected"
        assert result["error"] == "Not filed: missing trigger"
        assert result["delivery"] == "remote"

    def test_hosted_duplicate_or_answer_maps_to_accepted(self):
        for body in (
            {"submitted": False, "duplicate": True, "previous_issue": "https://x/1"},
            {"answered": True, "answer": "do y"},
            {"converted": True, "receipt": "..."},
        ):
            with patch(REMOTE_CALL, return_value=body):
                result = handle_submit_intake({"problem": "x"})
            assert result["outcome"] == "accepted", body

    @pytest.mark.parametrize("exc", [
        OSError("timed out"),
        remote.RemoteError("https://misakanet.org/mcp unreachable (timed out)"),
        remote.RemoteError("https://misakanet.org/mcp answered HTTP 503 — oops"),
    ])
    def test_transport_or_5xx_is_unknown_not_rejected_or_fake_success(self, exc):
        with patch(REMOTE_CALL, side_effect=exc):
            result = handle_submit_intake({"problem": "x"})
        assert result["outcome"] == "unknown"
        assert result["status"] == "unknown"
        assert result["side_effect"] == "unknown"
        assert "SAME" in result["hint"]
        assert result.get("submitted") is not True

    def test_http_4xx_is_rejected_with_no_side_effect(self):
        exc = remote.RemoteError("https://misakanet.org/mcp answered HTTP 400 — bad")
        with patch(REMOTE_CALL, side_effect=exc):
            result = handle_submit_intake({"problem": "x"})
        assert result["outcome"] == "rejected"
        assert result["side_effect"] == "none"

    def test_non_object_reply_is_unknown(self):
        with patch(REMOTE_CALL, return_value=["nope"]):
            result = handle_submit_intake({"problem": "x"})
        assert result["outcome"] == "unknown"
        assert result["code"] == "unexpected_reply"

    def test_local_only_is_rejected_without_remote_and_without_queue(self, monkeypatch):
        monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
        with patch(REMOTE_CALL) as call:
            result = handle_submit_intake({"problem": "x"})
        assert result["outcome"] == "rejected"
        assert result["code"] == "local_only"
        assert result["side_effect"] == "none"
        call.assert_not_called()


class TestSubmitUsage:
    def test_valid_solved_posts_helpful(self):
        seen = {}

        class Resp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"count": 3}'

        def fake_urlopen(req, timeout=None):
            seen["url"] = req.full_url
            seen["payload"] = json.loads(req.data)
            return Resp()

        with patch("urllib.request.urlopen", fake_urlopen):
            result = handle_submit_usage({"lesson_id": "dco-x", "outcome": "solved"})
        assert result["status"] == "submitted"
        assert result["deprecated"] is True
        assert result["helpful_count"] == 3
        assert seen["url"] == "https://misakanet.org/api/helpful"

    def test_offline_is_unknown_and_never_claims_local_record(self):
        with patch("urllib.request.urlopen", side_effect=OSError("network down")):
            result = handle_submit_usage({"lesson_id": "x", "outcome": "solved"})
        assert result["status"] == "unknown"
        assert result["side_effect"] == "unknown"
        assert "NOT stored locally" in result["note"]
        assert "recorded locally" not in result.get("note", "").lower()

    def test_unknown_outcome_is_error_no_network(self):
        with patch("urllib.request.urlopen") as m:
            result = handle_submit_usage({"lesson_id": "x", "outcome": "wat"})
        assert result["status"] == "error"
        assert result["deprecated"] is True
        m.assert_not_called()

    def test_local_only_refuses_without_network(self, monkeypatch):
        monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
        with patch("urllib.request.urlopen") as m:
            result = handle_submit_usage({"lesson_id": "x", "outcome": "solved"})
        assert result["code"] == "local_only"
        assert result["side_effect"] == "none"
        m.assert_not_called()


class TestPreflight:
    @pytest.mark.parametrize("intent", [None, "", "  ", 123, []])
    def test_invalid_intent_rejected_without_remote(self, intent):
        with patch(REMOTE_CALL) as call:
            result = handle_preflight({"intent": intent})
        assert result["code"] == "invalid_arguments"
        call.assert_not_called()

    def test_valid_call_proxies_hosted_tool(self):
        seen = {}

        def fake(tool, arguments, **kwargs):
            seen["tool"] = tool
            seen["arguments"] = arguments
            return {"level": "high", "matches": []}

        with patch(REMOTE_CALL, fake):
            result = handle_preflight({"intent": "rm -rf build", "context": "ci"})
        assert seen == {"tool": "misakanet_preflight",
                        "arguments": {"intent": "rm -rf build", "context": "ci"}}
        assert result["level"] == "high"

    def test_remote_failure_is_structured(self):
        with patch(REMOTE_CALL, side_effect=OSError("down")):
            result = handle_preflight({"intent": "x"})
        assert result["code"] == "hosted_endpoint_unavailable"

    def test_local_only_refuses(self, monkeypatch):
        monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
        with patch(REMOTE_CALL) as call:
            result = handle_preflight({"intent": "x"})
        assert result["code"] == "local_only"
        call.assert_not_called()


class TestWriteLessonRetired:
    def test_write_lesson_is_not_listed(self):
        from misakanet.server.tools import TOOLS
        assert "misakanet_write_lesson" not in [t["name"] for t in TOOLS]

    def test_retired_handler_returns_guidance(self):
        result = handle_write_lesson({})
        assert result["code"] == "tool_retired"
        assert result["replacement"] == "misakanet_submit_intake"
        assert result["side_effect"] == "none"

    def test_all_handlers_reject_non_object_arguments(self):
        for fn in (handle_submit_intake, handle_submit_usage, handle_preflight,
                   handle_me_events):
            result = fn(None)  # type: ignore[arg-type]
            assert isinstance(result, dict)
            assert "error" in result
