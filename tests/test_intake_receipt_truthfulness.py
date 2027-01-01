#!/usr/bin/env python3
"""`misakanet_submit_intake` is remote-only and must tell the truth about outcomes.

The local contribution queue is gone from the stdio handler. Every transport
failure is `outcome: unknown` (the request may or may not have reached the
hosted service; re-sending the same text is deduplicated there), never a
local-queue success and never a fake rejection.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from misakanet import remote
from misakanet.server.handlers.inbox import handle_me_inbox
from misakanet.server.handlers.submit import handle_submit_intake

_REMOTE_CALL = "misakanet.remote.call"


@pytest.fixture(autouse=True)
def _no_local_only(monkeypatch):
    monkeypatch.delenv("MISAKANET_SERVER_LOCAL_ONLY", raising=False)


class TestRemoteIsTheOnlyPath:
    def test_hosted_receipt_is_passed_through_with_accepted_outcome(self):
        receipt = {
            "submitted": True, "intake_id": "issue-42",
            "status": "pending_review", "dedup_key": "abc12345",
            "poll_hint": {"tool": "misakanet_submit_intake",
                          "argument": "problem (same text, same kind/error)",
                          "how": "re-send same text",
                          "recheck_after_seconds": 86400},
        }
        with patch(_REMOTE_CALL, return_value=receipt) as call:
            result = handle_submit_intake({"kind": "missing_lesson", "problem": "boom"})
        assert call.called
        assert result["outcome"] == "accepted"
        assert result["delivery"] == "remote"
        assert result["intake_id"] == "issue-42"
        assert result["poll_hint"] == receipt["poll_hint"]

    def test_unreachable_network_is_unknown_not_local_queue(self, tmp_path, monkeypatch):
        import scripts.contribution_queue as queue_mod
        queue = tmp_path / "queue.jsonl"
        monkeypatch.setattr(queue_mod, "QUEUE_FILE", queue)
        with patch(_REMOTE_CALL, side_effect=OSError("network down")):
            result = handle_submit_intake({"problem": "unreachable"})
        assert result["outcome"] == "unknown"
        assert result["status"] == "unknown"
        assert result["side_effect"] == "unknown"
        assert result.get("submitted") is not True
        assert "delivery" not in result
        assert not queue.exists(), "remote-only handler must not write a local queue"

    def test_timeout_is_unknown_and_says_resend_same_text(self):
        with patch(_REMOTE_CALL, side_effect=remote.RemoteError("timed out")):
            result = handle_submit_intake({"problem": "slow"})
        assert result["outcome"] == "unknown"
        assert "SAME" in result["hint"]
        assert "dedup" in result["hint"].lower()


class TestAttributionReachesTheHostedTool:
    def test_contributor_is_forwarded(self):
        seen = {}
        with patch(_REMOTE_CALL, lambda tool, arguments, **kw: seen.update(arguments) or {"submitted": True}):
            handle_submit_intake({"problem": "p", "contributor": "alice"})
        assert seen["contributor"] == "alice"

    def test_omitted_contributor_is_not_sent(self):
        seen = {}
        with patch(_REMOTE_CALL, lambda tool, arguments, **kw: seen.update(arguments) or {"submitted": True}):
            handle_submit_intake({"problem": "p"})
        assert "contributor" not in seen

    def test_root_cause_unknown_is_forwarded(self):
        seen = {}
        with patch(_REMOTE_CALL, lambda tool, arguments, **kw: seen.update(arguments) or {"submitted": True}):
            handle_submit_intake({"problem": "p", "root_cause_unknown": True})
        assert seen["root_cause_unknown"] is True


class TestMeInboxHasNoLocalShortcut:
    def test_a_contrib_id_goes_to_hosted_endpoint(self):
        body = {"intake_id": "contrib_1", "status": "unknown"}
        with patch(_REMOTE_CALL, return_value=body) as call:
            got = handle_me_inbox({"intake_id": "contrib_1"})
        assert call.called
        assert got["status"] == "unknown"
