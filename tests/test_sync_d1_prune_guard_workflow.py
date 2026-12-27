#!/usr/bin/env python3
"""The daily/push D1 sync must not pass `--prune` automatically (Stage 0 guard, 2026-12-27).

The failure this guards against: `sync_lessons_to_d1.py --prune` emits
`DELETE FROM lessons WHERE id NOT IN ()` when the repo corpus is missing/empty — valid SQLite
that wipes the whole D1 lessons table. The script now refuses that, and the workflow stopped
passing `--prune` on 2026-12-27; this test keeps the second half from silently coming back.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "sync-d1.yml"


def _shell_blocks() -> list[tuple[str, str]]:
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    blocks: list[tuple[str, str]] = []
    for job in (data.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            if "run" in step:
                # Drop comment-only lines: a comment may mention --prune without running it.
                code = "\n".join(
                    line for line in str(step["run"]).splitlines()
                    if not line.lstrip().startswith("#")
                )
                blocks.append((step.get("name", "<unnamed>"), code))
    return blocks


def test_workflow_still_runs_the_sync():
    blocks = _shell_blocks()
    assert any(
        re.search(r"scripts/sync_lessons_to_d1\.py\b", code) and "--execute" in code
        for _, code in blocks
    ), "sync-d1.yml no longer runs sync_lessons_to_d1.py --execute"


def test_workflow_does_not_pass_prune_automatically():
    for name, code in _shell_blocks():
        assert not re.search(r"(?<![\w-])--prune(?![\w-])", code), (
            f"sync-d1.yml step {name!r} passes --prune automatically; automatic prune is off "
            "since 2026-12-27 (manual, explicitly forced runs only)"
        )
        assert "--force-prune" not in code, (
            f"sync-d1.yml step {name!r} passes --force-prune; an unattended forced prune is never "
            "allowed"
        )
