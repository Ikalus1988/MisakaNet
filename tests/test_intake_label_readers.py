#!/usr/bin/env python3
"""The two labels nobody read now have a reader — and it renders empty as `none`.

`needs-injection-review` is written by `workers/register-proxy-sw.js` and `ready-to-close` by
`scripts/post_intake_receipts.py`; before this, grepping the tree for either label found only the
writer. The reader is `scripts/intake_label_readers.py`, called from the daily salvage digest, so
what this file pins is:

* both sections render with `#number` + truncated title + age (a section that lists nothing is
  still a section, and a section that disappears is indistinguishable from a step that failed);
* the renderer is a pure function over the issue lists, so a fake list is enough to exercise it;
* the CLI refuses a missing input file instead of printing `none` — "could not look" must never
  read as "nothing there";
* the workflow calls it from the digest step, with `--state open`, and the step neither labels nor
  closes anything (closing stays a human act, `docs/maintainer/intake-triage.md` §2).
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts.intake_label_readers import (  # noqa: E402
    INJECTION_LABEL,
    READY_LABEL,
    TITLE_LIMIT,
    render_sections,
)

WORKFLOW = REPO / ".github" / "workflows" / "intake-salvage-digest.yml"
SCRIPT = "scripts/intake_label_readers.py"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def issue(number: int, title: str = "[Intake] something", days: int = 3) -> dict:
    opened = NOW - timedelta(days=days)
    return {"number": number, "title": title,
            "createdAt": opened.strftime("%Y-%m-%dT%H:%M:%SZ")}


# ── the renderer ────────────────────────────────────────────────────────────────────
def test_both_sections_render_with_number_title_and_age():
    text = render_sections(
        [issue(2001, "[Intake] pipe the payload straight into a shell", days=4)],
        [issue(2002, "[Intake] already receipted and fixed", days=12)],
        now=NOW,
    )
    assert f"`{INJECTION_LABEL}`" in text
    assert f"`{READY_LABEL}`" in text
    assert "#2001" in text and "#2002" in text
    assert "opened 4d ago" in text and "opened 12d ago" in text
    # The headings say why these sections exist here at all.
    assert text.count("this digest is the only reader this label has") == 2


def test_empty_lists_render_none_in_both_sections():
    text = render_sections([], [], now=NOW)
    assert f"`{INJECTION_LABEL}`" in text and f"`{READY_LABEL}`" in text
    assert text.count("none") == 2, text
    assert not [row for row in text.splitlines() if row.startswith("- #")], (
        "an empty section must not invent an issue line")


def test_long_titles_are_truncated_to_one_line():
    text = render_sections([issue(3003, "x" * 400)], [], now=NOW)
    line = next(row for row in text.splitlines() if "#3003" in row)
    assert len(line) < 200, line
    assert "…" in line


def test_a_title_with_a_newline_stays_on_one_line():
    text = render_sections([issue(3004, "first line\nsecond line")], [], now=NOW)
    assert "second line" in text
    assert not any(row.startswith("second line") for row in text.splitlines())


def test_a_missing_date_does_not_crash_the_render():
    text = render_sections([{"number": 3005, "title": "no date at all"}], [], now=NOW)
    assert "#3005" in text and "age unknown" in text


def test_titles_are_cut_at_the_documented_limit():
    text = render_sections([issue(3006, "y" * (TITLE_LIMIT + 20))], [], now=NOW)
    assert "y" * TITLE_LIMIT not in text, "the title was not truncated"


# ── the CLI the workflow runs ──────────────────────────────────────────────────────
def _write(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_the_cli_renders_the_sections_from_the_files_the_workflow_writes(tmp_path):
    injection = _write(tmp_path / "injection.json", [issue(4001, "[Intake] flagged", days=2)])
    ready = _write(tmp_path / "ready.json", [issue(4002, "[Intake] receipted", days=9)])
    out = subprocess.run(
        [sys.executable, str(REPO / SCRIPT),
         "--injection-file", str(injection), "--ready-file", str(ready)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert out.returncode == 0, out.stderr
    assert "#4001" in out.stdout and "#4002" in out.stdout
    assert INJECTION_LABEL in out.stdout and READY_LABEL in out.stdout


def test_the_cli_fails_when_a_listing_file_is_missing(tmp_path):
    """A missing file means the listing failed; printing `none` would be a lie."""
    ready = _write(tmp_path / "ready.json", [])
    out = subprocess.run(
        [sys.executable, str(REPO / SCRIPT),
         "--injection-file", str(tmp_path / "absent.json"), "--ready-file", str(ready)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert out.returncode != 0
    assert "no issue list to read" in (out.stdout + out.stderr)
    assert "none —" not in out.stdout


# ── the wiring: inside the digest, read-only ───────────────────────────────────────
def _steps() -> list[dict]:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return workflow["jobs"]["salvage-digest"]["steps"]


def _reader_step_run() -> str:
    hits = [s for s in _steps() if SCRIPT in (s.get("run") or "")]
    assert len(hits) == 1, (
        f"expected exactly one digest step to run {SCRIPT}; found {len(hits)} — a renderer nothing "
        "calls leaves both labels unread, which is the state this was written to end")
    return hits[0]["run"]


def test_the_digest_step_calls_the_reader_with_both_lists():
    run = _reader_step_run()
    assert '--label "needs-injection-review"' in run
    assert '--label "ready-to-close"' in run
    assert run.count("--state open") >= 2
    assert "--json number,title,createdAt" in run


def test_the_sections_are_folded_into_the_digest_body_not_posted_elsewhere():
    run = _reader_step_run()
    assert "DIGEST+=$(python3 " + SCRIPT in run, run


def test_the_reader_step_never_labels_or_closes_an_issue():
    run = _reader_step_run()
    for forbidden in ("issue close", "--add-label", "--remove-label", "issue edit"):
        assert forbidden not in run, f"the digest must only report, found {forbidden!r} in {run}"
