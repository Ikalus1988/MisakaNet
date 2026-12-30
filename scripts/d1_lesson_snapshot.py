#!/usr/bin/env python3
"""Load the Stage 3 D1 lesson snapshot shared by the derived-index scripts.

Stage 3 makes the D1 ``lesson_source`` archive + ``lessons`` projection the sole authoritative corpus.
The five derived-index scripts (``rebuild_lessons_index``, ``export_public_vocabulary``,
``build_sag_index``, ``build_worker_index`` and ``sync_index_to_kv``) must not read the Git
``lessons/`` tree as their authority.  They all consume the same snapshot shape instead:

* a live D1 read through ``export_d1_snapshots.fetch_source_rows`` (chunked, fail-closed, every row's
  ``source_sha256`` verified against the reconstructed text); or
* a materialized snapshot directory written by :func:`write_snapshot` (``lessons/**`` reconstructed
  bytes + the rich/lite JSON projections + a manifest), which is how CI/tests and dry-runs read a D1
  export without a live database.

The projection is delegated to ``export_d1_snapshots.write_snapshots`` /
``update_lessons_json.build_entries`` so there is one parser, not a second drifting copy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import export_d1_snapshots as snapshot_export  # noqa: E402
from scripts import update_lessons_json as ulj  # noqa: E402
from scripts.verify_source_roundtrip import SOURCE_COLUMNS, reconstruct  # noqa: E402

SNAPSHOT_ENV = "MISAKANET_D1_SNAPSHOT_DIR"
DEFAULT_DB = "misakanet-db"


class SnapshotError(RuntimeError):
    """Fail-closed snapshot load/write failure."""


@dataclass
class LessonSnapshot:
    """A verified D1-authored lesson corpus snapshot."""

    files: dict[str, str]                 # repo-relative ``lessons/...`` path -> reconstructed text
    entries: list[dict]                   # rich ``lessons.json`` projection
    lite: list[dict]                      # ``lessons-lite.json`` projection
    origin: str = "d1"

    @property
    def lesson_paths(self) -> list[str]:
        return sorted(self.files)

    def body_files(self) -> dict[str, str]:
        if not self.files:
            raise SnapshotError(
                f"{self.origin} has no lesson bodies (only JSON projections); "
                "export a full snapshot directory with the lessons/ tree")
        return self.files


def _valid_lesson_path(raw_path: str) -> str:
    rel = raw_path[len("lessons/"):] if raw_path.startswith("lessons/") else None
    if not rel or raw_path.endswith("/") or ".." in Path(rel).parts:
        raise SnapshotError(f"invalid lesson_source path: {raw_path!r}")
    return raw_path


def _verified_text(path: str, row: dict) -> str:
    """Use the exporter's hash-checked reconstruction, translated to SnapshotError."""
    try:
        return snapshot_export._verified_text(path, row)
    except snapshot_export.SnapshotExportError as exc:
        raise SnapshotError(str(exc)) from exc


def snapshot_from_sources(sources: dict[str, dict], *, origin: str = "d1") -> LessonSnapshot:
    """Build a verified in-memory snapshot from ``lesson_source`` rows (path -> row)."""
    if not sources:
        raise SnapshotError("no lesson_source rows to load")
    files: dict[str, str] = {}
    for raw_path in sorted(sources):
        path = _valid_lesson_path(str(raw_path))
        files[path] = _verified_text(path, sources[raw_path])
    with tempfile.TemporaryDirectory(prefix="d1-snapshot-") as tmp:
        try:
            snapshot_export.write_snapshots(sources, Path(tmp))
        except snapshot_export.SnapshotExportError as exc:
            raise SnapshotError(str(exc)) from exc
        entries = json.loads((Path(tmp) / "lessons.json").read_text(encoding="utf-8"))
        lite = json.loads((Path(tmp) / "lessons-lite.json").read_text(encoding="utf-8"))
    return LessonSnapshot(files=files, entries=entries, lite=lite, origin=origin)


def from_d1(db_name: str = DEFAULT_DB, *, query=None) -> LessonSnapshot:
    """Read + verify the corpus from D1 ``lesson_source`` (read-only)."""
    try:
        sources = snapshot_export.fetch_source_rows(db_name, query=query)
    except snapshot_export.SnapshotExportError as exc:
        raise SnapshotError(str(exc)) from exc
    return snapshot_from_sources(sources, origin=f"d1:{db_name}")


