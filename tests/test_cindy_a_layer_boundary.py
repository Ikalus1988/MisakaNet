#!/usr/bin/env python3
"""The A-layer boundary check must actually report a loss — that is the only thing it is for.

Background
----------
2026-12-02 01:00, on this machine: the plugin's A layer (「我上次怎么修的」, private to this
computer) went from *10 project buckets / 28 entries* to **an empty directory** within minutes.
The host's log shows why:

    00:03:37  ghost uninstalled { id: '_ns/local/misakanet' }
    00:03:49  ghost installed   { id: 'misakanet', version: '1.5.35' }

The plugin writes to `root:'data'`, which the host maps to
`owners/<owner>/ghost-fs/<instanceKey>/`. The instance key is a function of *which channel the
install came from* — a local build is `_ns__local__misakanet`, a marketplace install is
`_root__misakanet`. Uninstalling deletes that instance's directory; reinstalling under another key
is another directory, so nothing carries over. The plugin cannot prevent it.

So the deliverable is a criterion a person can run on a real machine, and
`scripts/ci/cindy_a_layer_boundary.py` is it. What this file tests is the criterion's *own* failure
modes, which are the ones that matter: a snapshot tool that silently reports "fine" when it
measured nothing is the exact shape `tests/test_deploy_freshness.py` names.

The three outcomes are the three things that can happen, and each has one exit code:

    exit 0  every recorded file is still byte-identical      (the boundary was not exercised)
    exit 2  a recorded file is gone                          (the boundary fired)
    exit 3  a recorded file exists but its content changed    (reset, or a different instance dir)

Why this is a test and the criterion is not a gate
--------------------------------------------------
`owners/` is not in this repository and never runs in CI. A test that asserted against the real
path would skip on every machine but this one, and a skipped gate reads as coverage. So the
criterion stays a script, and *this* file pins that its verdicts are real — against a temporary
owner directory shaped like the real one.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "ci" / "cindy_a_layer_boundary.py"

INSTANCE = "_ns__local__misakanet"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )


def make_owner(root: Path, *, entries: int = 2, write_state: bool = True) -> Path:
    """An owner directory shaped like the host's: ghost-fs/<instanceKey>/memory/local.json."""
    memory = root / "ghost-fs" / INSTANCE / "memory" / "local.json"
    memory.parent.mkdir(parents=True, exist_ok=True)
    memory.write_text(json.dumps({
        "version": 1,
        "updatedAt": 1796187584414,
        "dropped": 0,
        "scopes": {
            "s1": {"dir": "C:/proj", "updatedAt": 1, "entries": [
                {"error_sig": f"pytest failed #{i}", "working_approach": "return total == 2"}
                for i in range(entries)
            ]},
        },
    }), encoding="utf-8")
    if write_state:
        state = root / "ghost-install-state" / "plugin-instances.v2.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({
            "schemaVersion": 2,
            "instances": {INSTANCE: {"instanceKey": INSTANCE, "active": True}},
        }), encoding="utf-8")
    return memory


def test_the_script_is_there_and_parses() -> None:
    assert SCRIPT.is_file(), f"{SCRIPT} must exist — it is the criterion this repository promises"
    assert run("--help").returncode == 0, "the criterion must be runnable"


def test_an_intact_a_layer_verifies_clean(tmp_path: Path) -> None:
    """The negative control. Without it, 'exit 2' below could just be a script that always fails."""
    owner = tmp_path / "owner"
    make_owner(owner)
    snap = tmp_path / "before.json"
    assert run("--owner", str(owner), "--snapshot", str(snap)).returncode == 0
    result = run("--verify", str(snap))
    assert result.returncode == 0, f"an untouched A layer must verify clean: {result.stdout}"
    assert "still there, unchanged : 1" in result.stdout


def test_a_deleted_a_layer_is_reported_as_a_loss(tmp_path: Path) -> None:
    """The positive control: this is the 2026-12-02 event, replayed."""
    owner = tmp_path / "owner"
    memory = make_owner(owner)
    snap = tmp_path / "before.json"
    assert run("--owner", str(owner), "--snapshot", str(snap)).returncode == 0
    memory.unlink()
    result = run("--verify", str(snap))
    assert result.returncode == 2, f"a vanished A layer must exit 2, got {result.returncode}"
    assert "GONE (boundary fired)  : 1" in result.stdout
    assert str(memory) in result.stdout, "the report must name the file, not just a count"


def test_a_reset_a_layer_is_reported_as_changed(tmp_path: Path) -> None:
    """The other half of the same event: the file comes back as an empty state."""
    owner = tmp_path / "owner"
    memory = make_owner(owner)
    snap = tmp_path / "before.json"
    assert run("--owner", str(owner), "--snapshot", str(snap)).returncode == 0
    memory.write_text('{"version":1,"scopes":{},"dropped":0}', encoding="utf-8")
    result = run("--verify", str(snap))
    assert result.returncode == 3, f"a reset A layer must exit 3, got {result.returncode}"
    assert "changed content        : 1" in result.stdout


def test_an_instance_without_an_a_layer_is_not_counted_as_a_loss(tmp_path: Path) -> None:
    """Found by running the script for real: a directory with no A layer was reported GONE.

    A tool that reports a loss that did not happen is worse than no tool — the reader learns to
    ignore the one verdict it exists to give. Only files present at snapshot time are recorded.
    """
    owner = tmp_path / "owner"
    make_owner(owner)
    # A second instance that exists but never wrote an A layer (this is the normal state right
    # after a fresh install).
    (owner / "ghost-fs" / "_root__misakanet").mkdir(parents=True)
    snap = tmp_path / "before.json"
    assert run("--owner", str(owner), "--snapshot", str(snap)).returncode == 0
    recorded = json.loads(snap.read_text(encoding="utf-8"))
    paths = [row["path"] for snap_row in recorded for row in snap_row["a_layer"]]
    assert len(paths) == 1, f"only the instance with an A layer may be recorded, got {paths}"
    assert run("--verify", str(snap)).returncode == 0


def test_the_snapshot_never_copies_the_lessons_themselves(tmp_path: Path) -> None:
    """A criterion file must not duplicate private content.

    The A layer is the user's own troubleshooting notes and it never leaves the machine on its
    own; a check that helps the user verify it must not become a second copy of it.
    """
    owner = tmp_path / "owner"
    memory = make_owner(owner, entries=3)
    snap = tmp_path / "before.json"
    assert run("--owner", str(owner), "--snapshot", str(snap)).returncode == 0
    recorded = json.loads(snap.read_text(encoding="utf-8"))
    blob = json.dumps(recorded, ensure_ascii=False)
    assert "pytest failed #0" not in blob, "the snapshot must not carry error signatures"
    assert "return total == 2" not in blob, "the snapshot must not carry the fixes"
    row = recorded[0]["a_layer"][0]
    assert row["sha256"] == hashlib.sha256(memory.read_bytes()).hexdigest()
    assert row["entries"] == 3 and row["scopes"] == 1


def test_an_absent_owner_directory_says_so_instead_of_passing(tmp_path: Path) -> None:
    """'I found nothing' must not read as 'everything is fine'."""
    empty = tmp_path / "empty-owner"
    empty.mkdir()
    result = run("--owner", str(empty))
    assert result.returncode == 1, f"an empty owner dir must exit 1, got {result.returncode}"
    assert "no A layer found" in (result.stdout + result.stderr)


if __name__ == "__main__":  # pragma: no cover - manual run
    sys.exit(__import__("pytest").main([__file__, "-v"]))
