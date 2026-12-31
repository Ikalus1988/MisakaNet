#!/usr/bin/env python3
"""Dated benchmark snapshots are retired (repo slimming Stage B1, 2026-12-31).

`benchmark-workers-ai.yml` writes `docs/benchmarks/latest.json` as a cumulative, append-only report.
Historically it also copied that file to `docs/benchmarks/benchmark-$TS.json` every run. Each dated
snapshot was a byte-for-byte copy of `latest.json` as of that date and added no measurement: the
three READMEs and the benchmark claim tests read `latest.json` alone.

A 2026-10-06 gate capped the directory at `KEEP=2` dated snapshots, which still left ~4 MB of copies
(`benchmark-2026-10-05.json` and `benchmark-2026-10-12.json`). Stage B1 deletes those two files and
removes the snapshot-copy/prune step from the workflow; `latest.json` remains the single tracked
report and the full history stays in git.

What this gate holds
--------------------
1. **No dated snapshots exist.** `docs/benchmarks/` may not carry `benchmark-YYYY-MM-DD.json` files.
2. **The workflow keeps it that way.** It must not recreate the dated copy or the prune glob, while
   still writing `latest.json` and landing the report through `land_change.py`.
3. **Nothing tracks a dated citation.** A dated snapshot no longer exists, so citing one would be a
   dangling reference; cite `docs/benchmarks/latest.json` instead.
4. **No untracked file hides in the directory.** A local benchmark run whose output is untracked
   will silently vanish at the next checkout; the gate catches that before CI grades a different tree.

Note: removing files from HEAD only shrinks the working tree / checkout; existing clones and the
git pack still contain history unless the owner chooses a history rewrite (out of scope here).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BENCHMARK_DIR = REPO_ROOT / "docs" / "benchmarks"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "benchmark-workers-ai.yml"

# `benchmark-2026-10-05.json` — dated weekly snapshots only. `benchmark-2026-09-02-compare.json`
# is a different artifact (a two-model comparison, 28 KB) and is excluded here on purpose.
DATED_SNAPSHOT = re.compile(r"^benchmark-(\d{4}-\d{2}-\d{2})\.json$")


def _dated_snapshots() -> list[Path]:
    if not BENCHMARK_DIR.is_dir():
        return []
    found = []
    for path in BENCHMARK_DIR.iterdir():
        if path.is_file() and DATED_SNAPSHOT.match(path.name):
            found.append(path)
    return sorted(found)


def test_no_dated_benchmark_snapshots_exist():
    snapshots = _dated_snapshots()
    assert not snapshots, (
        f"docs/benchmarks/ holds dated snapshots {', '.join(p.name for p in snapshots)}. They are "
        "byte-for-byte copies of the cumulative docs/benchmarks/latest.json and add no measurement; "
        "dated snapshots were retired in the 2026-12-31 repo slimming Stage B1. Keep only "
        "latest.json (the append-only SSOT); do not add dated copies."
    )


def test_benchmark_dir_still_has_the_cumulative_report():
    """The removal must delete only the dated copies, never the report readers consume."""
    latest = BENCHMARK_DIR / "latest.json"
    assert latest.is_file(), (
        "docs/benchmarks/latest.json is the cumulative report linked from the READMEs and read by "
        "tests/test_benchmark_claims.py; it must stay tracked"
    )
    assert latest.stat().st_size > 0, "docs/benchmarks/latest.json is empty"


def test_workflow_does_not_create_or_prune_dated_snapshots():
    """Shape, not one literal command: the copy and the retention prune are both gone."""
    if not WORKFLOW.is_file():
        pytest.fail(f"missing {WORKFLOW.relative_to(REPO_ROOT)} — the benchmark workflow is gone")

    text = WORKFLOW.read_text(encoding="utf-8")
    assert not re.search(r"benchmark-\$TS\.json", text), (
        "benchmark-workers-ai.yml still copies latest.json to a dated benchmark-$TS.json snapshot; "
        "dated snapshots were retired in Stage B1"
    )
    assert "benchmark-2*.json" not in text, (
        "benchmark-workers-ai.yml still enumerates dated benchmark files for pruning; the dated "
        "snapshots are gone, so this step should be removed rather than kept as a no-op"
    )
    assert "KEEP=" not in text, (
        "benchmark-workers-ai.yml still carries the old dated-snapshot retention policy (KEEP=...); "
        "the policy is now zero dated snapshots"
    )
    assert not re.search(r"git\s+rm\b", text), (
        "benchmark-workers-ai.yml still deletes dated snapshots through git; that retention step "
        "was retired together with the dated snapshot copies"
    )


def test_workflow_still_writes_latest_and_lands_the_report():
    """Guard against deleting the report writer along with the dated copies."""
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "docs/benchmarks/latest.json" in text, (
        "the workflow no longer writes the cumulative docs/benchmarks/latest.json report"
    )
    assert "python3 scripts/ci/land_change.py" in text, (
        "the workflow no longer lands the report through land_change.py"
    )
    assert "--paths docs/benchmarks" in text, (
        "the lander no longer stages docs/benchmarks; the report would never reach main"
    )


def test_nothing_tracked_cites_a_dated_snapshot():
    """A dated snapshot is no longer tracked; citing one is a dangling reference.

    The old retention gate found `data/query-aliases.json` grounded a zh-en alias in a dated
    benchmark file that was later pruned, turning a green build red weeks later. Now that dated
    snapshots are retired entirely, the same shape is prevented by rejecting any tracked citation
    outside docs/benchmarks and tests. `docs/benchmarks/latest.json` remains the sanctioned target.
    """
    offenders: list[str] = []
    try:
        listing = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "grep", "-l", "-E",
             r"docs/benchmarks/benchmark-[0-9]{4}-[0-9]{2}-[0-9]{2}\.json", "--",
             ":!docs/benchmarks", ":!tests/"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pytest.skip("git unavailable")
    if listing.returncode not in (0, 1):
        pytest.skip("not a git checkout or git grep unsupported")

    # Only real citations count. This file and the gate's own docstring mention dated snapshots by
    # name while describing them; a bare substring match would flag the description of the rule as
    # a violation of the rule.
    CITING = re.compile(r'["\'](?:file|path)"\s*:\s*"(docs/benchmarks/benchmark-\d{4}-\d{2}-\d{2}\.json)"')
    for line in listing.stdout.splitlines():
        if not line.strip():
            continue
        try:
            body = (REPO_ROOT / line).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for hit in CITING.finditer(body):
            offenders.append(f"{line} -> {hit.group(1)}")

    assert not offenders, (
        "tracked files cite dated benchmark snapshots, which were retired in Stage B1:\n  "
        + "\n  ".join(offenders[:10])
        + "\nCite docs/benchmarks/latest.json instead — it is the cumulative append-only SSOT."
    )


def test_no_untracked_snapshot_on_disk():
    """A snapshot on disk that git has never heard of is a measurement CI will not see."""
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "ls-files", "--others", "--exclude-standard",
             "--", "docs/benchmarks"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pytest.skip("git unavailable")
    if out.returncode != 0:
        pytest.skip("not a git checkout")

    untracked = [ln for ln in out.stdout.splitlines() if ln.strip()]
    assert not untracked, (
        "docs/benchmarks/ holds untracked files that CI will not see: "
        f"{untracked[:5]}"
    )
