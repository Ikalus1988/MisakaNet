#!/usr/bin/env python3
"""`unfreeze_intake_backlog` is retired: it must fail closed and never relabel `pending-review`."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.migrations import unfreeze_intake_backlog as ub  # noqa: E402


def test_retired_cli_fails_closed_without_any_apply(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ub, "main", ub.main)  # keep the module surface pinned
    path = tmp_path / "issues.json"
    path.write_text("[]", encoding="utf-8")
    rc = ub.main(["--input", str(path), "--apply", "--json"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "RETIRED" in err and "pending-review" in err


def test_retired_module_exposes_no_apply_path():
    assert not hasattr(ub, "apply_plan"), (
        "the obsolete pending-review -> needs-human-review migration direction must not remain "
        "callable")
