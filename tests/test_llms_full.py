#!/usr/bin/env python3
"""docs/llms-full.txt is generated, complete, and every URL has a local target.

Why this exists (2026-12-28)
----------------------------
The published full page index (`docs/llms-full.txt`, advertised by
`docs/.well-known/agent.json` `endpoints.llmsFull` and `docs/.well-known/api-catalog`) was
hand-maintained once and then left to rot: it claimed `## Lessons (205)` while `data/lessons.json`
held 1381 lessons, and 88 of its 205 lesson URLs pointed at page directories that did not exist.
There was no generator, no check, and no CI caller.

These tests pin both halves of the fix:
* the repository's committed file equals what the generator derives from `data/lessons.json` +
  the pinned page slugs, and every lesson URL resolves to `docs/lessons/<slug>/index.html`;
* the gate can actually go red — a fake root whose page is deleted, or whose heading count is
  edited, is reported by the library check and by the CLI (`--check` exits 1).
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import build_llms_full as blf  # noqa: E402
from scripts import sync_lesson_count as slc  # noqa: E402

SCRIPT = REPO / "scripts" / "build_llms_full.py"
LESSON_LINE = blf._BULLET


def _write_lesson_page(root: Path, slug: str) -> None:
    page = root / "docs" / "lessons" / slug / "index.html"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("<!doctype html><title>fixture</title>", encoding="utf-8")


def _fake_root(tmp_path: Path, lessons: list[dict], slugs: dict[str, str]) -> Path:
    root = tmp_path / "root"
    (root / "data").mkdir(parents=True)
    (root / "docs" / "lessons").mkdir(parents=True)
    (root / "data" / "lessons.json").write_text(
        json.dumps(lessons, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "generator": "fixture",
        "slugs": slugs,
        "titles": {lesson["id"]: lesson["title"] for lesson in lessons},
    }
    (root / "docs" / ".generated-pages.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    for slug in slugs.values():
        _write_lesson_page(root, slug)
    for slug in blf.SECTION_SLUGS:
        section = root / "docs" / slug / "index.html"
        section.parent.mkdir(parents=True, exist_ok=True)
        section.write_text("<!doctype html><title>section</title>", encoding="utf-8")
    # One real guide, one excluded doc: the generator discovers docs/*.md minus NON_GUIDE_DOCS.
    (root / "docs" / "guide-one.md").write_text("# Guide one\n", encoding="utf-8")
    (root / "docs" / "CI.md").write_text("# CI\n", encoding="utf-8")
    return root


def _two_lesson_root(tmp_path: Path) -> Path:
    lessons = [
        {"id": "alpha", "title": "Alpha Lesson"},
        {"id": "bravo", "title": "Bravo Lesson"},
    ]
    return _fake_root(tmp_path, lessons, {"alpha": "alpha-lesson", "bravo": "bravo-lesson"})


# ── the repository gate ──────────────────────────────────────────────────────────────────────────

@pytest.mark.live_corpus
def test_repo_llms_full_matches_generator_and_every_url_resolves():
    canonical = slc.canonical_count(REPO)
    assert blf.problems(REPO) == [], (
        "docs/llms-full.txt is stale or points at local pages that do not exist")
    text = (REPO / "docs/llms-full.txt").read_text(encoding="utf-8")
    assert text == blf.render(REPO)
    assert f"## Lessons ({canonical})" in text

    lesson_lines = [line for line in text.splitlines() if line.startswith("- [Lesson:")]
    assert len(lesson_lines) == canonical, (
        f"{len(lesson_lines)} lesson bullets for {canonical} canonical lessons")
    parsed = []
    for line in lesson_lines:
        match = LESSON_LINE.match(line)
        assert match, f"malformed lesson bullet: {line[:120]!r}"
        kind, label, url = match.groups()
        assert kind == "Lesson"
        assert url.startswith(f"{blf.SITE_URL}/lessons/") and url.endswith("/")
        segment = url[len(f"{blf.SITE_URL}/lessons/"):-1]
        slug = urllib.parse.unquote(segment)
        assert slug == label
        assert (REPO / "docs" / "lessons" / slug / "index.html").is_file(), (
            f"lesson URL has no local page: {url}")
        parsed.append(slug)
    assert len(parsed) == len(set(parsed)) == canonical

    # Non-ASCII page slugs exist and are emitted as raw UTF-8 (the same form as the page
    # directory, canonical links and sitemap.xml); they must round-trip through URL decoding.
    assert any(any(ord(ch) > 127 for ch in slug) for slug in parsed), (
        "fixture drift: expected at least one non-ASCII lesson slug in the corpus")
    for slug in parsed:
        assert urllib.parse.unquote(urllib.parse.quote(slug, safe="/")) == slug


# ── generator derives counts, never a literal ───────────────────────────────────────────────────

def test_generator_derives_the_heading_count_from_the_fake_corpus(tmp_path):
    root = _two_lesson_root(tmp_path)
    rendered = blf.render(root)
    assert "## Lessons (2)" in rendered
    assert "## Guides & articles (1)" in rendered
    assert "- [Guide: guide-one](https://misakanet.org/guide-one/)" in rendered
    assert "- [Guide: CI]" not in rendered, "NON_GUIDE_DOCS stopped excluding CI.md"
    assert blf.sync(root) is True
    assert blf.sync(root) is False, "second sync rewrote an unchanged file"
    assert blf.problems(root) == []


def test_generator_count_tracks_corpus_changes(tmp_path):
    root = _two_lesson_root(tmp_path)
    assert blf.sync(root) is True
    lessons = json.loads((root / "data" / "lessons.json").read_text(encoding="utf-8"))
    lessons.append({"id": "charlie", "title": "Charlie Lesson"})
    (root / "data" / "lessons.json").write_text(
        json.dumps(lessons, ensure_ascii=False), encoding="utf-8")
    manifest = json.loads(
        (root / "docs" / ".generated-pages.json").read_text(encoding="utf-8"))
    manifest["slugs"]["charlie"] = "charlie-lesson"
    manifest["titles"]["charlie"] = "Charlie Lesson"
    (root / "docs" / ".generated-pages.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    _write_lesson_page(root, "charlie-lesson")

    rendered = blf.render(root)
    assert "## Lessons (3)" in rendered
    assert "charlie-lesson" in rendered


# ── positive + negative controls on the gate ────────────────────────────────────────────────────

def test_deleting_one_lesson_page_turns_the_gate_red(tmp_path):
    root = _two_lesson_root(tmp_path)
    assert blf.sync(root) is True
    assert blf.problems(root) == []

    victim = root / "docs" / "lessons" / "alpha-lesson" / "index.html"
    victim.unlink()
    issues = blf.problems(root)
    assert any("alpha-lesson" in issue and "no local page" in issue for issue in issues), issues

    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--check", "--root", str(root)],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "alpha-lesson" in proc.stderr


def test_editing_the_heading_count_or_a_lesson_url_turns_the_gate_red(tmp_path):
    root = _two_lesson_root(tmp_path)
    assert blf.sync(root) is True
    text = (root / "docs" / "llms-full.txt").read_text(encoding="utf-8")

    wrong_count = text.replace("## Lessons (2)", "## Lessons (205)", 1)
    issues = blf.problems(root, text=wrong_count)
    assert any("Lessons heading says 205" in issue for issue in issues), issues

    dead_url = text.replace("/lessons/alpha-lesson/", "/lessons/ghost-page/", 1)
    issues = blf.problems(root, text=dead_url)
    assert any("ghost-page" in issue and "no local page" in issue for issue in issues), issues

    wrong_bullet_count = text.replace(
        "- [Lesson: bravo-lesson](https://misakanet.org/lessons/bravo-lesson/)\n", "", 1)
    issues = blf.problems(root, text=wrong_bullet_count)
    assert any("disagrees with 1 listed item" in issue for issue in issues), issues


def test_reference_guides_and_sections_resolve_without_false_positives(tmp_path):
    root = _two_lesson_root(tmp_path)
    assert blf.sync(root) is True
    assert blf.problems(root) == []

    # A hand-written HTML reference page that is not a guide does not make the gate complain.
    other = root / "docs" / "insights" / "report.html"
    other.parent.mkdir(parents=True)
    other.write_text("<!doctype html><title>report</title>", encoding="utf-8")
    assert blf.problems(root, text=blf.render(root)) == []

    # A guide source can be either docs/<slug>.md (discovered) or docs/<slug>/index.html (resolved
    # for a link the document already carries); adding one guide file updates the derived count.
    alt = root / "docs" / "guide-two.md"
    alt.write_text("# Guide two\n", encoding="utf-8")
    assert blf._resolve_guide(root, "guide-one") and blf._resolve_guide(root, "guide-two")
    dir_only = root / "docs" / "dir-guide" / "index.html"
    dir_only.parent.mkdir(parents=True)
    dir_only.write_text("<!doctype html><title>dir guide</title>", encoding="utf-8")
    assert blf._resolve_guide(root, "dir-guide")
    assert blf.sync(root) is True
    assert "## Guides & articles (2)" in blf.render(root)
    assert blf.problems(root) == []

    # Removing a guide source while the document still links it is a dead target.
    (root / "docs" / "guide-one.md").unlink()
    issues = blf.problems(root, text=(root / "docs" / "llms-full.txt").read_text(encoding="utf-8"))
    assert any("guide-one" in issue and "no local source page" in issue for issue in issues), issues


@pytest.mark.live_corpus
def test_cli_check_passes_on_this_repo():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stdout + proc.stderr


# ── wiring + advertised path ────────────────────────────────────────────────────────────────────

@pytest.mark.live_corpus
def test_agent_surfaces_advertise_the_generated_served_path():
    expected = "https://misakanet.org/llms-full.txt"
    agent = json.loads(
        (REPO / "docs" / ".well-known" / "agent.json").read_text(encoding="utf-8"))
    assert agent["endpoints"]["llmsFull"] == expected
    catalog = (REPO / "docs" / ".well-known" / "api-catalog").read_text(encoding="utf-8")
    assert expected in catalog
    # The URL path maps to the generated file under docs/ (the Workers static-assets root).
    assert f"{blf.SITE_URL}/{blf.OUTPUT.name}" == expected
    assert blf.OUTPUT == Path("docs") / "llms-full.txt"
    assert (REPO / blf.OUTPUT).is_file()


def test_the_generator_and_check_are_wired_into_the_gates():
    sys.path.insert(0, str(REPO / "scripts" / "ci"))
    import check_dist_diff as cdd  # noqa: PLC0415

    assert "docs/llms-full.txt" in cdd.MAIN_SIDE, (
        "llms-full is a main-side generated file; lesson PRs must not be allowed to leave it stale")
    for workflow in (".github/workflows/docs.yml", ".github/workflows/pr-checks.yml"):
        text = (REPO / workflow).read_text(encoding="utf-8")
        assert "scripts/build_llms_full.py --check" in text, (
            f"{workflow} does not run the llms-full gate")
    updater = (REPO / "scripts" / "update_lessons_json.py").read_text(encoding="utf-8")
    assert "refresh_llms_full" in updater, (
        "update_lessons_json no longer refreshes docs/llms-full.txt with the corpus")
