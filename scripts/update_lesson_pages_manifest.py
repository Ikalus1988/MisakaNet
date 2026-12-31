#!/usr/bin/env python3
"""Refresh the persistent sticky-slug metadata from a verified D1 corpus snapshot.

Stage 5 removes generated lesson pages from Git; `build_lesson_pages.py` still writes its
`docs/.generated-pages.json` manifest in the ephemeral publish workspace, but the sticky id ->
slug/title state must live in Git (or another durable store) so a title change does not re-derive
every live URL. This script is the narrow writer for that state:

    python3 scripts/update_lesson_pages_manifest.py --snapshot-dir dist/d1-snapshot

It reads only the D1 snapshot and the existing `data/lesson-pages-manifest.json` maps; it never
reads a Git `lessons/` tree and never writes lesson pages.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.append(str(REPO / "scripts"))

from scripts import export_d1_snapshots as d1_snapshot  # noqa: E402
from scripts.write_if_changed import write_if_changed  # noqa: E402
from build_lesson_pages import (  # noqa: E402
    STICKY_MANIFEST,
    load_slug_map,
    load_title_map,
    plan_with_slugs,
)

TARGET = REPO / STICKY_MANIFEST


def build_manifest(corpus_root: Path, *, root: Path = REPO) -> dict:
    lessons = json.loads((corpus_root / "lessons.json").read_text(encoding="utf-8"))
    if not isinstance(lessons, list) or not lessons:
        raise SystemExit("snapshot lessons.json is empty or not a list")
    known_slugs = load_slug_map(root)
    known_titles = load_title_map(root)
    _files, slug_map = plan_with_slugs(
        lessons, known_slugs, root=root, known_titles=known_titles, corpus_root=corpus_root)
    titles = {
        str(lesson["id"]): str(lesson.get("title") or "")
        for lesson in lessons
        if lesson.get("id") is not None and str(lesson["id"]) in slug_map
    }
    return {
        "generator": "scripts/build_lesson_pages.py",
        "slugs": dict(sorted(slug_map.items())),
        "titles": dict(sorted(titles.items())),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--snapshot-dir", default=None,
                        help="verified D1 corpus snapshot (default: MISAKANET_D1_CORPUS_DIR, else live D1)")
    parser.add_argument("--root", type=Path, default=REPO, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        with d1_snapshot.open_corpus_snapshot(args.snapshot_dir) as corpus_root:
            manifest = build_manifest(corpus_root, root=args.root)
    except d1_snapshot.SnapshotExportError as exc:
        print(f"D1 corpus snapshot unavailable: {exc}", file=sys.stderr)
        return 2
    target = args.root / STICKY_MANIFEST
    write_if_changed(target, json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(f"updated {STICKY_MANIFEST.as_posix()}: {len(manifest['slugs'])} sticky slugs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
