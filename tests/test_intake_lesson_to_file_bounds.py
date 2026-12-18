#!/usr/bin/env python3
"""Bounds tests for `scripts/intake_lesson_to_file.py` (K2).

Everything the converter writes comes from an untrusted GitHub issue body. These tests pin the three
ways that could escape the file it writes:

* YAML frontmatter injection through `source` / tags / domain / created / title (quotes, backslashes,
  newlines and ASCII control characters);
* path escape through a hostile slug (`../../escape`);
* Windows output hazards: GBK console streams and non-atomic / CRLF writes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import intake_lesson_to_file as conv  # noqa: E402
from scripts import lesson_gate  # noqa: E402

CANONICAL = set(json.loads((REPO / "data" / "domains.json").read_text(encoding="utf-8"))["canonical"])


def base_lesson(**over) -> dict:
    lesson = {
        "number": 101,
        "domain": "devops",
        "title": "npm registry unreachable: pin a mirror",
        "tags": ["npm", "registry", "tls"],
        "content": "## Problem\n\n" + "x" * 120 + "\n",
        "summary_plain": "pnpm failed",
        "trigger": "pnpm failed",
        "verify": "exit 0",
        "source": "dsh",
    }
    lesson.update(over)
    return lesson


def parse(rendered: str) -> dict:
    fm, _ = lesson_gate.parse_frontmatter(rendered)
    assert fm, f"frontmatter did not parse: {rendered!r}"
    block = rendered.split("---", 2)[1]
    loaded = yaml.safe_load(block)
    assert isinstance(loaded, dict)
    return loaded


def test_yq_strips_control_characters_and_collapses_whitespace():
    assert conv.yq("a\x00b\x07c\t d\n e") == "abc d e"
    assert conv.yq("keep \\ and \"") == 'keep \\\\ and \\"'
    # Tab/CR/LF are whitespace, not rejected outright: they collapse to one space.
    assert conv.yq("one\r\ntwo\tthree") == "one two three"


def test_render_escapes_source_tags_and_created_without_yaml_injection():
    evil_source = 'evil"\nstatus: "draft\n\\bad'
    lesson = base_lesson(
        source=evil_source,
        title='title "\x00\x07with control',
        tags=['tag"quote\\slash', "plain"],
        domain='devops"\nstatus: "draft',
    )
    created = '2026-10-31"\nstatus: "draft'
    rendered = conv.render(lesson, created)
    parsed = parse(rendered)

    # No injected keys and the converter's own status wins.
    assert parsed["status"] == "published"
    assert parsed["evidence_level"] == "E1"
    assert "draft" not in parsed
    # Control characters cannot survive into the title.
    assert parsed["title"] == 'title "with control'
    # The source text is preserved as data, escaped, not interpreted.
    assert parsed["provenance"]["source"].startswith('MCP intake (evil" status: "draft \\bad)')
    assert parsed["tags"] == ['tag"quote\\slash', "plain"]
    assert parsed["domain"] == 'devops" status: "draft'
    assert parsed["created"] == '2026-10-31" status: "draft'
    # The rendered frontmatter still exposes exactly one status field.
    assert rendered.count("\nstatus:") == 1


def test_convert_then_render_survives_a_hostile_issue_body():
    body = """**Kind:** lesson_submission
**Source:** evil"quote\\back
**Domain:** devops
**Title:** npm registry unreachable: pin a mirror
## Problem
pnpm failed with ERR_PNPM_META_FETCH_FAIL against registry.npmjs.org.
## Root Cause
The default registry is unreachable with valid certificates from this network.
## Fix
Set registry=https://registry.npmmirror.com in the profile .npmrc.
## Verification
Metadata fetch returns HTTP 200 and the install completes.
**Tags:** npm, registry, tls
"""
    issue = {"number": 101, "title": "[Lesson] npm registry unreachable: pin a mirror", "body": body}
    lesson, notes = conv.convert(issue, CANONICAL)
    assert lesson is not None, notes
    parsed = parse(conv.render(lesson, "2026-10-31"))
    assert parsed["status"] == "published"
    assert 'evil"quote\\back' in parsed["provenance"]["source"]


def test_main_uses_force_utf8_streams_and_survives_a_gbk_console(tmp_path, monkeypatch, capsys):
    class GbkOnlyStream:
        def __init__(self):
            self.encoding = "gbk"
            self.reconfigured = False
            self.chunks: list[str] = []

        def write(self, text: str) -> int:
            text.encode(self.encoding)  # raises UnicodeEncodeError for Hangul under cp936
            self.chunks.append(text)
            return len(text)

        def flush(self) -> None:
            pass

        def reconfigure(self, encoding: str = "utf-8", errors: str = "replace") -> None:
            self.encoding = encoding
            self.reconfigured = True

    stdout, stderr = GbkOnlyStream(), GbkOnlyStream()
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    monkeypatch.setattr(conv, "LESSONS_DIR", tmp_path / "contrib")
    monkeypatch.setattr(conv, "published_titles", lambda: {})

    # Hangul survives slugify (a word character) but is not encodable in GBK, so any print that
    # carries the stem fails unless the streams were switched to UTF-8 first.
    body = """**Kind:** lesson_submission
