#!/usr/bin/env python3
"""Read-only audit: what would be lost if the Git `lessons/` corpus were deleted today?

Part of Stage 1 of the D1-sole-source migration
(`docs/maintainer/decision-2026-12-27-d1-sole-source.md`).

**Blocking definition (redefined 2026-12-29):** a finding is blocking only when deleting Git
would lose bytes that D1 does not already hold in its ``lesson_source`` archive:

* ``missing_in_lesson_source`` — a candidate lesson file (canonical + duplicate-stem mirrors,
  i.e. every file in ``all_lesson_files``) has no ``lesson_source`` row keyed by its repo-relative
  path;
* ``source_sha256_mismatch`` — there is a row, but sha256 of the Git file text (UTF-8, universal
  newlines, same computation as ``sync_lessons_to_d1.collect_archive_sources``) differs from the
  stored ``source_sha256``.

Byte-for-byte reconstruction from ``lesson_source`` (``reconstruct(row) == Git text`` / id) is
verified row by row by ``scripts/verify_source_roundtrip.py``; this audit owns coverage + digest.

The former blocking classes remain computed for visibility as informational (``LEGACY_CATEGORIES``)
and no longer affect ``blocking``:

* ``missing_in_d1``          — canonical lesson id has no row in D1
* ``content_truncated``      — body is longer than CONTENT_MD_LIMIT (30,000 chars); D1 can only hold a prefix
* ``section_truncated``      — an extracted section is longer than SECTION_CHAR_LIMIT (2,000 chars)
* ``frontmatter_reserialized`` — the raw frontmatter block differs from the normalized JSON D1 stores
                                (D1 cannot reproduce the original bytes of the YAML/JSON block;
                                ``lesson_source`` now covers the raw bytes)
* ``not_in_canonical``       — files excluded from the canonical set by duplicate-stem precedence
                                (mirrors/translations etc.); they are not in the ``lessons``
                                projection (``lesson_source`` now archives them)
* ``content_mismatch`` / ``frontmatter_mismatch`` — D1 ``lessons`` row differs from what this repo
  version would sync
* ``d1_only``                — D1 ids absent from Git (not a loss — Git is not the only possible
  writer — but needs a human disposition)

This script ONLY reads D1 (one `SELECT id` plus chunked row selects for ``lessons``, and one
`SELECT path, source_sha256 FROM lesson_source`); it never writes. It needs a D1 token (CI / local
`CLOUDFLARE_API_TOKEN`) or the local mcporter OAuth bridge. Because a full read costs D1 row
reads, run it manually, not on a cron.

Exit codes: 0 = no blocking findings, 1 = blocking findings, 2 = audit could not run (missing
corpus or D1 read failure, including ``lesson_source``). The JSON report is deterministic (sorted
keys/arrays, no timestamps).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from misakanet.lesson_index import all_lesson_files, canonical_lessons  # noqa: E402
import scripts.sync_lessons_to_d1 as sync  # noqa: E402
from scripts.d1_query import d1_query  # noqa: E402

LESSONS_DIR = REPO / "lessons"
D1_COLUMNS = (
    "id", "content_md", "frontmatter", "problem", "root_cause", "solution",
    "verification", "checksum",
)
BLOCKING_CATEGORIES = (
    "missing_in_lesson_source",
    "source_sha256_mismatch",
)
LEGACY_CATEGORIES = (
    "missing_in_d1",
    "content_truncated",
    "section_truncated",
    "frontmatter_reserialized",
    "not_in_canonical",
    "content_mismatch",
    "frontmatter_mismatch",
    "d1_only",
)
CHUNK_SIZE = 100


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


def fetch_d1_sources(db_name: str) -> dict[str, dict] | None:
    """Read the ``lesson_source`` coverage + digest columns, or None on any failure.

    Only ``path`` + ``source_sha256`` are fetched: ``content_full`` can be 30k+ chars per row and
    roundtrip is verified by ``scripts/verify_source_roundtrip.py``. Fail-closed: an unreadable
    table is None, never an empty dict.
    """
    rows = d1_query(db_name, "SELECT path, source_sha256 FROM lesson_source")
    if rows is None:
        return None
    out: dict[str, dict] = {}
    for row in rows:
        path = row.get("path")
        if path:
            out[str(path)] = row
    return out


def _source_rel_path(path: Path, lessons_root: Path) -> str:
    """Path key aligned with ``lesson_source.path`` (repo-relative, e.g. ``lessons/core/x.md``)."""
    try:
        return path.relative_to(sync.REPO).as_posix()
    except ValueError:
        return path.relative_to(lessons_root).as_posix()


def audit(lessons_root: Path, d1_rows: dict[str, dict], source_rows: dict[str, dict]) -> dict:
    canonical_paths = canonical_lessons(lessons_root)
    canonical_ids = {p.stem for p in canonical_paths}
    categories: dict[str, list[str]] = {
        name: [] for name in (*BLOCKING_CATEGORIES, *LEGACY_CATEGORIES)
    }

    all_files = all_lesson_files(lessons_root)
    canonical_set = set(canonical_paths)
    not_canonical = sorted(
        p.relative_to(lessons_root).as_posix() for p in all_files if p not in canonical_set
    )
    categories["not_in_canonical"] = not_canonical

    for path in sorted(all_files, key=lambda p: _source_rel_path(p, lessons_root)):
        rel = _source_rel_path(path, lessons_root)
        source_row = source_rows.get(rel)
        if source_row is None:
            categories["missing_in_lesson_source"].append(rel)
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        actual = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if str(source_row.get("source_sha256") or "") != actual:
            categories["source_sha256_mismatch"].append(rel)

    for path in sorted(canonical_paths, key=lambda p: p.stem):
        rid = path.stem
        text = path.read_text(encoding="utf-8", errors="replace")
        lesson = sync.parse_lesson(path)
        if lesson is None:
            categories["missing_in_d1"].append(rid)
            continue
        row = d1_rows.get(rid)

        raw_fm, body_raw, _has_fm = sync.split_source(text)
        # Compare the raw block with the normalized JSON D1 stores. `.strip()` only trims the edge
        # whitespace that parse_frontmatter also trims, so genuine byte differences stay flagged.
        if raw_fm.strip() != lesson["frontmatter"]:
            categories["frontmatter_reserialized"].append(rid)

        body = body_raw.strip()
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
            "lesson_source_rows": len(source_rows),
            "blocking": len(blocking_ids),
            "blocking_counts": {name: len(categories[name]) for name in BLOCKING_CATEGORIES},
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
    source_rows = fetch_d1_sources(args.db)
    if source_rows is None:
        print("Audit cannot run: could not read D1 lesson_source", file=sys.stderr)
        return 2

    report = audit(LESSONS_DIR, d1_rows, source_rows)
    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.report:
        Path(args.report).write_text(payload, encoding="utf-8")
        print(f"Report written to {args.report}", file=sys.stderr)
    else:
        sys.stdout.write(payload)
    print(
        f"Lossless audit: git_canonical={report['summary']['git_canonical']} "
        f"d1_rows={report['summary']['d1_rows']} "
        f"lesson_source_rows={report['summary']['lesson_source_rows']} "
        f"blocking={report['summary']['blocking']} (lesson_source) "
        f"blocking_counts={report['summary']['blocking_counts']} "
        f"counts={report['summary']['category_counts']}",
        file=sys.stderr,
    )
    return 1 if report["summary"]["blocking"] else 0


if __name__ == "__main__":
    sys.exit(main())