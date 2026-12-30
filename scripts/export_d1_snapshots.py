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
from contextlib import contextmanager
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
#: Where a pre-materialized snapshot root can be supplied to the site/data generators. The CLI scripts
#: read ``MISAKANET_D1_CORPUS_DIR`` (or their own ``--corpus-dir``) and verify the manifest before using
#: it; there is deliberately **no** fallback to the repository's Git ``lessons/`` tree.
CORPUS_DIR_ENV = "MISAKANET_D1_CORPUS_DIR"
SNAPSHOT_MANIFEST_NAME = "snapshot-manifest.json"
SNAPSHOT_SCHEMA = 1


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


def _validate_raw_path(raw_path: str) -> tuple[str, ...]:
    rel = raw_path[len("lessons/"):] if raw_path.startswith("lessons/") else None
    if not rel or raw_path.endswith("/") or ".." in Path(rel).parts:
        raise SnapshotExportError(f"invalid lesson_source path: {raw_path!r}")
    return Path(rel).parts


def _verified_text(path: str, row: dict) -> str:
    text = reconstruct(row)
    declared = str(row.get("source_sha256") or "")
    actual = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if not declared or actual != declared:
        raise SnapshotExportError(
            f"source_sha256 mismatch for {path}: D1 declared {declared[:12] or '<empty>'}, "
            f"reconstructed {actual[:12]}")
    return text


def _corpus_digest(files: list[tuple[str, str]]) -> str:
    digest = hashlib.sha256()
    for rel, file_sha in sorted(files):
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_sha.encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


#: Public alias for the snapshot-manifest digest helper (also used by the #7414
#: ``scripts/d1_lesson_snapshot.py`` so there is one digest algorithm).
corpus_digest = _corpus_digest