**Source:** dsh
**Domain:** devops
**Title:** 한글 제목 npm registry unreachable
## Problem
pnpm failed with ERR_PNPM_META_FETCH_FAIL against registry.npmjs.org.
## Root Cause
The default registry is unreachable with valid certificates from this network.
## Fix
Set registry=https://registry.npmmirror.com in the profile .npmrc.
**Tags:** npm, registry, tls
"""
    issues = tmp_path / "issues.json"
    issues.write_text(json.dumps([{"number": 101, "title": "[Lesson] 한글 제목", "body": body}]),
                      encoding="utf-8")
    code = conv.main(["--issues-json", str(issues), "--created", "2026-10-31"])
    assert code == 0
    assert stdout.reconfigured and stderr.reconfigured
    assert stdout.encoding == "utf-8" and stderr.encoding == "utf-8"
    assert any("한글" in chunk for chunk in stdout.chunks)


def test_write_is_atomic_lf_and_leaves_no_temp_files(tmp_path, monkeypatch):
    lessons_dir = tmp_path / "contrib"
    lessons_dir.mkdir()
    monkeypatch.setattr(conv, "LESSONS_DIR", lessons_dir)
    monkeypatch.setattr(conv, "published_titles", lambda: {})
    body = """**Kind:** lesson_submission
**Source:** dsh
**Domain:** devops
**Title:** npm registry unreachable: pin a mirror
## Problem
pnpm failed with ERR_PNPM_META_FETCH_FAIL against registry.npmjs.org.
## Root Cause
The default registry is unreachable with valid certificates from this network.
## Fix
Set registry=https://registry.npmmirror.com in the profile .npmrc.
## Verification
Metadata fetch returns HTTP 200 and the install completes.
**Tags:** npm, registry, tls
"""
    issues = tmp_path / "issues.json"
    issues.write_text(json.dumps([{"number": 101, "title": "[Lesson] title", "body": body}]),
                      encoding="utf-8")
    slugs = tmp_path / "slugs.json"
    code = conv.main(["--issues-json", str(issues), "--write", "--created", "2026-10-31",
                      "--slugs", str(slugs)])
    assert code == 0
    files = sorted(lessons_dir.iterdir())
    assert len(files) == 1 and files[0].suffix == ".md"
    raw = files[0].read_bytes()
    assert b"\r\n" not in raw and raw.endswith(b"\n")
    slug_raw = slugs.read_bytes()
    assert b"\r\n" not in slug_raw and slug_raw.endswith(b"\n")
    assert list(tmp_path.glob("*.tmp")) == []
    assert [p.name for p in lessons_dir.glob("*.tmp")] == []


def test_an_out_of_bounds_slug_is_refused(tmp_path, monkeypatch):
    lessons_root = tmp_path / "lessons"
    lessons_dir = lessons_root / "contrib"
    lessons_dir.mkdir(parents=True)
    monkeypatch.setattr(conv, "LESSONS_DIR", lessons_dir)
    monkeypatch.setattr(conv, "published_titles", lambda: {})
    monkeypatch.setattr(conv, "slugify", lambda title, number: "../escape")
    body = """**Kind:** lesson_submission
**Source:** dsh
**Domain:** devops
**Title:** npm registry unreachable: pin a mirror
## Problem
pnpm failed with ERR_PNPM_META_FETCH_FAIL against registry.npmjs.org.
## Root Cause
The default registry is unreachable with valid certificates from this network.
## Fix
Set registry=https://registry.npmmirror.com in the profile .npmrc.
## Verification
Metadata fetch returns HTTP 200 and the install completes.
**Tags:** npm, registry, tls
"""
    issues = tmp_path / "issues.json"
    issues.write_text(json.dumps([{"number": 101, "title": "[Lesson] title", "body": body}]),
                      encoding="utf-8")
    slugs = tmp_path / "slugs.json"
    code = conv.main(["--issues-json", str(issues), "--write", "--created", "2026-10-31",
                      "--slugs", str(slugs)])
    assert code == 0
    assert not (lessons_root / "escape.md").exists()
    assert list(lessons_dir.glob("*.md")) == []
    assert json.loads(slugs.read_text(encoding="utf-8")) == {}