def from_sqlite(db_path: Path) -> LessonSnapshot:
    """Read a local SQLite ``lesson_source`` table (restore-drill / fixture backend)."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise SnapshotError(f"no such SQLite database: {db_path}")
    cols = ", ".join(SOURCE_COLUMNS)
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        try:
            rows = con.execute(f"SELECT {cols} FROM lesson_source").fetchall()
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise SnapshotError(f"SQLite lesson_source read failed: {exc}") from exc
    sources: dict[str, dict] = {}
    for row in rows:
        rec = dict(zip(SOURCE_COLUMNS, row))
        path = rec.get("path")
        if not path:
            raise SnapshotError("lesson_source returned a row without a path")
        sources[str(path)] = rec
    return snapshot_from_sources(sources, origin=f"sqlite:{db_path}")


def _manifest(entries: list[dict], lite: list[dict], files: dict[str, str], origin: str) -> dict:
    rich = json.dumps(entries, ensure_ascii=False, indent=2) + "\n"
    lite_text = json.dumps(lite, ensure_ascii=False, separators=(",", ":"))
    digest_pairs = [
        (rel, hashlib.sha256(text.encode("utf-8")).hexdigest())
        for rel, text in files.items()
    ]
    lessons_sha = hashlib.sha256(rich.encode("utf-8")).hexdigest()
    lite_sha = hashlib.sha256(lite_text.encode("utf-8")).hexdigest()
    return {
        "schema": 1,
        "source": "d1:lesson_source",
        "origin": origin,
        "rows": len(files),
        "files": len(files),
        "source_rows": len(files),
        "corpus_bytes": sum(len(text.encode("utf-8")) for text in files.values()),
        "corpus_sha256": snapshot_export.corpus_digest(digest_pairs),
        "lessons": len(entries),
        "lite": len(lite),
        "lessons_sha256": lessons_sha,
        "lessons_json_sha256": lessons_sha,
        "lessons_lite_sha256": lite_sha,
    }


def write_snapshot(snapshot: LessonSnapshot, out_dir: Path) -> dict:
    """Materialize a snapshot directory: ``lessons/**`` + rich/lite JSON + manifest."""
    if not snapshot.files:
        raise SnapshotError(f"{snapshot.origin} has no lesson bodies to materialize")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for raw_path in sorted(snapshot.files):
        _valid_lesson_path(raw_path)
        target = out_dir / raw_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(snapshot.files[raw_path].encode("utf-8"))
    rich = json.dumps(snapshot.entries, ensure_ascii=False, indent=2) + "\n"
    lite = json.dumps(snapshot.lite, ensure_ascii=False, separators=(",", ":"))
    (out_dir / "lessons.json").write_bytes(rich.encode("utf-8"))
    (out_dir / "lessons-lite.json").write_bytes(lite.encode("utf-8"))
    manifest = _manifest(snapshot.entries, snapshot.lite, snapshot.files, snapshot.origin)
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (out_dir / "manifest.json").write_bytes(manifest_bytes)
    # Stage 3 #3 site generators verify ``snapshot-manifest.json`` (schema/source/corpus_sha256);
    # write the same manifest under both names so one snapshot serves #7414 and #7415.
    (out_dir / "snapshot-manifest.json").write_bytes(manifest_bytes)
    return manifest


def load_snapshot_dir(path: Path) -> LessonSnapshot:
    """Load a materialized snapshot directory without touching Git ``lessons/``."""
    root = Path(path)
    if not root.is_dir():
        raise SnapshotError(f"snapshot directory does not exist: {root}")
    lessons_root = root / "lessons"
    files: dict[str, str] = {}
    if lessons_root.is_dir():
        for md in sorted(lessons_root.rglob("*.md")):
            rel = md.relative_to(root).as_posix()  # lessons/...
            _valid_lesson_path(rel)
            files[rel] = md.read_bytes().decode("utf-8")
    elif not (root / "lessons.json").is_file():
        raise SnapshotError(
            f"snapshot directory {root} has neither lessons/ nor lessons.json")

    entries_path = root / "lessons.json"
    lite_path = root / "lessons-lite.json"
    try:
        if entries_path.is_file():
            entries = json.loads(entries_path.read_text(encoding="utf-8"))
            if not isinstance(entries, list) or not entries:
                raise SnapshotError(f"{entries_path} is empty or not a JSON list")
        elif lessons_root.is_dir():
            entries = ulj.build_entries(lessons_root)
        else:
            raise SnapshotError(f"snapshot {root} has no lessons.json projection")
        if lite_path.is_file():
            lite = json.loads(lite_path.read_text(encoding="utf-8"))
        else:
            lite = ulj.build_lite_projection(entries)
    except (OSError, ValueError) as exc:
        raise SnapshotError(f"cannot read snapshot JSON from {root}: {exc}") from exc

    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        manifest_path = root / "snapshot-manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SnapshotError(f"cannot read {manifest_path}: {exc}") from exc
        if files and manifest.get("source_rows") not in (None, len(files)):
            raise SnapshotError(
                f"snapshot manifest says {manifest.get('source_rows')} source rows, "
                f"but lessons/ has {len(files)} files")
        if entries_path.is_file():
            digest = hashlib.sha256(entries_path.read_bytes()).hexdigest()
            declared = manifest.get("lessons_sha256")
            if declared and declared != digest:
                raise SnapshotError(
                    f"snapshot manifest lessons_sha256 mismatch: {declared[:12]} != {digest[:12]}")
    return LessonSnapshot(files=files, entries=entries, lite=lite, origin=str(root))


def load_snapshot(snapshot_dir: str | Path | None = None, db_name: str | None = None, *,
                  query=None) -> LessonSnapshot:
    """Resolve a snapshot: explicit dir > env snapshot dir > live D1."""
    chosen = snapshot_dir or os.environ.get(SNAPSHOT_ENV) or None
    if chosen:
        return load_snapshot_dir(Path(chosen))
    return from_d1(db_name or DEFAULT_DB, query=query)


def add_snapshot_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--snapshot-dir",
        default=None,
        help=f"materialized D1 snapshot directory (default: ${SNAPSHOT_ENV}, else live D1)",
    )
    parser.add_argument(
        "--db",
        default=DEFAULT_DB,
        help=f"D1 database name when reading live D1 (default: {DEFAULT_DB})",
    )


def load_snapshot_from_args(args) -> LessonSnapshot:
    return load_snapshot(
        getattr(args, "snapshot_dir", None),
        getattr(args, "db", None) or DEFAULT_DB,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export D1 lesson_source to a materialized snapshot")
    add_snapshot_args(parser)
    parser.add_argument("--sqlite", default=None, help="read lesson_source from a local SQLite file")
    parser.add_argument("--out-dir", required=True, help="directory to write the snapshot into")
    args = parser.parse_args(argv)
    try:
        if args.sqlite:
            snap = from_sqlite(Path(args.sqlite))
        else:
            snap = load_snapshot(args.snapshot_dir, args.db)
        manifest = write_snapshot(snap, Path(args.out_dir))
    except SnapshotError as exc:
        print(f"snapshot export failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(manifest, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
