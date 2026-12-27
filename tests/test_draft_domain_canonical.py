"""Watcher and harvester drafts must carry a canonical domain (scan 2026-12-27, B4).

Both producers wrote `domain: "general"`, which is absent from `data/domains.json`
(canonical and aliases), so `lesson_gate` rejected every generated draft for a reason
unrelated to its content. These tests read the real vocabulary file instead of copying
constants, and check both inferred and explicitly supplied domains.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from misakanet.cli import harvest  # noqa: E402
from misakanet.watcher import extract_lesson_draft  # noqa: E402
from scripts import lesson_gate  # noqa: E402

VOCAB = json.loads((REPO / "data" / "domains.json").read_text(encoding="utf-8"))
CANONICAL = set(VOCAB["canonical"])
ALIASES = dict(VOCAB.get("aliases") or {})


def _frontmatter(draft: str) -> dict:
    match = re.search(r"^---\n(.*?)\n---", draft, re.MULTILINE | re.DOTALL)
    assert match, f"no frontmatter in draft:\n{draft}"
    return json.loads(match.group(1))


def _failure(line: str, context: list[str] | None = None) -> dict:
    return {
        "line_no": 1,
        "line": line,
        "context": context if context is not None else [line],
        "pattern": "error",
    }


def _harvest_domain(tmp_path: Path, capsys, text: str, **kwargs) -> str:
    log = tmp_path / "run.log"
    log.write_text(text, encoding="utf-8")
    harvest.harvest_from_file(str(log), **kwargs)
    out = capsys.readouterr().out
    match = re.search(r"^---\n(.*?)\n---$", out, re.MULTILINE | re.DOTALL)
    assert match, f"no frontmatter in harvest output:\n{out}"
    return json.loads(match.group(1))["domain"]


def test_watcher_default_domain_is_canonical_and_not_general():
    draft = extract_lesson_draft(
        "/tmp/generic-error.md",
        "content",
        [_failure("something error happened")],
    )
    domain = _frontmatter(draft)["domain"]
    assert domain in CANONICAL, f"watcher emitted non-canonical domain {domain!r}"
    assert domain in lesson_gate.allowed_domains()
    assert domain != "general"
    assert "general" not in CANONICAL


def test_watcher_infers_a_canonical_specific_domain():
    draft = extract_lesson_draft(
        "/tmp/py-error.md",
        "content",
        [_failure("Traceback (most recent call last):\nModuleNotFoundError: No module named 'x'")],
    )
    domain = _frontmatter(draft)["domain"]
    assert domain == "python", domain
    assert domain in CANONICAL


def test_watcher_explicit_domain_is_normalized_and_alias_mapped():
    for passed, expected in [
        ("security", "security"),
        ("ops", "devops"),
        (" web ", "frontend"),
    ]:
        if passed.strip().lower() in ALIASES:
            expected = ALIASES[passed.strip().lower()]
        draft = extract_lesson_draft(
            "/tmp/x.md", "content", [_failure("error happened")], domain=passed
        )
        domain = _frontmatter(draft)["domain"]
        assert domain == expected, f"{passed!r} -> {domain!r}, expected {expected!r}"
        assert domain in CANONICAL


def test_watcher_unknown_explicit_domain_falls_back_to_canonical():
    draft = extract_lesson_draft(
        "/tmp/x.md", "content", [_failure("error happened")], domain="totally-made-up"
    )
    domain = _frontmatter(draft)["domain"]
    assert domain in CANONICAL, domain
    assert domain != "totally-made-up"


def test_harvest_domain_is_canonical_and_not_general(tmp_path, capsys):
    domain = _harvest_domain(
        tmp_path, capsys,
        "INFO start\nerror: something failed during the build\n",
    )
    assert domain in CANONICAL, f"harvester emitted non-canonical domain {domain!r}"
    assert domain in lesson_gate.allowed_domains()
    assert domain != "general"


def test_harvest_infers_a_canonical_specific_domain(tmp_path, capsys):
    domain = _harvest_domain(
        tmp_path, capsys,
        "Traceback (most recent call last):\nModuleNotFoundError: No module named 'x'\n",
    )
    assert domain == "python", domain
    assert domain in CANONICAL


def test_harvest_explicit_domain_is_normalized_and_alias_mapped(tmp_path, capsys):
    assert _harvest_domain(tmp_path, capsys, "error: build failed\n", domain="ops") == ALIASES.get("ops", "devops")
    assert _harvest_domain(tmp_path, capsys, "error: build failed\n", domain="security") == "security"
    assert _harvest_domain(tmp_path, capsys, "error: build failed\n", domain="totally-made-up") in CANONICAL


def test_generated_drafts_do_not_fail_the_gate_for_domain(tmp_path, capsys):
    """The domain check is the one these drafts can satisfy; no 'canonical vocabulary' error."""
    watcher_draft = extract_lesson_draft(
        tmp_path / "crash-log.md", "content", [_failure("error happened")]
    )
    watcher_file = tmp_path / "watcher-draft.md"
    watcher_file.write_text(watcher_draft, encoding="utf-8")
    domain_errors = [e for e in lesson_gate.validate_file(watcher_file) if "canonical vocabulary" in e]
    assert not domain_errors, domain_errors

    _harvest_domain(tmp_path, capsys, "error: build failed\n")

    canonical = lesson_gate.allowed_domains()
    assert canonical == CANONICAL
