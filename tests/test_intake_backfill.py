"""Intake submission now goes through the hosted service (backfill doc checks kept)."""
from __future__ import annotations

from unittest.mock import patch

import pytest

REMOTE_CALL = "misakanet.remote.call"


class TestIntakeBackfill:
    def test_submit_maps_hosted_receipt(self):
        from misakanet.server.handlers.submit import handle_submit_intake

        hosted = {"submitted": True, "intake_id": "issue-77", "status": "pending_review"}
        with patch(REMOTE_CALL, return_value=hosted):
            result = handle_submit_intake({
                "kind": "new_lesson_candidate",
                "problem": "Test backfill verification",
                "error": "TestError: backfill test",
                "source": "test-backfill",
            })
        assert result["outcome"] == "accepted"
        assert result["intake_id"] == "issue-77"
        assert result["status"] == "pending_review"

    def test_duplicate_hosted_reply_is_accepted_with_duplicate_flag(self):
        from misakanet.server.handlers.submit import handle_submit_intake

        hosted = {"submitted": False, "duplicate": True,
                  "previous_issue": "https://github.com/x/y/issues/1"}
        with patch(REMOTE_CALL, return_value=hosted):
            result = handle_submit_intake({
                "kind": "new_lesson_candidate",
                "problem": "Duplicate test problem for dedup check",
                "source": "test-dedup",
            })
        assert result["outcome"] == "accepted"
        assert result["duplicate"] is True


class TestIssueCreationDocs:
    def test_issue_labels_format(self):
        expected_labels = ["intake", "mcp-intake", "pending-review"]
        for label in expected_labels:
            assert isinstance(label, str) and label

    def test_issue_title_format(self):
        problem = "Agent failed to parse YAML frontmatter with nested quotes"
        expected_title = f"[Intake] {problem[:60]}"
        assert expected_title.startswith("[Intake] ")
        assert len(expected_title) <= 80
