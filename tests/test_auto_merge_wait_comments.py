#!/usr/bin/env python3
"""Pin the visibility contract for absent checks in the lesson auto-merge workflow."""
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "auto-merge-lessons.yml"


def test_absent_required_checks_upsert_one_diagnostic_comment() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")

    assert 'if [[ "$VERDICT" == *"(absent)"* ]]; then' in source
    assert 'upsert_comment "$TMP/wait.md" create' in source
    assert "A required check has not reported yet:" in source
    assert "This is a wait, not a failure." in source


def test_pending_waits_remain_silent() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")
    wait_branch = source.split("            2)\n", 1)[1].split("            *)\n", 1)[0]

    assert 'echo "Not ready yet — doing nothing. ($VERDICT)"' in wait_branch
    assert '"(pending)"' not in wait_branch
    assert '"(in_progress)"' not in wait_branch