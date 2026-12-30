#!/usr/bin/env python3
"""Verified D1 snapshot projection shared by the Stage 3 #4/#5 publishers.

The dataset bundle and BigQuery publisher both need the same two facts from a verified D1
``lesson_source`` snapshot: the canonical rich ``lessons.json`` projection and the snapshot
manifest's D1 counts/digest.  ``export_d1_snapshots.open_corpus_snapshot`` verifies the corpus
tree's ``corpus_sha256``; this module additionally verifies the projection halves (lesson counts,
unique ids, and the declared ``lessons_sha256`` / ``lessons_lite_sha256``) and fails closed on
anything that disagrees.  A corpus-only snapshot without ``lessons.json`` is still usable: the
projection is recomputed from the verified tree through ``update_lessons_json.build_entries`` — the
same projection code the D1 writer uses.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import export_d1_snapshots as snapshot_export  # noqa: E402
from scripts import update_lessons_json as ulj  # noqa: E402


@dataclass
class SnapshotProjection:
    """A verified D1 snapshot root plus its canonical rich/lite projection."""

    root: Path
    manifest: dict
    entries: list[dict]
    lite: list[dict]
    lessons_bytes: bytes
    lite_bytes: bytes

    @property
    def source_rows(self) -> int:
        return int(self.manifest.get("rows") or self.manifest.get("source_rows")
                   or self.manifest.get("files") or 0)

    def summary(self) -> dict:
        lessons_sha = hashlib.sha256(self.lessons_bytes).hexdigest()
        return {
            "source": "d1:lesson_source",
            "schema": self.manifest.get("schema"),
            "source_rows": self.source_rows,
            "lessons": len(self.entries),
            "lite": len(self.lite),
            "corpus_sha256": self.manifest.get("corpus_sha256"),
            "lessons_sha256": lessons_sha,
            "lessons_json_sha256": lessons_sha,
            "lessons_lite_sha256": hashlib.sha256(self.lite_bytes).hexdigest(),
        }


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_json_list(path: Path, label: str) -> tuple[bytes, list]:
    raw = path.read_bytes()
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise snapshot_export.SnapshotExportError(
            f"{label} projection is not valid JSON at {path}: {exc}") from exc
    if not isinstance(value, list) or not value:
        raise snapshot_export.SnapshotExportError(
            f"{label} projection is empty or not a JSON list at {path}")
    return raw, value


def verify_projection(root: Path, manifest: dict | None = None) -> SnapshotProjection:
    """Load + reconcile the snapshot's lessons/lite projections against ``manifest``.

    Fail-closed: a missing/empty/duplicate projection, a count that disagrees with the manifest, or
    a hash that differs from the manifest's declared digest raises ``SnapshotExportError``.
    """
    root = Path(root)
    manifest = manifest if manifest is not None else snapshot_export.verify_snapshot(root)

    source_counts = {
        key: manifest[key]
        for key in ("rows", "source_rows", "files")
        if manifest.get(key) is not None
    }
    if not source_counts:
        raise snapshot_export.SnapshotExportError(
            f"D1 snapshot {root}: manifest has no source-row count")
    if len(set(source_counts.values())) != 1:
        raise snapshot_export.SnapshotExportError(
            f"D1 snapshot {root}: conflicting source-row counts in manifest: {source_counts}")

    lessons_path = root / "lessons.json"
    if lessons_path.is_file():
        lessons_bytes, entries = _load_json_list(lessons_path, "lessons.json")
        declared = manifest.get("lessons_sha256") or manifest.get("lessons_json_sha256")
        if not declared:
            raise snapshot_export.SnapshotExportError(
                f"D1 snapshot {root}: manifest does not declare lessons_sha256")
        actual = _sha256_bytes(lessons_bytes)
        if actual != declared:
            raise snapshot_export.SnapshotExportError(
                f"D1 snapshot {root}: lessons_sha256 mismatch (manifest {str(declared)[:12]}, "
                f"disk {actual[:12]})")
    else:
        lessons_dir = root / "lessons"
        if not lessons_dir.is_dir():
            raise snapshot_export.SnapshotExportError(
                f"D1 snapshot {root}: neither lessons.json nor lessons/ is present")
        entries = ulj.build_entries(lessons_dir)
        lessons_bytes = (json.dumps(entries, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    if not entries:
        raise snapshot_export.SnapshotExportError(
            f"D1 snapshot {root}: canonical lessons projection is empty")
    ids = [row.get("id") for row in entries]
    if len(ids) != len(set(ids)) or any(not isinstance(i, str) or not i for i in ids):
        raise snapshot_export.SnapshotExportError(
            f"D1 snapshot {root}: projection has duplicate or empty lesson ids")

    lite_path = root / "lessons-lite.json"
    if lite_path.is_file():
        lite_bytes, lite = _load_json_list(lite_path, "lessons-lite.json")
        declared_lite = manifest.get("lessons_lite_sha256")
        if declared_lite:
            actual_lite = _sha256_bytes(lite_bytes)
            if actual_lite != declared_lite:
                raise snapshot_export.SnapshotExportError(
                    f"D1 snapshot {root}: lessons_lite_sha256 mismatch "
                    f"(manifest {str(declared_lite)[:12]}, disk {actual_lite[:12]})")
    else:
        lite = ulj.build_lite_projection(entries)
        lite_bytes = json.dumps(lite, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    declared_lessons = manifest.get("lessons")
    if declared_lessons is not None and int(declared_lessons) != len(entries):
        raise snapshot_export.SnapshotExportError(
            f"D1 snapshot {root}: manifest declares {declared_lessons} lessons, "
            f"projection has {len(entries)}")
    declared_lite = manifest.get("lite")
    if declared_lite is not None and int(declared_lite) != len(lite):
        raise snapshot_export.SnapshotExportError(
            f"D1 snapshot {root}: manifest declares {declared_lite} lite rows, "
            f"projection has {len(lite)}")
    # The corpus file count itself is verified by export_d1_snapshots.verify_snapshot, which ran
    # inside open_corpus_snapshot; SnapshotProjection.source_rows carries the manifest count.
    return SnapshotProjection(
        root=root,
        manifest=manifest,
        entries=entries,
        lite=lite,
        lessons_bytes=lessons_bytes,
        lite_bytes=lite_bytes,
    )


@contextmanager
def open_projection(corpus_dir: "Path | str | None" = None, *,
                    db_name: str = "misakanet-db", query=None):
    """Yield a verified :class:`SnapshotProjection` (explicit/env snapshot or live D1 read)."""
    if corpus_dir in (None, "") and not os.environ.get(snapshot_export.CORPUS_DIR_ENV):
        # Interoperate with #7414's materialized snapshot env variable as well.
        corpus_dir = os.environ.get("MISAKANET_D1_SNAPSHOT_DIR") or None
    with snapshot_export.open_corpus_snapshot(corpus_dir, db_name=db_name, query=query) as root:
        manifest = snapshot_export.verify_snapshot(root)
        yield verify_projection(root, manifest)