def write_corpus_snapshot(sources: dict[str, dict], root: Path) -> dict:
    """Materialize verified ``lesson_source`` rows as ``root/lessons/**`` plus a manifest.

    ``root`` is the shape every site/data generator already understands (a repository-like root with a
    ``lessons/`` subtree), except that nothing else is read from it. Every path is validated and every
    row's reconstructed text is checked against ``source_sha256`` *before* anything is written, and the
    manifest's ``corpus_sha256`` binds the whole tree so a caller can refuse an edited/mixed directory.
    """
    if not sources:
        raise SnapshotExportError("no lesson_source rows to export")
    root = Path(root)
    validated: list[tuple[str, tuple[str, ...], str]] = []
    for raw_path in sorted(sources):
        rel_parts = _validate_raw_path(raw_path)
        validated.append((raw_path, rel_parts, _verified_text(raw_path, sources[raw_path])))

    root.mkdir(parents=True, exist_ok=True)
    entries: list[tuple[str, str]] = []
    total_bytes = 0
    for raw_path, rel_parts, text in validated:
        data = text.encode("utf-8")
        target = root.joinpath("lessons", *rel_parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        entries.append((raw_path, hashlib.sha256(data).hexdigest()))
        total_bytes += len(data)
    manifest = {
        "schema": SNAPSHOT_SCHEMA,
        "source": "d1:lesson_source",
        "rows": len(entries),
        "files": len(entries),
        "corpus_bytes": total_bytes,
        "corpus_sha256": _corpus_digest(entries),
    }
    (root / SNAPSHOT_MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def verify_snapshot(root: Path) -> dict:
    """Return the manifest of a D1 materialized snapshot, or raise if it is not one / was altered."""
    root = Path(root)
    manifest_path = root / SNAPSHOT_MANIFEST_NAME
    if not manifest_path.is_file() and (root / "manifest.json").is_file():
        # #7414's d1_lesson_snapshot writes manifest.json; it also writes snapshot-manifest.json,
        # but accepting the alias makes older materialized snapshots readable too.
        manifest_path = root / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SnapshotExportError(
            f"not a D1 corpus snapshot ({root}): missing or invalid "
            f"{SNAPSHOT_MANIFEST_NAME}") from exc
    if manifest.get("schema") != SNAPSHOT_SCHEMA or manifest.get("source") != "d1:lesson_source":
        raise SnapshotExportError(
            f"{manifest_path}: unsupported snapshot manifest (schema/source mismatch)")
    lessons_root = root / "lessons"
    if not lessons_root.is_dir():
        raise SnapshotExportError(f"D1 corpus snapshot {root} has no lessons/ directory")
    files: list[tuple[str, str]] = []
    for path in sorted(lessons_root.rglob("*")):
        if path.is_file():
            rel = "lessons/" + path.relative_to(lessons_root).as_posix()
            files.append((rel, hashlib.sha256(path.read_bytes()).hexdigest()))
    if len(files) != manifest.get("rows"):
        raise SnapshotExportError(
            f"D1 corpus snapshot {root}: {len(files)} files, manifest declares {manifest.get('rows')}")
    actual = _corpus_digest(files)
    if actual != manifest.get("corpus_sha256"):
        raise SnapshotExportError(
            f"D1 corpus snapshot {root}: corpus_sha256 mismatch "
            f"(manifest {str(manifest.get('corpus_sha256'))[:12]}, disk {actual[:12]})")
    return manifest


@contextmanager
def open_corpus_snapshot(explicit: "Path | str | None" = None, *, db_name: str = "misakanet-db",
                         query=None):
    """Yield a verified D1 snapshot root (with ``lessons/`` + ``lessons.json``).

    Resolution order: ``explicit`` (``--corpus-dir``), then ``MISAKANET_D1_CORPUS_DIR``, else live D1
    ``lesson_source`` fetched and materialized into a temporary directory. Every path verifies the
    manifest; an unmarked directory (for example the repository's Git ``lessons/`` tree) is refused,
    and a failed D1 read raises instead of falling back to Git.
    """
    candidate = explicit if explicit not in (None, "") else os.environ.get(CORPUS_DIR_ENV)
    if candidate:
        root = Path(candidate)
        verify_snapshot(root)
        yield root
        return
    sources = fetch_source_rows(db_name, query=query)
    with tempfile.TemporaryDirectory(prefix="misakanet-d1-corpus-") as tmp:
        root = Path(tmp)
        write_snapshot_bundle(sources, root)
        yield root


def _write_projection(out_dir: Path, entries: list) -> tuple[list, str, str]:
    if not entries:
        raise SnapshotExportError("projection produced zero lessons from D1 lesson_source")
    ids = [row.get("id") for row in entries]
    if len(ids) != len(set(ids)) or any(not isinstance(i, str) or not i for i in ids):
        raise SnapshotExportError("projection produced duplicate or empty lesson ids")
    rich = json.dumps(entries, ensure_ascii=False, indent=2) + "\n"
    lite_rows = ulj.build_lite_projection(entries)
    lite = json.dumps(lite_rows, ensure_ascii=False, separators=(",", ":"))
    out_dir.mkdir(parents=True, exist_ok=True)
    # write_bytes, not write_text: a Windows checkout would turn LF into CRLF and change the
    # snapshot bytes (and its sha) without changing a single JSON value.
    (out_dir / "lessons.json").write_bytes(rich.encode("utf-8"))
    (out_dir / "lessons-lite.json").write_bytes(lite.encode("utf-8"))
    return lite_rows, rich, lite


def write_snapshots(sources: dict[str, dict], out_dir: Path) -> dict:
    """Project ``sources`` (path -> lesson_source row) into rich + lite snapshots under ``out_dir``."""
    if not sources:
        raise SnapshotExportError("no lesson_source rows to export")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="d1-snapshot-") as tmp:
        root = Path(tmp) / "lessons"
        for raw_path in sorted(sources):
            rel_parts = _validate_raw_path(raw_path)
            target = root.joinpath(*rel_parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(_verified_text(raw_path, sources[raw_path]), encoding="utf-8")
        entries = ulj.build_entries(root)
    lite_rows, rich, lite = _write_projection(out_dir, entries)
    ids = [row.get("id") for row in entries]
    return {
        "source_rows": len(sources),
        "lessons": len(entries),
        "lite": len(lite_rows),
        "lessons_json_bytes": len(rich.encode("utf-8")),
        "lessons_lite_bytes": len(lite.encode("utf-8")),
        "ids_sample": ids[:3],
    }


def write_snapshot_bundle(sources: dict[str, dict], out_dir: Path) -> dict:
    """Write the verified corpus tree *and* the rich/lite projections into one snapshot root."""
    out_dir = Path(out_dir)
    manifest = write_corpus_snapshot(sources, out_dir)
    entries = ulj.build_entries(out_dir / "lessons")
    lite_rows, rich, lite = _write_projection(out_dir, entries)
    lessons_sha = hashlib.sha256(rich.encode("utf-8")).hexdigest()
    lite_sha = hashlib.sha256(lite.encode("utf-8")).hexdigest()
    manifest = {
        **manifest,
        "origin": "d1:lesson_source",
        "source": "d1:lesson_source",
        "source_rows": manifest["rows"],
        "lessons": len(entries),
        "lite": len(lite_rows),
        "lessons_sha256": lessons_sha,
        "lessons_json_sha256": lessons_sha,
        "lessons_lite_sha256": lite_sha,
    }
    manifest_text = json.dumps(manifest, ensure_ascii=False, sort_keys=True) + "\n"
    (out_dir / SNAPSHOT_MANIFEST_NAME).write_text(manifest_text, encoding="utf-8")
    # #7414's d1_lesson_snapshot reads manifest.json; keep both names identical so one snapshot
    # directory serves the site generators and the derived-index generators.
    (out_dir / "manifest.json").write_text(manifest_text, encoding="utf-8")
    ids = [row.get("id") for row in entries]
    return {
        "source_rows": len(sources),
        "corpus_files": manifest["files"],
        "corpus_sha256": manifest["corpus_sha256"],
        "lessons": len(entries),
        "lite": len(lite_rows),
        "lessons_json_bytes": len(rich.encode("utf-8")),
        "lessons_lite_bytes": len(lite.encode("utf-8")),
        "lessons_json_sha256": manifest["lessons_json_sha256"],
        "lessons_lite_sha256": manifest["lessons_lite_sha256"],
        "ids_sample": ids[:3],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Export D1 lesson_source into rich + lite snapshots")
    ap.add_argument("--db", default="misakanet-db", help="D1 database name")
    ap.add_argument("--out-dir", default=str(REPO / "dist" / "snapshots"))
    ap.add_argument("--with-corpus", action="store_true",
                    help="also materialize the verified lessons/ tree and manifest into --out-dir "
                         "(the shape the site/data generators consume via MISAKANET_D1_CORPUS_DIR)")
    args = ap.parse_args(argv)
    try:
        sources = fetch_source_rows(args.db)
        if args.with_corpus:
            summary = write_snapshot_bundle(sources, Path(args.out_dir))
        else:
            summary = write_snapshots(sources, Path(args.out_dir))
    except SnapshotExportError as exc:
        print(f"snapshot export failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
