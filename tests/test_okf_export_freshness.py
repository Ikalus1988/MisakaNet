#!/usr/bin/env python3
"""`data/okf/lessons.jsonl` must keep describing the corpus it claims to describe (#2185).

The file is **tracked**, and for two and a half months nothing regenerated it: last written 2026-07-07 with
194 records while the corpus grew to 411. It looked healthy from every angle a person checks — in the
repository, valid JSONL, readable by `build_sag_index.py` — and the failure only showed up in the *relation*
between the two: `data/sag.db` is built from this file, `misakanet/server/handlers/search.py` prefers SAG over
the complete BM25 path, so following the documented setup produced an index covering 47% of the corpus and
made recall **worse** than building nothing.

The rule is therefore a relation, not a number: the export must cover the canonical corpus to within
`COVERAGE_FLOOR`. A lesson added by a pull request does not trip it (the daily `update-lessons.yml` job
regenerates the export and lands it through the self-merging pull request), but "the writer stopped" or "the
file was reverted" does — which is exactly the state that sat in `main` for ten weeks.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

EXPORT = REPO / "data" / "okf" / "lessons.jsonl"
SCRIPT = REPO / "scripts" / "export_okf.py"
WORKFLOW = REPO / ".github" / "workflows" / "update-lessons.yml"

from scripts.build_sag_index import COVERAGE_FLOOR  # noqa: E402  — one floor, not two


def tracked_records() -> list[dict]:
    return [json.loads(line) for line in EXPORT.read_text(encoding="utf-8").splitlines() if line.strip()]


def corpus_size() -> int:
    from misakanet.lesson_index import canonical_lessons

    return sum(1 for path in canonical_lessons(REPO / "lessons") if path.name != "README.md")


# ── the relation ────────────────────────────────────────────────────────────────────
@pytest.mark.live_corpus
def test_the_tracked_export_covers_the_corpus():
    covered, total = len(tracked_records()), corpus_size()
    assert total > 0, "no lessons found — the probe is broken, not the export"
    missing = total - covered
    assert covered >= total * COVERAGE_FLOOR, (
        f"data/okf/lessons.jsonl names {covered} of {total} lessons ({missing} missing, "
        f"{100 * missing / total:.0f}%). `data/sag.db` is built from this file and the search path prefers "
        "SAG over the complete BM25 index, so a stale export makes local search *worse* than not building an "
        "index at all (#2185). Run `python3 scripts/export_okf.py` — the daily `update-lessons.yml` job is "
        "supposed to keep it fresh, so this failing usually means that step stopped working.")


@pytest.mark.live_corpus
def test_every_tracked_record_is_about_a_lesson_that_still_exists():
    """A stale export does not only miss lessons; it keeps naming the ones that were deleted or renamed."""
    live = {r["path"] for r in _fresh_records()}
    ghosts = sorted({r["path"] for r in tracked_records() if r.get("path")} - live)
    assert not ghosts, f"the export names lessons that are not in the corpus any more: {ghosts[:5]}"


def _fresh_records() -> list[dict]:
    from scripts.export_okf import build_records

    return build_records()


def test_the_export_is_deterministic():
    """The file is refreshed daily by a job that commits only when something changed; a non-reproducible
    export would produce a commit every day and a diff nobody can review."""
    assert _fresh_records() == _fresh_records()


@pytest.mark.live_corpus
def test_the_fresh_export_matches_the_tracked_bytes():
    """Not a contributor-facing gate (a lesson PR does not have to regenerate this) — a check on the writer:
    if the tracked file disagrees with a fresh export *while covering the same corpus*, the daily job is
    writing something different from what `--check` reads."""
    from scripts.export_okf import serialise

    fresh = serialise(_fresh_records())
    tracked = EXPORT.read_text(encoding="utf-8")
    if len(fresh.splitlines()) != len(tracked.splitlines()):
        pytest.skip("coverage differs — the relation is checked above; this rule is about byte drift")
    assert fresh == tracked, (
        "the tracked export differs from a fresh export of the same corpus — check that the writer and "
        "`--check` share one implementation (`serialise`)")


# ── `--check`, the thing a person runs ──────────────────────────────────────────────
def test_the_export_does_not_infer_a_domain_from_a_path_separator():
    """The same corpus must export the same file on every platform.

    `str(path).split("\\\\")` works on Windows and never on POSIX — `str(Path("lessons/en/x.md"))` has no
    backslash to split on — so the folder fallback in `lesson_to_okf` silently applied on Windows only, and
    `lessons/en/mkdir-p-race-safe.md` exported `"domain": "en"` there against `""` here. The windows legs said
    so the day the export became a graded artifact:

        STALE — the tracked export has 411 records, the corpus exports 411 (+0)

    A rule on the idiom, because the divergence cannot be reproduced on the platform this test runs on; the
    byte comparison below is the behavioural half and it does run on Windows.
    """
    code = [line for line in SCRIPT.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")]
    offenders = [line for line in code if '.split("\\\\")' in line or ".split(os.sep)" in line]
    assert not offenders, (
        "the export infers something from a path separator, which makes it platform-dependent — use "
        "`Path.parts` or the frontmatter:\n" + "\n".join(offenders))


@pytest.mark.live_corpus
def test_check_mode_passes_on_the_current_export():
    proc = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "up to date" in proc.stdout, proc.stdout


@pytest.mark.live_corpus
def test_check_mode_fails_on_a_stale_copy(tmp_path):
    """Replayed on the historical state: the tracked file truncated to the 194 records it had."""
    stale = tmp_path / "okf"
    stale.mkdir()
    (stale / "lessons.jsonl").write_text(
        "\n".join(EXPORT.read_text(encoding="utf-8").splitlines()[:194]) + "\n", encoding="utf-8")
    proc = subprocess.run([sys.executable, str(SCRIPT), "--check", "--output", str(stale)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "STALE" in proc.stderr, proc.stderr
    assert "export_okf.py" in proc.stderr, "the message must say how to fix it"


def test_check_mode_reports_a_missing_export_as_missing(tmp_path):
    proc = subprocess.run([sys.executable, str(SCRIPT), "--check", "--output", str(tmp_path)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "does not exist" in proc.stderr, proc.stderr


# ── the writer, so the relation has a mechanism rather than a habit ─────────────────
def test_the_daily_job_regenerates_the_export():
    """#2185's first ask: give the file a writer. Without one this gate would only tell the maintainer that
    the file is stale, which is what the issue was."""
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    steps = next(iter(jobs.values()))["steps"]
    runs = [str(step.get("run") or "") for step in steps]
    assert any("export_okf.py" in run for run in runs), (
        "nothing in update-lessons.yml regenerates data/okf/lessons.jsonl, so it is a tracked file with no "
        "writer again — the state #2185 describes")
    assert any("land_change.py" in run for run in runs), (
        "the regenerated export must land through the self-merging pull request like every other artifact "
        "this job produces, or the work is discarded by the ruleset on main")
    assert "lessons.jsonl" in WORKFLOW.read_text(encoding="utf-8"), (
        "the lander's note should name the file it now lands")


def test_the_floor_is_the_same_one_the_index_builder_warns_with():
    """Two floors would mean the warning and the gate disagree about what 'stale' is."""
    text = (REPO / "scripts" / "build_sag_index.py").read_text(encoding="utf-8")
    assert "COVERAGE_FLOOR" in text and "warn_if_export_is_stale" in text, text[:200]


# ── the writer's own half of the relation ───────────────────────────────────────────
#
# `build_sag_index.py` states the floor for the *reader* (a warning, deliberately not a failure: an old
# checkout is legitimate). The writer had no floor at all — `main()` printed "Skipped N files (no valid
# frontmatter)" and exited 0 — so a corpus that stopped being parsed (the shape of #1726, where CI
# without PyYAML silently degraded the parser for 91% of the corpus) wrote a small file and looked
# successful. `--check` cannot catch it: it re-runs the same `build_records()` in the same working tree
# and compares the result with the file that run just wrote, so a short export agrees with itself and
# passes. Only the relation to the corpus can see it, which is why the writer now carries the same one.
#
# "Short" is worse than "stale": a stale export is the whole corpus as of a date, and this file is what
# `data/sag.db` is built from, with the search path preferring SAG over the complete BM25 index.

def test_the_writer_refuses_a_short_export_before_it_writes(tmp_path, monkeypatch, capsys):
    from scripts import export_okf

    monkeypatch.setattr(export_okf, "build_records",
                        lambda domain_filter=None, corpus_root=None: [{"type": "lesson"}] * 3)
    monkeypatch.setattr(export_okf, "corpus_size", lambda corpus_root=None: 411)
    monkeypatch.setattr(sys, "argv", ["export_okf.py", "--output", str(tmp_path)])

    with pytest.raises(SystemExit) as exit_info:
        export_okf.main()

    assert exit_info.value.code == 1, exit_info.value
    assert not (tmp_path / "lessons.jsonl").exists(), (
        "the guard has to run *before* the write: one that runs afterwards has already replaced the "
        "tracked file the daily job would land, which is the artifact it exists to refuse")
    err = capsys.readouterr().err
    assert "refusing to write" in err and "3 of 411" in err, err


def test_the_floor_sits_where_the_index_builder_states_it():
    import math

    from scripts.export_okf import coverage_shortfall

    total = 1000
    at_floor = math.ceil(total * COVERAGE_FLOOR)
    assert not coverage_shortfall(at_floor, total)[0], "a complete export must not be refused"
    short, why = coverage_shortfall(at_floor - 1, total)
    assert short and f"{at_floor - 1} of {total}" in why, why
    assert coverage_shortfall(0, 0)[0], (
        "an empty corpus cannot produce a complete export — LESSONS_DIR resolving to nothing is a bug in "
        "the caller's environment, not a corpus that shrank")


@pytest.mark.live_corpus
def test_the_writers_denominator_is_the_corpus_this_file_counts():
    """One denominator, or the floor moves without anyone noticing what it moved to."""
    from scripts.export_okf import corpus_size as writer_corpus_size

    assert writer_corpus_size() == corpus_size(), (
        "`export_okf.corpus_size()` and the counter in this file disagree about what the corpus is — the "
        "floor would then be a different fraction in the writer and in the gate")


@pytest.mark.live_corpus
def test_the_writer_still_writes_the_real_export(tmp_path):
    """The other direction: the guard must not block the healthy path the daily job takes."""
    proc = subprocess.run([sys.executable, str(SCRIPT), "--output", str(tmp_path)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    written = (tmp_path / "lessons.jsonl").read_text(encoding="utf-8")
    assert len(written.splitlines()) == len(tracked_records()), (
        f"a fresh export has {len(written.splitlines())} records, the tracked one has "
        f"{len(tracked_records())}\n{proc.stdout}")


def test_a_domain_filter_is_exempt_from_the_floor(tmp_path):
    """`--domain` is partial by construction, so the floor cannot apply to it — and the exemption has to
    be *wired*, not assumed: reading a filtered export as a short one would make the option unusable."""
    proc = subprocess.run([sys.executable, str(SCRIPT), "--domain", "python", "--output", str(tmp_path)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    filtered = [line for line in (tmp_path / "lessons.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()]
    assert 0 < len(filtered) < len(tracked_records()), (
        f"--domain python exported {len(filtered)} of {len(tracked_records())} records — the filter is "
        "not filtering, so this test would not notice the floor being applied to it")
    assert all(json.loads(line)["domain"] == "python" for line in filtered), filtered[:1]
