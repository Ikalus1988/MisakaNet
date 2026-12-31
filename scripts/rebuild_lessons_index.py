#!/usr/bin/env python3
"""Rebuild lessons/index.md from the verified D1 lesson snapshot (frontmatter SSOT).

Stage 3: the snapshot comes from D1 ``lesson_source`` (live D1, or ``--snapshot-dir`` / the
``MISAKANET_D1_SNAPSHOT_DIR`` materialized snapshot); the Git ``lessons/`` tree is not an authority.

Usage:
    python3 scripts/rebuild_lessons_index.py                       # rebuild in-place from live D1
    python3 scripts/rebuild_lessons_index.py --snapshot-dir DIR    # from a materialized D1 snapshot
    python3 scripts/rebuild_lessons_index.py --check               # verify only; exit 1 on drift

The index was hand-maintained and drifted badly (#1661): 25 dangling paths,
136 title mismatches, 85 domain mismatches, 52 tag mismatches against the
corpus on 2026-09-13.  This script regenerates it deterministically from
frontmatter so it is always correct after the daily update-lessons.yml run.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.d1_lesson_snapshot import (  # noqa: E402
    SnapshotError,
    add_snapshot_args,
    load_snapshot_from_args,
)
from scripts.write_if_changed import write_if_changed  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
LESSONS_DIR = REPO / "lessons"
INDEX_PATH = LESSONS_DIR / "index.md"

# Files to skip when scanning for lessons
_SKIP = frozenset({"README.md", "index.md", "TEMPLATE.md", "CONTRIBUTING.md"})

# Subdirectories to scan (order determines sort precedence)
_SUBDIRS = ("core", "contrib", "en")

# -- Frontmatter parser -------------------------------------------------------
# Replicates lesson_gate.parse_frontmatter logic inline to avoid importing
# the full gate module (which has heavy side-effects and test-only fixtures).

import json
import re

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from console_utf8 import force_utf8_streams
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams

_FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def _parse_frontmatter(text: str) -> dict:
    """Extract frontmatter as a dict.  Supports JSON and YAML."""
    m = _FM_RE.match(text)
    if not m:
        return {}
    raw = m.group(1).strip()
    # Try JSON first (legacy)
    try:
        fm = json.JSONDecoder().raw_decode(raw)[0]
        if isinstance(fm, dict):
            return fm
    except json.JSONDecodeError:
        pass
    # Try YAML
    try:
        import yaml

        fm = yaml.safe_load(raw)
        if isinstance(fm, dict):
            return fm
    except Exception:
        pass
    return {}


# -- Index builder -------------------------------------------------------------

_HEADER = (
    "# MisakaNet Shared Lessons\n"
    "\n"
    "每条 lesson 包含踩坑记录、修复方法和验证方式，跨节点自动同步。\n"
    "\n"
    "## 目录\n"
    "\n"
    "| Lesson | Domain | Tags | Source |\n"
    "|--------|--------|------|--------|\n"
)


def _scan_lessons(snapshot=None) -> list[dict]:
    """Scan the D1 snapshot corpus and return sorted lesson metadata dicts.

    The input is the verified D1 snapshot (not the Git ``lessons/`` tree): ``snapshot.files`` maps
    repo-relative ``lessons/...`` paths to reconstructed lesson text.  Keeping the same directory
    and filename filters preserves the published ``lessons/index.md`` shape.
    """
    entries: list[dict] = []
    if snapshot is None:
        raise SnapshotError("D1 snapshot is required to rebuild lessons/index.md")
    files = snapshot.files
    if files:
        for path in sorted(files):
            parts = path.split("/")
            if len(parts) != 3 or parts[0] != "lessons" or parts[1] not in _SUBDIRS:
                continue
            name = parts[2]
            if not name.endswith(".md") or name in _SKIP:
                continue
            fm = _parse_frontmatter(files[path])
            title = fm.get("title", Path(name).stem)
            domain = fm.get("domain", "")
            tags = fm.get("tags", [])
            source = fm.get("source", "")
            # Normalize tags to list of strings
            if isinstance(tags, str):
                tags = [t.strip() for t in tags.split(",") if t.strip()]
            entries.append(
                {
                    # `as_posix()` style: this string becomes a **URL** in `lessons/index.md`. On Windows
                    # `str(Path)` yields `contrib\x.md`, which renders as a broken link and made the
                    # regenerated index differ from the committed one on every line (2026-12-05).
                    "path": f"{parts[1]}/{name}",
                    "title": str(title),
                    "domain": str(domain),
                    "tags": [str(t) for t in tags],
                    "source": str(source),
                }
            )
    else:
        # Projection-only snapshot (rich/lite JSON): frontmatter fields are already projected.
        for row in snapshot.entries:
            url = str(row.get("url") or "")
            rel = url[len("lessons/"):] if url.startswith("lessons/") else url
            parts = rel.split("/")
            if len(parts) != 2 or parts[0] not in _SUBDIRS or not parts[1].endswith(".md"):
                continue
            name = parts[1]
            if name in _SKIP:
                continue
            entries.append({
                "path": rel,
                "title": str(row.get("title", Path(name).stem)),
                "domain": str(row.get("domain", "")),
                "tags": [str(t) for t in (row.get("tags") or [])],
                "source": str(row.get("source", "")),
            })
    # Sort by path for deterministic output
    entries.sort(key=lambda e: e["path"])
    return entries


def _format_line(e: dict) -> str:
    """Format one index line matching existing convention."""
    tags_str = ", ".join(f'"{t}"' for t in e["tags"])
    source = e["source"]
    # Match existing format: - [Title](path) | domain | "tag1", "tag2" | source
    parts = [
        f'- [{e["title"]}]({e["path"]})',
        e["domain"],
        tags_str,
        source,
    ]
    return " | ".join(parts) + "\n"


def build_index(snapshot=None) -> str:
    """Build the full index.md content string from the D1 snapshot."""
    entries = _scan_lessons(snapshot)
    lines = [_HEADER]
    for e in entries:
        lines.append(_format_line(e))
    return "".join(lines)


# -- Diff checker --------------------------------------------------------------

def _parse_existing(path: Path) -> list[dict]:
    """Parse existing index.md into a list of {path, title, domain, tags, source}."""
    if not path.exists():
        return []
    entries: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("- ["):
            continue
        # Format: - [Title](path) | domain | "tag1", "tag2" | source
        m = re.match(r"^- \[(.+?)\]\((.+?)\)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*)$", line)
        if not m:
            continue
        title, path_str, domain, tags_raw, source = m.groups()
        # Parse tags
        tags = re.findall(r'"([^"]*)"', tags_raw)
        entries.append(
            {
                "path": path_str.strip(),
                "title": title.strip(),
                "domain": domain.strip(),
                "tags": tags,
                "source": source.strip(),
            }
        )
    return entries


def _diff_entries(old: list[dict], new: list[dict]) -> list[str]:
    """Return human-readable diff lines between old and new index entries."""
    diffs: list[str] = []
    old_by_path = {e["path"]: e for e in old}
    new_by_path = {e["path"]: e for e in new}

    # Removed
    for p in sorted(set(old_by_path) - set(new_by_path)):
        diffs.append(f"REMOVED  {p}: {old_by_path[p]['title']}")

    # Added
    for p in sorted(set(new_by_path) - set(old_by_path)):
        diffs.append(f"ADDED    {p}: {new_by_path[p]['title']}")

    # Changed
    for p in sorted(set(old_by_path) & set(new_by_path)):
        o, n = old_by_path[p], new_by_path[p]
        for field in ("title", "domain", "source"):
            if o[field] != n[field]:
                diffs.append(f"CHANGED  {p} {field}: {o[field]!r} -> {n[field]!r}")
        if o["tags"] != n["tags"]:
            diffs.append(f"CHANGED  {p} tags: {o['tags']} -> {n['tags']}")

    return diffs


# -- CLI -----------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    parser = argparse.ArgumentParser(description="Rebuild lessons/index.md from the D1 snapshot.")
    add_snapshot_args(parser)
    parser.add_argument("--index", default=str(INDEX_PATH), help="index.md path (default: lessons/index.md)")
    parser.add_argument("--check", action="store_true",
                        help="verify only; exit 1 on drift")
    parser.add_argument("--quiet", action="store_true", help="silent on success")
    args = parser.parse_args(argv)
    index_path = Path(args.index)

    try:
        snapshot = load_snapshot_from_args(args)
        new_content = build_index(snapshot)
        new_entries = _scan_lessons(snapshot)
    except SnapshotError as exc:
        print(f"D1 snapshot load failed: {exc}", file=sys.stderr)
        return 2

    if args.check:
        old_entries = _parse_existing(index_path)
        diffs = _diff_entries(old_entries, new_entries)
        if diffs:
            print(f"❌ lessons/index.md is out of sync ({len(diffs)} differences):", file=sys.stderr)
            for d in diffs[:20]:
                print(f"  {d}", file=sys.stderr)
            if len(diffs) > 20:
                print(f"  ... and {len(diffs) - 20} more", file=sys.stderr)
            print("\nFix: python3 scripts/rebuild_lessons_index.py", file=sys.stderr)
            return 1
        if not args.quiet:
            print("✅ lessons/index.md is up to date")
        return 0

    # Rebuild mode
    # Compared before writing: an unchanged corpus must not dirty the tree (2026-12-05).
    write_if_changed(index_path, new_content)
    print(f"✅ Rebuilt lessons/index.md ({len(new_entries)} entries)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())