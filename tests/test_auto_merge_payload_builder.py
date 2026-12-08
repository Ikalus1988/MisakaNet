#!/usr/bin/env python3
"""The payload the auto-merge lane hands its decider — built by the workflow, tested here.

`.github/workflows/auto-merge-lessons.yml` assembles the decision payload in an inline Python
heredoc rather than in jq, so that "the exact same assembly can be replayed offline" (its own
words). Nothing replayed it: the heredoc had no test, and on 2026-12-08 the first real dispatch
after `broken_runs` was added crashed with

    NameError: name 'SHA' is not defined

because the filters compared `r.get("head_sha") == SHA` — a **shell** variable, invisible inside a
quoted heredoc. The held-runs filter had carried the same latent bug since #5618 and never fired:
a head with no `action_required` runs never evaluates its `if`.

So this file runs the real heredoc: it extracts the block from the workflow, executes it against
fixture NDJSON, and asserts what it produced. A shell variable that leaks into the Python, or a
filter that stops filtering, fails here instead of in the lane.
"""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "auto-merge-lessons.yml"
START = "python3 - \"$TMP\" \"$SHA\" <<'PY'"

SHA = "0123456789abcdef0123456789abcdef01234567"
OTHER = "fedcba9876543210fedcba9876543210fedcba98"


def builder_source() -> str:
    """The heredoc body, dedented — the exact program the workflow runs."""
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if START in line)
    body: list[str] = []
    for line in lines[start + 1:]:
        if line.strip() == "PY":
            break
        body.append(line)
    assert body, "the payload builder heredoc is gone — update this test with the workflow"
    return textwrap.dedent("\n".join(body))


def ndjson(rows: list[dict]) -> str:
    return "".join(json.dumps(row) + "\n" for row in rows)


def run_builder(tmp_path: Path) -> dict:
    script = tmp_path / "builder.py"
    script.write_text(builder_source(), encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()

    (work / "pr.json").write_text(json.dumps({
        "labels": [{"name": "auto-merge-lesson"}],
        "draft": False,
        "body": "Adds two lessons.",
    }), encoding="utf-8")
    (work / "files.ndjson").write_text(ndjson([
        {"filename": "lessons/contrib/a.md", "additions": 40, "deletions": 0},
        {"filename": "lessons/index.md", "additions": 1, "deletions": 0},
    ]), encoding="utf-8")
    (work / "checks.ndjson").write_text(ndjson([
        {"name": "gate", "conclusion": "success", "started_at": "2026-12-08T05:00:00Z"},
        {"name": "provenance", "conclusion": "success", "started_at": "2026-12-08T05:00:01Z"},
    ]), encoding="utf-8")
    (work / "reviews.ndjson").write_text(ndjson([
        {"state": "APPROVED", "submitted_at": "2026-12-08T05:01:00Z", "user": {"login": "someone"}},
    ]), encoding="utf-8")
    # One held run on this head, one on another head; one broken run on this head, one on another.
    (work / "held.ndjson").write_text(ndjson([
        {"name": "PR Welcome", "html_url": "https://example.invalid/held-this", "head_sha": SHA},
        {"name": "Not This One", "html_url": "https://example.invalid/held-other", "head_sha": OTHER},
    ]), encoding="utf-8")
    (work / "broken.ndjson").write_text(ndjson([
        {"name": "PR Shape Check", "html_url": "https://example.invalid/broken-this",
         "head_sha": SHA, "conclusion": "startup_failure"},
        {"name": "Finished Fine", "html_url": "https://example.invalid/ok",
         "head_sha": SHA, "conclusion": "success"},
        {"name": "Other Head", "html_url": "https://example.invalid/broken-other",
         "head_sha": OTHER, "conclusion": "startup_failure"},
    ]), encoding="utf-8")

    proc = subprocess.run([sys.executable, str(script), str(work), SHA],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc.returncode == 0, f"the payload builder crashed:\n{proc.stderr[-1500:]}"
    return json.loads((work / "payload.json").read_text(encoding="utf-8"))


def test_the_builder_produces_the_payload_the_decider_expects(tmp_path):
    payload = run_builder(tmp_path)
    assert payload["files"] == ["lessons/contrib/a.md", "lessons/index.md"]
    assert payload["checks"] == {"gate": "success", "provenance": "success"}
    assert payload["labels"] == ["auto-merge-lesson"]
    assert payload["review_state"] == "APPROVED"
    assert payload["draft"] is False


def test_only_the_heads_runs_are_named(tmp_path):
    payload = run_builder(tmp_path)
    assert [run["name"] for run in payload["held_runs"]] == ["PR Welcome"], payload["held_runs"]
    assert [run["name"] for run in payload["broken_runs"]] == ["PR Shape Check"], payload["broken_runs"]
    # Two fields only: this text becomes a public comment.
    assert set(payload["broken_runs"][0]) == {"name", "html_url"}


def test_the_builder_does_not_read_a_shell_variable(tmp_path):
    """The bug this file exists for: `== SHA` is a NameError inside a quoted heredoc.

    Checked on the source as well as by running it — a branch that happens not to be taken (an
    empty `broken.ndjson`, which is what hid this for held runs) would otherwise pass.
    """
    source = builder_source()
    assert "== SHA" not in source, "the builder compares against the shell's $SHA, which Python cannot see"
    assert "sha = sys.argv" in source, "the head sha is not read from argv"


def test_the_payload_builder_is_the_program_the_workflow_runs():
    """A drifted copy in this file would test itself."""
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert START in workflow
    assert 'write_text(json.dumps(payload' in builder_source()
