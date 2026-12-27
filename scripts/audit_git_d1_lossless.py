#!/usr/bin/env python3
"""Read-only audit: what would be lost if the Git `lessons/` corpus were deleted today?

Part of Stage 1 of the D1-sole-source migration
(`docs/maintainer/decision-2026-12-27-d1-sole-source.md`). It compares every lesson file in Git
against the current D1 `lessons` rows and reports the five loss classes named by the planner:

* ``missing_in_d1``          — canonical lesson id has no row in D1
* ``content_truncated``      — body is longer than CONTENT_MD_LIMIT (30,000 chars); D1 can only hold a prefix
* ``section_truncated``      — an extracted section is longer than SECTION_CHAR_LIMIT (2,000 chars)
* ``frontmatter_reserialized`` — the raw frontmatter block differs from the normalized JSON D1 stores
                                (D1 cannot reproduce the original bytes of the YAML/JSON block)
* ``not_in_canonical``       — files excluded from the canonical set by duplicate-stem precedence
                                (mirrors/translations etc.); they are not synced to D1 at all

Two extra comparison classes catch drift: ``content_mismatch`` / ``frontmatter_mismatch`` (D1 row
differs from what this repo version would sync). ``d1_only`` lists D1 ids absent from Git (not a
loss — Git is not the only possible writer — but needs a human disposition).

This script ONLY reads D1 (one `SELECT id` plus chunked row selects); it never writes. It needs a
D1 token (CI / local `CLOUDFLARE_API_TOKEN`) or the local mcporter OAuth bridge. Because a full
read costs D1 row reads, run it manually, not on a cron.

Exit codes: 0 = no blocking findings, 1 = blocking findings, 2 = audit could not run (missing
corpus or D1 read failure). The JSON report is deterministic (sorted keys/arrays, no timestamps).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from misakanet.lesson_index import (  # noqa: E402
    EXCLUDED_LESSON_FILES,
    canonical_lessons,
    discover_lesson_dirs,
    tracked_lesson_files,
)
import scripts.sync_lessons_to_d1 as sync  # noqa: E402
from scripts.d1_query import d1_query  # noqa: E402

LESSONS_DIR = REPO / "lessons"
D1_COLUMNS = (
    "id", "content_md", "frontmatter", "problem", "root_cause", "solution",
    "verification", "checksum",
)
BLOCKING_CATEGORIES = (
    "missing_in_d1",
    "content_truncated",
    "section_truncated",
    "frontmatter_reserialized",
    "content_mismatch",
    "frontmatter_mismatch",
    "not_in_canonical",
)
CHUNK_SIZE = 100


def _raw_frontmatter(text: str) -> str:
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 4)
    if end == -1:
        return ""
    return text[3:end].strip()


def _body(text: str) -> str:
    end = text.find("\n---", 4)
    return text[end + 4:] if end != -1 else text


def _all_lesson_files(lessons_root: Path) -> list[Path]:
    """Every candidate lesson file the indexer can see (canonical + duplicate-stem mirrors)."""
    dirs = set(discover_lesson_dirs(lessons_root))
    tracked = tracked_lesson_files(lessons_root)
    candidates = tracked if tracked is not None else sorted(lessons_root.rglob("*.md"))
    found: list[Path] = []
    for f in candidates:
        try:
            rel = f.relative_to(lessons_root)
        except ValueError:
            try:
                rel = f.resolve().relative_to(lessons_root.resolve())
            except (OSError, ValueError):
                continue
        if len(rel.parts) < 2 or (lessons_root / rel.parts[0]) not in dirs:
            continue
        if f.name.startswith(".") or f.name in EXCLUDED_LESSON_FILES or f.suffix != ".md":
            continue
        found.append(f)
    return sorted(set(found))


def fetch_d1_lessons(db_name: str) -> dict[str, dict] | None:
    """Read every lessons row needed for the audit, or None on any failure.

    Two-phase (id list, then chunks) to keep each response small; fail-closed on every query.
    """
    id_rows = d1_query(db_name, "SELECT id FROM lessons")
    if id_rows is None:
        return None
    ids = sorted({str(r["id"]) for r in id_rows if r.get("id")})
    out: dict[str, dict] = {}
    cols = ", ".join(D1_COLUMNS)
    for start in range(0, len(ids), CHUNK_SIZE):
        chunk = ids[start:start + CHUNK_SIZE]
        quoted = ",".join("'" + i.replace("'", "''") + "'" for i in chunk)
        rows = d1_query(db_name, f"SELECT {cols} FROM lessons WHERE id IN ({quoted})")
        if rows is None:
            return None
        for row in rows:
            rid = row.get("id")
            if rid:
                out[str(rid)] = row
    return out


def audit(lessons_root: Path, d1_rows: dict[str, dict]) -> dict:
    canonical_paths = canonical_lessons(lessons_root)
    canonical_ids = {p.stem for p in canonical_paths}
    categories: dict[str, list[str]] = {name: [] for name in (
        *BLOCKING_CATEGORIES, "d1_only",
    )}

    all_files = _all_lesson_files(lessons_root)
    canonical_set = set(canonical_paths)
    not_canonical = sorted(
        p.relative_to(lessons_root).as_posix() for p in all_files if p not in canonical_set
    )
    categories["not_in_canonical"] = not_canonical

    for path in sorted(canonical_paths, key=lambda p: p.stem):
        rid = path.stem
        text = path.read_text(encoding="utf-8", errors="replace")
        lesson = sync.parse_lesson(path)
        if lesson is None:
            categories["missing_in_d1"].append(rid)
            continue
        row = d1_rows.get(rid)

        raw_fm = _raw_frontmatter(text)
        if raw_fm != lesson["frontmatter"]:
            categories["frontmatter_reserialized"].append(rid)

        body = _body(text).strip()
        if len(body) > sync.CONTENT_MD_LIMIT:
            categories["content_truncated"].append(rid)
        full_sections = sync.split_sections(body, limit=None)
        if any(len(v) > sync.SECTION_CHAR_LIMIT for v in full_sections.values()):
            categories["section_truncated"].append(rid)

        if row is None:
            categories["missing_in_d1"].append(rid)
            continue
        if (row.get("content_md") or "") != lesson["content_md"]:
            categories["content_mismatch"].append(rid)
        if (row.get("frontmatter") or "") != lesson["frontmatter"]:
            categories["frontmatter_mismatch"].append(rid)

    git_ids = set(canonical_ids)
    categories["d1_only"] = sorted(set(d1_rows) - git_ids)
    for name in categories:
        categories[name] = sorted(set(categories[name]))

    blocking_ids = sorted({i for name in BLOCKING_CATEGORIES for i in categories[name]})
    return {
        "schema": 1,
        "summary": {
            "git_canonical": len(canonical_paths),
            "git_all_lesson_files": len(all_files),
            "d1_rows": len(d1_rows),
            "blocking": len(blocking_ids),
            "category_counts": {name: len(v) for name, v in sorted(categories.items())},
        },
        "blocking_ids": blocking_ids,
        "categories": {name: categories[name] for name in sorted(categories)},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Read-only Git -> D1 lossless audit")
    ap.add_argument("--db", default="misakanet-db", help="D1 database name")
    ap.add_argument("--report", help="write JSON report to this path (default: stdout)")
    args = ap.parse_args()

    if not LESSONS_DIR.is_dir():
        print(f"Audit cannot run: lessons directory is missing: {LESSONS_DIR}", file=sys.stderr)
        return 2
    if not canonical_lessons(LESSONS_DIR):
        print(f"Audit cannot run: no canonical lessons under {LESSONS_DIR}", file=sys.stderr)
        return 2
    d1_rows = fetch_d1_lessons(args.db)
    if d1_rows is None:
        print("Audit cannot run: could not read D1 lessons", file=sys.stderr)
        return 2

    report = audit(LESSONS_DIR, d1_rows)
    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.report:
        Path(args.report).write_text(payload, encoding="utf-8")
        print(f"Report written to {args.report}", file=sys.stderr)
    else:
        sys.stdout.write(payload)
    print(
        f"Lossless audit: git_canonical={report['summary']['git_canonical']} "
        f"d1_rows={report['summary']['d1_rows']} blocking={report['summary']['blocking']} "
        f"counts={report['summary']['category_counts']}",
        file=sys.stderr,
    )
    return 1 if report["summary"]["blocking"] else 0


if __name__ == "__main__":
    sys.exit(main())