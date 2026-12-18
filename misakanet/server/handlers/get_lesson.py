"""Get lesson handler for MisakaNet MCP server."""
from __future__ import annotations

import json

from .._config import REPO_ROOT

#: Bound path/id length before Path.resolve() / canonical corpus scans.
MAX_LESSON_IDENTIFIER_LENGTH = 1024


def _missing_identifier_response() -> dict:
    return {
        "error": "path or id is required",
        "hint": (
            'Try: {"path": "lessons/core/welcome.md"}'
            ' or {"id": "welcome"}'
        ),
        "examples": [
            '{"path": "lessons/core/async-python.md"}',
            '{"id": "async-python"}',
        ],
        "guidance": (
            "Provide a lesson path"
            " (e.g. 'lessons/core/auto-merge-ci-pipeline.md')"
            " or lesson ID. Use misakanet_search first to"
            " discover available lessons."
        ),
        "voice": "failure-warning",
    }


def _not_found_response(path_or_id, error: str | None = None) -> dict:
    query = str(path_or_id).replace("-", " ")
    return {
        "error": error or f"Lesson not found: {path_or_id}",
        "hint": "Use misakanet_search to find available lessons by keyword",
        "suggestion": (
            "Try searching with: "
            + json.dumps({"query": query}, ensure_ascii=False)
        ),
        "guidance": (
            "Use misakanet_search with a related keyword to discover"
            " available lessons."
        ),
        "voice": "failure-warning",
    }


def handle_get_lesson(args: dict) -> dict:
    """Get a lesson by path or ID."""
    path_or_id = args.get("path", args.get("id", ""))
    if path_or_id is None or (isinstance(path_or_id, str) and not path_or_id):
        return _missing_identifier_response()
    if not isinstance(path_or_id, str):
        return _not_found_response(path_or_id, "path or id must be a string")

    if len(path_or_id) > MAX_LESSON_IDENTIFIER_LENGTH:
        return _not_found_response(
            path_or_id[:120], "path or id is too long"
        )

    # NUL bytes cannot name a filesystem path or a lesson ID, and handing them
    # to Path.resolve()/exists() raises ValueError: embedded null byte.
    if "\x00" in path_or_id:
        return _not_found_response(path_or_id)

    # Helper: check if path is within allowed lessons directory
    def _is_allowed_lesson_path(p):
        resolved = p.resolve()
        lessons_dir = (REPO_ROOT / "lessons").resolve()
        return resolved.is_relative_to(lessons_dir) and resolved.suffix == ".md"

    # Try direct path first (with traversal protection)
    lesson_path = None
    try:
        candidate = (REPO_ROOT / path_or_id).resolve()
    except (OSError, ValueError):
        candidate = None
    if (
        candidate is not None
        and candidate.is_relative_to(REPO_ROOT.resolve())
        and _is_allowed_lesson_path(candidate)
    ):
        lesson_path = candidate
        if lesson_path.exists():
            content = lesson_path.read_text(
                encoding="utf-8", errors="replace"
            )
            return {
                "path": str(lesson_path.relative_to(REPO_ROOT)),
                "content": content[:5000],
                "voice": "connect-success",
            }

    # Fallback: try searching by ID across the canonical (deduped) lesson set
    # (audit T2.5) — mirrors/translations are reachable via explicit path above.
    from misakanet.lesson_index import canonical_lessons

    for canonical in canonical_lessons(REPO_ROOT / "lessons"):
        if canonical.stem == path_or_id and _is_allowed_lesson_path(canonical):
            lesson_path = canonical
            break

    if (
        lesson_path is None
        or not lesson_path.exists()
        or not _is_allowed_lesson_path(lesson_path)
    ):
        return _not_found_response(path_or_id)

    content = lesson_path.read_text(encoding="utf-8", errors="replace")
    return {
        "path": str(lesson_path.relative_to(REPO_ROOT)),
        "content": content[:5000],  # Truncate for MCP context window
        "voice": "connect-success",
    }
