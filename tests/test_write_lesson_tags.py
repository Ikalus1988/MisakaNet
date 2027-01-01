"""`misakanet_write_lesson` retirement (was: tag normalisation tests)."""
from __future__ import annotations

from misakanet.server.handlers.write import handle_write_lesson


def test_retired_write_lesson_names_its_replacement():
    result = handle_write_lesson({"title": "x"})
    assert result["code"] == "tool_retired"
    assert result["replacement"] == "misakanet_submit_intake"
    assert result["side_effect"] == "none"
