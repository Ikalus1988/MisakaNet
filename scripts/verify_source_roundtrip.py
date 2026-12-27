#!/usr/bin/env python3
"""Stage 1 B2 verifier: every candidate lesson file must be byte-reconstructable from D1.

Reads the D1 ``lesson_source`` table (read-only) and compares it against the Git checkout:

* every candidate lesson file under ``lessons/`` (canonical + duplicate-stem mirrors, the same
  set ``sync_lessons_to_d1.py --archive-source`` writes) has a ``lesson_source`` row keyed by its
  repo-relative path;
* ``source_sha256`` equals sha256 of the UTF-8 text as read by the sync (LF checkouts: file bytes);
* ``reconstruct(row)`` — ``"---\\n" + frontmatter_raw + "\\n---" + content_full`` when
  ``has_frontmatter`` is set, else ``content_full`` — equals the Git file text exactly;
* ``id`` equals the file stem.

Extra D1 rows are reported as ``extra_in_d1`` (warning, not blocking — stale rows can outlive a
deleted file until a prune). Deterministic JSON report; exit 0 = verified, 1 = mismatch/missing,
2 = could not run (missing corpus or D1 read failure). Manual run only: it reads the whole archive.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from misakanet.lesson_index import all_lesson_files  # noqa: E402
from scripts.d1_query import d1_query  # noqa: E402

LESSONS_DIR = REPO / "lessons"
SOURCE_COLUMNS = (
    "path", "id", "content_full", "frontmatter_raw", "has_frontmatter", "source_sha256",
)
CHUNK_SIZE = 200


def reconstruct(row: dict) -> str:
    """Rebuild the original lesson text from a ``lesson_source`` row."""
    body = row.get("content_full") or ""
    has_fm = row.get("has_frontmatter")
    if has_fm in (1, "1", True) or str(has_fm).lower() == "true":
        return "---\n" + (row.get("frontmatter_raw") or "") + "\n---" + body
    return body


def fetch_d1_sources(db_name: str) -> dict[str, dict] | None:
    """Read every ``lesson_source`` row (two-phase chunked), or None on any failure."""
    path_rows = d1_query(db_name, "SELECT path FROM lesson_source")
    if path_rows is None:
        return None
    paths = sorted({str(r["path"]) for r in path_rows if r.get("path")})
    out: dict[str, dict] = {}
    cols = ", ".join(SOURCE_COLUMNS)
    for start in range(0, len(paths), CHUNK_SIZE):
        chunk = paths[start:start + CHUNK_SIZE]
        quoted = ",".join("'" + p.replace("'", "''") + "'" for p in chunk)
        rows = d1_query(db_name,
                        f"SELECT {cols} FROM lesson_source WHERE path IN ({quoted})")
        if rows is None:
            return None
        for row in rows:
            p = row.get("path")
            if p:
                out[str(p)] = row
    return out


def verify(lessons_root: Path, repo_root: Path, sources: dict[str, dict]) -> dict:
    files = all_lesson_files(lessons_root)
    cats: dict[str, list[str]] = {
        "missing_in_d1": [],
        "id_mismatch": [],
        "sha_mismatch": [],
        "roundtrip_mismatch": [],
        "extra_in_d1": [],
    }
    expected_paths: set[str] = set()
    verified = 0
    for f in files:
        rel = f.relative_to(repo_root).as_posix()
        expected_paths.add(rel)
        text = f.read_text(encoding="utf-8", errors="replace")
        row = sources.get(rel)
        if row is None:
            cats["missing_in_d1"].append(rel)
            continue
        ok = True
        if str(row.get("id") or "") != f.stem:
            cats["id_mismatch"].append(rel)
            ok = False
        if str(row.get("source_sha256") or "") != hashlib.sha256(text.encode("utf-8")).hexdigest():
            cats["sha_mismatch"].append(rel)
            ok = False
        if reconstruct(row) != text:
            cats["roundtrip_mismatch"].append(rel)
            ok = False
        if ok:
            verified += 1
    cats["extra_in_d1"] = sorted(set(sources) - expected_paths)
    for k in cats:
        cats[k] = sorted(set(cats[k]))
    blocking_cats = ("missing_in_d1", "id_mismatch", "sha_mismatch", "roundtrip_mismatch")
    blocking = sorted({p for k in blocking_cats for p in cats[k]})
    return {
        "schema": 1,
        "summary": {
            "candidate_files": len(files),
            "d1_rows": len(sources),
            "verified": verified,
            "blocking": len(blocking),
            "extra_in_d1": len(cats["extra_in_d1"]),
            "category_counts": {k: len(v) for k, v in sorted(cats.items())},
        },
        "blocking_paths": blocking,
        "categories": {k: cats[k] for k in sorted(cats)},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify D1 lesson_source roundtrip against Git")
    ap.add_argument("--db", default="misakanet-db", help="D1 database name")
    ap.add_argument("--report", help="write JSON report to this path (default: stdout)")
    args = ap.parse_args()

    if not LESSONS_DIR.is_dir():
        print(f"Verify cannot run: lessons directory is missing: {LESSONS_DIR}", file=sys.stderr)
        return 2
    if not all_lesson_files(LESSONS_DIR):
        print(f"Verify cannot run: no lesson files under {LESSONS_DIR}", file=sys.stderr)
        return 2
    sources = fetch_d1_sources(args.db)
    if sources is None:
        print("Verify cannot run: could not read D1 lesson_source", file=sys.stderr)
        return 2

    report = verify(LESSONS_DIR, REPO, sources)
    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.report:
        Path(args.report).write_text(payload, encoding="utf-8")
        print(f"Report written to {args.report}", file=sys.stderr)
    else:
        sys.stdout.write(payload)
    s = report["summary"]
    print(
        f"Source roundtrip: candidate_files={s['candidate_files']} d1_rows={s['d1_rows']} "
        f"verified={s['verified']} blocking={s['blocking']} extra_in_d1={s['extra_in_d1']} "
        f"counts={s['category_counts']}",
        file=sys.stderr,
    )
    return 1 if report["summary"]["blocking"] else 0


if __name__ == "__main__":
    sys.exit(main())
