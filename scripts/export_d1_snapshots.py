#!/usr/bin/env python3
"""Export the D1 lesson corpus into the Stage 3 fallback snapshots.

The worker's degraded search/list fallback reads two JSON snapshots:

* ``lessons.json`` — the rich public index (same shape as the repo's ``data/lessons.json``);
* ``lessons-lite.json`` — the browser/search projection (7 fields).

Stage 3 makes D1 the sole authoritative corpus. This exporter reads ``lesson_source`` from D1,
reconstructs every archived lesson text, verifies each row's stored ``source_sha256``, and feeds the
reconstructed corpus through the *same* projection code as ``update_lessons_json.py``. The workflow
uploads the outputs to the public R2 host ``data.misakanet.org`` so a D1 outage still has a current
read-only fallback.

Fail-closed: a failed D1 read, empty archive, missing row or byte mismatch exits non-zero and writes
no snapshot. The snapshot is never used as a write source.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import d1_query as d1  # noqa: E402
from scripts import update_lessons_json as ulj  # noqa: E402
from scripts.verify_source_roundtrip import reconstruct  # noqa: E402

SOURCE_COLUMNS = ("path", "content_full", "frontmatter_raw", "has_frontmatter", "source_sha256")
CHUNK_SIZE_WRANGLER = 80
CHUNK_SIZE_REST = 200


class SnapshotExportError(Exception):
    """Any fail-closed export failure."""


def _chunk_size() -> int:
    return CHUNK_SIZE_WRANGLER if os.environ.get("MISAKANET_D1_WRANGLER") == "1" else CHUNK_SIZE_REST


def fetch_source_rows(db_name: str, *, query=None, chunk_size: int | None = None) -> dict[str, dict]:
    """Read every ``lesson_source`` row from D1, chunked; raise on any read failure."""
    query = query or d1.d1_query
    chunk_size = chunk_size or _chunk_size()
    path_rows = query(db_name, "SELECT path FROM lesson_source")
    if path_rows is None:
        raise SnapshotExportError("could not read D1 lesson_source path list")
    paths = sorted({str(row["path"]) for row in path_rows if row and row.get("path")})
    if not paths:
        raise SnapshotExportError("D1 lesson_source is empty")
    cols = ", ".join(SOURCE_COLUMNS)
    out: dict[str, dict] = {}
    for start in range(0, len(paths), chunk_size):
        chunk = paths[start:start + chunk_size]
        quoted = ",".join("'" + p.replace("'", "''") + "'" for p in chunk)
        rows = query(db_name, f"SELECT {cols} FROM lesson_source WHERE path IN ({quoted})")
        if rows is None:
            raise SnapshotExportError(f"could not read D1 lesson_source chunk starting at {chunk[0]!r}")
        for row in rows:
            path = row.get("path") if isinstance(row, dict) else None
            if not path:
                raise SnapshotExportError("D1 lesson_source returned a row without a path")
            out[str(path)] = row
    missing = [p for p in paths if p not in out]
    if missing:
        raise SnapshotExportError(
            f"D1 lesson_source returned {len(out)}/{len(paths)} paths; missing e.g. {missing[:3]}")
    return out


def _verified_text(path: str, row: dict) -> str:
    text = reconstruct(row)
    declared = str(row.get("source_sha256") or "")
    actual = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if not declared or actual != declared:
        raise SnapshotExportError(
            f"source_sha256 mismatch for {path}: D1 declared {declared[:12] or '<empty>'}, "
            f"reconstructed {actual[:12]}")
    return text


def write_snapshots(sources: dict[str, dict], out_dir: Path) -> dict:
    """Project ``sources`` (path -> lesson_source row) into rich + lite snapshots under ``out_dir``."""
    if not sources:
        raise SnapshotExportError("no lesson_source rows to export")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="d1-snapshot-") as tmp:
        root = Path(tmp) / "lessons"
        for raw_path in sorted(sources):
            rel = raw_path[len("lessons/"):] if raw_path.startswith("lessons/") else None
            if not rel or raw_path.endswith("/") or ".." in Path(rel).parts:
                raise SnapshotExportError(f"invalid lesson_source path: {raw_path!r}")
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(_verified_text(raw_path, sources[raw_path]), encoding="utf-8")
        entries = ulj.build_entries(root)
    if not entries:
        raise SnapshotExportError("projection produced zero lessons from D1 lesson_source")
    ids = [row.get("id") for row in entries]
    if len(ids) != len(set(ids)) or any(not isinstance(i, str) or not i for i in ids):
        raise SnapshotExportError("projection produced duplicate or empty lesson ids")
    rich = json.dumps(entries, ensure_ascii=False, indent=2) + "\n"
    lite_rows = ulj.build_lite_projection(entries)
    lite = json.dumps(lite_rows, ensure_ascii=False, separators=(",", ":"))
    # write_bytes, not write_text: a Windows checkout would turn LF into CRLF and change the
    # snapshot bytes (and its sha) without changing a single JSON value.
    (out_dir / "lessons.json").write_bytes(rich.encode("utf-8"))
    (out_dir / "lessons-lite.json").write_bytes(lite.encode("utf-8"))
    return {
        "source_rows": len(sources),
        "lessons": len(entries),
        "lite": len(lite_rows),
        "lessons_json_bytes": len(rich.encode("utf-8")),
        "lessons_lite_bytes": len(lite.encode("utf-8")),
        "ids_sample": ids[:3],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Export D1 lesson_source into rich + lite snapshots")
    ap.add_argument("--db", default="misakanet-db", help="D1 database name")
    ap.add_argument("--out-dir", default=str(REPO / "dist" / "snapshots"))
    args = ap.parse_args(argv)
    try:
        sources = fetch_source_rows(args.db)
        summary = write_snapshots(sources, Path(args.out_dir))
    except SnapshotExportError as exc:
        print(f"snapshot export failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
