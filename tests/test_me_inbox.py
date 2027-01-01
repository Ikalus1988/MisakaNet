"""`misakanet_me_inbox` — thin proxy to the hosted tool."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from misakanet.server.handlers.inbox import handle_me_inbox

_REMOTE_CALL = "misakanet.remote.call"


class TestMeInbox:
    def test_missing_both_params_returns_error(self):
        result = handle_me_inbox({})
        assert "error" in result
        assert result["code"] == "invalid_arguments"

    def test_empty_params_returns_error(self):
        with patch(_REMOTE_CALL) as call:
            result = handle_me_inbox({"intake_id": "  ", "dedup_key": ""})
        assert "error" in result
        call.assert_not_called()

    @pytest.mark.parametrize("args", [
        {"intake_id": 1}, {"dedup_key": []}, {"intake_id": None, "dedup_key": {}},
    ])
    def test_non_string_references_refused_without_call(self, args):
        with patch(_REMOTE_CALL) as call:
            result = handle_me_inbox(args)
        assert "error" in result
        call.assert_not_called()

    def test_a_resolved_answer_is_passed_through(self):
        body = {"intake_id": "issue-1", "status": "answered", "answer": "see the lesson"}
        with patch(_REMOTE_CALL, return_value=body):
            assert handle_me_inbox({"intake_id": "issue-1"}) == body

    def test_hosted_unknown_is_passed_through_instead_of_becoming_not_found(self):
        body = {"intake_id": "issue-1528", "status": "unknown",
                "note": "Read this as 'cannot be determined', not 'never happened'."}
        with patch(_REMOTE_CALL, return_value=body):
            got = handle_me_inbox({"intake_id": "issue-1528"})
        assert got["status"] == "unknown"
        assert "cannot be determined" in got["note"]

    def test_it_calls_the_hosted_tool_with_the_same_argument_names(self):
        seen = {}

        def _capture(tool, arguments, **kwargs):
            seen["tool"] = tool
            seen["arguments"] = arguments
            seen["timeout"] = kwargs.get("timeout")
            return {"intake_id": "dedup-deadbeef", "status": "pending"}

        with patch(_REMOTE_CALL, _capture):
            handle_me_inbox({"dedup_key": "deadbeef"})
        assert seen["tool"] == "misakanet_me_inbox"
        assert seen["arguments"] == {"dedup_key": "deadbeef"}
        assert seen["timeout"] and seen["timeout"] > 0

    def test_an_unreachable_endpoint_is_unknown_not_not_found(self):
        with patch(_REMOTE_CALL, side_effect=OSError("connection refused")):
            got = handle_me_inbox({"intake_id": "issue-9"})
        assert got["status"] == "unknown"
        assert got["error"] == "hosted_endpoint_unavailable"
        assert got["code"] == "hosted_endpoint_unavailable"
        assert "connection refused" in got["note"]
        assert "nothing about whether the intake exists" in got["note"]

    def test_a_non_payload_reply_degrades_instead_of_raising(self):
        with patch(_REMOTE_CALL, return_value=["not", "a", "dict"]):
            got = handle_me_inbox({"intake_id": "issue-9"})
        assert got["status"] == "unknown"
        assert got["error"] == "unexpected_reply"

    def test_no_local_queue_lookup_happens(self, monkeypatch):
        """A contrib_... id is no longer answered from local state."""
        body = {"intake_id": "contrib_1", "status": "unknown"}
        with patch(_REMOTE_CALL, return_value=body) as call:
            got = handle_me_inbox({"intake_id": "contrib_1"})
        assert call.called
        assert got["status"] == "unknown"

    def test_local_only_returns_unknown_without_remote(self, monkeypatch):
        monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
        with patch(_REMOTE_CALL) as call:
            got = handle_me_inbox({"intake_id": "issue-1"})
        assert got["status"] == "unknown"
        assert got["code"] == "local_only"
        call.assert_not_called()


class TestMeInboxToolDefinition:
    def test_tool_in_tools_list(self):
        from misakanet.server.tools import TOOLS
        assert "misakanet_me_inbox" in [t["name"] for t in TOOLS]

    def test_tool_schema_matches_hosted_property_names(self):
        from misakanet.server.tools import TOOLS
        tool = next(t for t in TOOLS if t["name"] == "misakanet_me_inbox")
        assert set(tool["inputSchema"]["properties"]) == {"intake_id", "dedup_key"}
