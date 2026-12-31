"""MCP Resources for MisakaNet server."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from . import _config
from ._config import REPO_ROOT

# Directories under ``lessons/`` that hold unpublished drafts. They stay out of
# the public resource surface even though canonical_lessons() would discover
# them as content directories (see docs/mcp.md: drafts are excluded).
_DRAFT_DIR_NAMES = frozenset({"draft", "drafts"})
MAX_LESSON_ID_LENGTH = 1024

RESOURCES = [
    {
        "uri": "misaka://lessons/index",
        "name": "Lessons Index",
        "description": "Browse all published lessons (core + contrib) with metadata",
        "mimeType": "application/json",
    },
    {
        "uri": "misaka://protocol/overview",
        "name": "Protocol Overview",
        "description": (
            "failure-memory protocol configuration (trust tiers, rings, scoring)"
        ),
        "mimeType": "application/json",
    },
    {
        "uri": "misaka://docs/readme",
        "name": "README",
        "description": "Project overview, quickstart, and integration guide",
        "mimeType": "text/markdown",
    },
    {
        "uri": "misaka://docs/faq",
        "name": "Troubleshooting FAQ",
        "description": "Common issues and solutions for MisakaNet users",
        "mimeType": "text/markdown",
    },
    {
        "uri": "misaka://docs/changelog",
        "name": "Changelog",
        "description": "Latest release notes and version history",
        "mimeType": "text/markdown",
    },
    {
        "uri": "misakanet://lessons/{id}",
        "name": "Lesson by ID",
        "description": "Full lesson content and metadata by lesson ID",
        "mimeType": "application/json",
    },
    {
        "uri": "misakanet://domains",
        "name": "Domain List",
        "description": "List all knowledge domains with lesson counts",
        "mimeType": "application/json",
    },
]


def _canonical_lesson_files() -> list[Path]:
    """Canonical (deduped) lesson files, minus unpublished draft directories.

    This is the single source of truth for every lesson-shaped resource: the
    index, lesson-by-id lookup, and domain counts all see the same set.
    """
    from misakanet.lesson_index import canonical_lessons

    lessons_root = _config.local_corpus_root(REPO_ROOT) / "lessons"
    files: list[Path] = []
    for f in canonical_lessons(lessons_root):
        try:
            rel = f.relative_to(lessons_root)
        except ValueError:
            continue
        parents = {part.lower() for part in rel.parts[:-1]}
        if parents & _DRAFT_DIR_NAMES:
            continue
        files.append(f)
    return files


def _parse_frontmatter(text: str) -> dict:
    """Parse simple top-level scalar YAML frontmatter fields."""
    meta: dict = {}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return meta
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if not line or line[0].isspace() or ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].strip()
        meta[key] = value
    return meta


def _extract_title(text: str, meta: dict, fallback: str) -> str:
    title = (meta.get("title") or "").strip()
    if title:
        return title
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            heading = stripped[2:].strip()
            if heading:
                return heading
    return fallback


def _is_valid_lesson_id(lesson_id: str) -> bool:
    if not isinstance(lesson_id, str):
        return False
    if not lesson_id or len(lesson_id) > MAX_LESSON_ID_LENGTH:
        return False
    if lesson_id in (".", "..") or ".." in lesson_id:
        return False
    if "/" in lesson_id or "\\" in lesson_id:
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in lesson_id):
        return False
    return True


def handle_resources_list() -> list:
    """Return available resources."""
    return RESOURCES


def handle_resources_read(uri: str) -> dict:
    """Read a resource by URI."""
    if not isinstance(uri, str):
        return {"error": "Invalid resource URI: must be a string"}

    if uri == "misaka://lessons/index":
        # Audit T2.5: canonical (deduped) lesson set — mirrors excluded.
        lessons = []
        corpus_root = _config.local_corpus_root(REPO_ROOT)
        for f in _canonical_lesson_files():
            lessons.append({
                "id": f.stem,
                "path": str(f.relative_to(corpus_root)),
                "category": f.parent.name,
            })
        return {"lessons": lessons, "count": len(lessons)}

    elif uri == "misaka://protocol/overview":
        p = REPO_ROOT / "misaka-protocol.json"
        if p.exists():
            try:
                payload = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                return {"error": f"Invalid misaka-protocol.json: {exc}"}
            if not isinstance(payload, dict):
                return {"error": "Invalid misaka-protocol.json: expected a JSON object"}
            return payload
        return {"error": "misaka-protocol.json not found"}

    elif uri == "misaka://docs/readme":
        p = REPO_ROOT / "README.md"
        if p.exists():
            try:
                return {
                    "content": p.read_text(
                        encoding="utf-8", errors="replace"
                    )[:8000]
                }
            except OSError as exc:
                return {"error": f"Could not read README.md: {exc}"}
        return {"error": "README.md not found"}

    elif uri == "misaka://docs/faq":
        p = REPO_ROOT / "docs" / "troubleshooting.md"
        if p.exists():
            try:
                return {
                    "content": p.read_text(
                        encoding="utf-8", errors="replace"
                    )[:8000]
                }
            except OSError as exc:
                return {"error": f"Could not read troubleshooting.md: {exc}"}
        return {"error": "troubleshooting.md not found"}

    elif uri == "misaka://docs/changelog":
        p = REPO_ROOT / "CHANGELOG.md"
        if p.exists():
            try:
                return {
                    "content": p.read_text(
                        encoding="utf-8", errors="replace"
                    )[:8000]
                }
            except OSError as exc:
                return {"error": f"Could not read CHANGELOG.md: {exc}"}
        return {"error": "CHANGELOG.md not found"}

    elif uri.startswith("misakanet://lessons/"):
        lesson_id = uri[len("misakanet://lessons/"):]
        if not _is_valid_lesson_id(lesson_id):
            return {"error": f"Invalid lesson id: {lesson_id}"}
        corpus_root = _config.local_corpus_root(REPO_ROOT)
        for f in _canonical_lesson_files():
            if f.stem == lesson_id:
                try:
                    content_text = f.read_text(
                        encoding="utf-8", errors="replace"
                    )
                except OSError as exc:
                    return {"error": f"Could not read lesson {lesson_id}: {exc}"}
                meta = _parse_frontmatter(content_text)
                return {
                    "id": f.stem,
                    "path": str(f.relative_to(corpus_root)),
                    "title": _extract_title(content_text, meta, f.stem),
                    "domain": meta.get("domain") or f.parent.name,
                    "content": content_text[:8000],
                    "word_count": len(content_text.split()),
                }
        return {"error": f"Lesson not found: {lesson_id}"}

    elif uri == "misakanet://domains":
        domain_counts: Counter[str] = Counter()
        for f in _canonical_lesson_files():
            try:
                content_text = f.read_text(
                    encoding="utf-8", errors="replace"
                )
            except OSError:
                continue
            meta = _parse_frontmatter(content_text)
            domain = meta.get("domain") or f.parent.name
            domain_counts[domain] += 1
        return [
            {"name": d, "lesson_count": c}
            for d, c in sorted(domain_counts.items())
        ]

    return {"error": f"Unknown resource: {uri}"}
