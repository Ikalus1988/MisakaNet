#!/usr/bin/env python3
"""`misakanet tombstone validate|draft` — the local half of the crash pipeline.

The validator is the executable form of `docs/tombstone-protocol.schema.json`: the wheel cannot ship
`jsonschema` (stdlib-only by design), so the rules live in `misakanet/tombstone.py`. The cross-check
below feeds the same payloads through both and is what keeps them from drifting.

`draft` shares `misakanet.tombstone_render` with `scripts/tombstone_to_draft.py`, so `--dry-run`
works from an installed wheel with no checkout, `--out DIR` writes safely without overwriting, and
only the checkout-writing path still needs `MISAKANET_REPO` / a repository checkout.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from misakanet.cli import tombstone as cli  # noqa: E402
from misakanet.tombstone import validate_payload  # noqa: E402

VALID = {
    "schemaVersion": 1,
    "reason": "process_crash",
    "timestamp": "2026-11-09T00:00:00.000Z",
    "pid": 42,
    "message": "boom",
    "exit_code": 1,
}
SCHEMA = json.loads((REPO / "docs" / "tombstone-protocol.schema.json").read_text(encoding="utf-8"))


def write(tmp_path, payload) -> str:
    path = tmp_path / "tombstone.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def snapshot(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}


def dry_run_body(stdout: str) -> str:
    marker = "=" * 60 + "\n"
    inner = stdout.split(marker, 1)[1].rsplit(marker, 1)[0]
    # `print(body)` adds one newline after the body's own trailing newline.
    return inner[:-1] if inner.endswith("\n") else inner


def test_a_valid_tombstone_passes(tmp_path, capsys):
    assert cli.main(["validate", write(tmp_path, VALID)]) == cli.EXIT_OK
    assert "valid tombstone v1" in capsys.readouterr().out


def test_validate_reads_stdin(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps(VALID)))
    assert cli.main(["validate", "-"]) == cli.EXIT_OK


@pytest.mark.parametrize("broken, needle", [
    ({"reason": "gpu_exploded"}, "reason"),
    ({"timestamp": "yesterday"}, "ISO 8601"),
    ({"pid": -1}, "pid"),
    ({"message": "x" * 501}, "message"),
    ({"schemaVersion": 2}, "schemaVersion"),
])
def test_broken_payloads_name_the_field(tmp_path, capsys, broken, needle):
    payload = {**VALID, **broken}
    assert cli.main(["validate", write(tmp_path, payload)]) == cli.EXIT_INVALID
    assert needle in capsys.readouterr().err


def test_a_missing_required_field_is_named(tmp_path, capsys):
    payload = {k: v for k, v in VALID.items() if k != "pid"}
    assert cli.main(["validate", write(tmp_path, payload)]) == cli.EXIT_INVALID
    assert "missing required field: pid" in capsys.readouterr().err


def test_the_validator_and_the_json_schema_agree():
    jsonschema = pytest.importorskip("jsonschema", reason="the schema cross-check needs the dev dependency")
    validator = jsonschema.Draft7Validator(SCHEMA, format_checker=jsonschema.FormatChecker())
    cases = [
        VALID,
        {k: v for k, v in VALID.items() if k != "reason"},
        {**VALID, "reason": "gpu_exploded"},
        {**VALID, "timestamp": "yesterday"},
        {**VALID, "pid": -1},
        {**VALID, "pid": True},
        {**VALID, "message": "x" * 501},
        {**VALID, "schemaVersion": 2},
        {**VALID, "exit_code": 999},
        {"reason": "killed_by_SIGKILL", "timestamp": "2026-11-10T08:00:00+08:00", "pid": 0},
        {"reason": "uncaught_exception", "timestamp": "2026-11-10T08:00:00Z", "pid": 1, "unknown": "allowed"},
    ]
    for payload in cases:
        assert (not validate_payload(payload)) == validator.is_valid(payload), payload


def test_draft_dry_run_works_without_a_checkout(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MISAKANET_REPO", raising=False)
    monkeypatch.chdir(tmp_path)  # no scripts/ up from here (tmp_path is not under the checkout)
    source = write(tmp_path, VALID)
    before = snapshot(tmp_path)

    assert cli.main(["draft", source, "--dry-run"]) == cli.EXIT_OK
    captured = capsys.readouterr()

    assert "[DRY RUN] 将生成: draft-" in captured.out
    assert "## Problem" in captured.out
    assert "## Root Cause" in captured.out
    assert "## Solution" in captured.out
    assert "## Verification" in captured.out
    assert '"evidence_level": "E0"' in captured.out
    assert '"status": "draft"' in captured.out
    assert '"tombstone_hash":' in captured.out
    assert '"tombstone_ref":' in captured.out
    assert "needs a MisakaNet checkout" not in captured.err
    assert "Traceback" not in captured.err
    assert snapshot(tmp_path) == before, "dry-run wrote files"


def test_draft_stdin_dry_run_works_without_a_checkout(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MISAKANET_REPO", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps(VALID)))
    before = snapshot(tmp_path)

    assert cli.main(["draft", "-", "--dry-run"]) == cli.EXIT_OK
    assert "## Problem" in capsys.readouterr().out
    assert snapshot(tmp_path) == before


def test_draft_without_checkout_still_refuses_a_real_write(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MISAKANET_REPO", raising=False)
    monkeypatch.chdir(tmp_path)
    source = write(tmp_path, VALID)
    before = snapshot(tmp_path)

    assert cli.main(["draft", source]) == cli.EXIT_USAGE
    err = capsys.readouterr().err
    assert "needs a MisakaNet checkout" in err
    assert "--dry-run" in err
    assert "--out" in err
    assert snapshot(tmp_path) == before


def test_draft_out_writes_body_and_never_overwrites(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MISAKANET_REPO", raising=False)
    monkeypatch.chdir(tmp_path)
    source = write(tmp_path, VALID)
    outdir = tmp_path / "out"

    assert cli.main(["draft", source, "--dry-run"]) == cli.EXIT_OK
    dry_out = capsys.readouterr().out
    body = dry_run_body(dry_out)
    filename = dry_out.splitlines()[0].split(": ", 1)[1].strip()

    assert cli.main(["draft", source, "--out", str(outdir)]) == cli.EXIT_OK
    written = outdir / filename
    assert written.is_file()
    assert written.read_text(encoding="utf-8") == body
    assert str(written) in capsys.readouterr().out

    original = written.read_text(encoding="utf-8")
    assert cli.main(["draft", source, "--out", str(outdir)]) == cli.EXIT_USAGE
    err = capsys.readouterr().err
    assert "refusing to overwrite" in err
    assert written.read_text(encoding="utf-8") == original
    assert [p.name for p in outdir.iterdir()] == [filename]


@pytest.mark.parametrize("bad_out", ["", "bad\x00path", "a/../b"])
def test_draft_out_rejects_invalid_paths(tmp_path, monkeypatch, capsys, bad_out):
    monkeypatch.delenv("MISAKANET_REPO", raising=False)
    monkeypatch.chdir(tmp_path)
    source = write(tmp_path, VALID)
    before = snapshot(tmp_path)

    assert cli.main(["draft", source, "--out", bad_out]) == cli.EXIT_USAGE
    assert capsys.readouterr().err.strip()
    assert snapshot(tmp_path) == before
    assert not (tmp_path / "a").exists()
    assert not (tmp_path / "b").exists()


def test_draft_out_rejects_an_existing_file(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MISAKANET_REPO", raising=False)
    monkeypatch.chdir(tmp_path)
    source = write(tmp_path, VALID)
    existing = tmp_path / "not-a-dir"
    existing.write_text("keep", encoding="utf-8")

    assert cli.main(["draft", source, "--out", str(existing)]) == cli.EXIT_USAGE
    assert "not a directory" in capsys.readouterr().err
    assert existing.read_text(encoding="utf-8") == "keep"


def test_draft_with_checkout_writes_lessons_drafts(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "tombstone_to_draft.py").write_text("# checkout marker\n", encoding="utf-8")
    monkeypatch.setenv("MISAKANET_REPO", str(repo))
    monkeypatch.chdir(tmp_path)
    source = write(tmp_path, VALID)

    assert cli.main(["draft", source, "--dry-run"]) == cli.EXIT_OK
    dry_out = capsys.readouterr().out
    body = dry_run_body(dry_out)
    filename = dry_out.splitlines()[0].split(": ", 1)[1].strip()

    assert cli.main(["draft", source]) == cli.EXIT_OK
    target = repo / "lessons" / "drafts" / filename
    assert target.is_file()
    assert target.read_text(encoding="utf-8") == body
    assert str(target) in capsys.readouterr().out

    original = target.read_text(encoding="utf-8")
    assert cli.main(["draft", source]) == cli.EXIT_USAGE
    assert "refusing to overwrite" in capsys.readouterr().err
    assert target.read_text(encoding="utf-8") == original


def test_draft_dry_run_takes_priority_over_out(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MISAKANET_REPO", raising=False)
    monkeypatch.chdir(tmp_path)
    source = write(tmp_path, VALID)
    outdir = tmp_path / "never-created"

    assert cli.main(["draft", source, "--dry-run", "--out", str(outdir)]) == cli.EXIT_OK
    assert "## Problem" in capsys.readouterr().out
    assert not outdir.exists()


def test_an_invalid_payload_is_refused_before_drafting(tmp_path, capsys):
    payload = {**VALID, "reason": "gpu_exploded"}
    assert cli.main(["draft", write(tmp_path, payload)]) == cli.EXIT_INVALID
    assert "invalid tombstone v1" in capsys.readouterr().err


def test_draft_reports_a_missing_or_unreadable_source(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MISAKANET_REPO", raising=False)
    monkeypatch.chdir(tmp_path)
    assert cli.main(["draft", str(tmp_path / "missing.json"), "--dry-run"]) == cli.EXIT_USAGE
    assert "cannot read" in capsys.readouterr().err
