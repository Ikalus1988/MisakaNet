#!/usr/bin/env python3
"""Sync the npm-packed files of `packages/pi-misakanet/` into the Cindy plugin package.

The Pi extension inside the Cindy plugin is a generated adapter, not a second copy maintained by
hand. The source of truth is `packages/pi-misakanet/package.json`'s `files` list (plus
`package.json` itself, which npm always packs); tests and anything not listed are excluded. Files
are copied byte-for-byte, and stale files under `.cindy-plugin/adapters/pi/` are removed so the
directory always equals the expected npm-packed tree.

Usage:
    python scripts/sync_cindy_plugin_pi_adapter.py          # sync in place
    python scripts/sync_cindy_plugin_pi_adapter.py --check  # exit 1 on drift, write nothing
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SOURCE = REPO / "packages" / "pi-misakanet"
TARGET = REPO / ".cindy-plugin" / "adapters" / "pi"


def _excluded(relative: str) -> bool:
    parts = relative.split("/")
    return "tests" in parts or relative.startswith("tests/")


def expected_files(source: Path | None = None) -> dict[str, bytes]:
    """The exact relative-path -> bytes map npm would pack, minus tests/."""
    source = SOURCE if source is None else Path(source)
    package_json = source / "package.json"
    manifest = json.loads(package_json.read_text(encoding="utf-8"))
    patterns = manifest.get("files", [])
    selected: set[str] = {"package.json"}

    for pattern in patterns:
        if not isinstance(pattern, str) or not pattern:
            raise ValueError(f"package.json has an invalid files entry: {pattern!r}")
        clean = pattern.replace("\\", "/")
        if clean.startswith("./"):
            clean = clean[2:]
        clean = clean.rstrip("/")
        path = source / clean
        if path.is_dir():
            for item in sorted(path.rglob("*")):
                if item.is_file():
                    rel = item.relative_to(source).as_posix()
                    if not _excluded(rel):
                        selected.add(rel)
        elif any(char in clean for char in "*?["):
            matches = [item for item in source.glob(clean) if item.is_file()]
            if not matches:
                raise ValueError(f"files entry {pattern!r} matched no files in {source}")
            for item in sorted(matches):
                rel = item.relative_to(source).as_posix()
                if not _excluded(rel):
                    selected.add(rel)
        elif path.is_file():
            rel = path.relative_to(source).as_posix()
            if not _excluded(rel):
                selected.add(rel)
        else:
            raise ValueError(f"files entry {pattern!r} does not exist under {source}")

    return {
        rel: (source / rel).read_bytes()
        for rel in sorted(selected)
    }


def _actual_files(target: Path | None = None) -> dict[str, bytes]:
    target = TARGET if target is None else Path(target)
    if not target.exists():
        return {}
    return {
        path.relative_to(target).as_posix(): path.read_bytes()
        for path in sorted(target.rglob("*"))
        if path.is_file()
    }


def drift(
    source: Path | None = None, target: Path | None = None
) -> tuple[list[str], list[str], list[str]]:
    """Return (missing, stale, modified) relative paths between expected and target."""
    source = SOURCE if source is None else Path(source)
    target = TARGET if target is None else Path(target)
    expected = expected_files(source)
    actual = _actual_files(target)
    missing = sorted(set(expected) - set(actual))
    stale = sorted(set(actual) - set(expected))
    modified = sorted(
        rel for rel in set(expected) & set(actual)
        if expected[rel] != actual[rel]
    )
    return missing, stale, modified


def sync(
    source: Path | None = None, target: Path | None = None
) -> tuple[int, int, int]:
    """Write the expected tree and remove stale files; returns (written, removed, unchanged)."""
    source = SOURCE if source is None else Path(source)
    target = TARGET if target is None else Path(target)
    expected = expected_files(source)
    actual = _actual_files(target)
    target.mkdir(parents=True, exist_ok=True)

    written = 0
    unchanged = 0
    for rel, payload in expected.items():
        destination = target / rel
        if rel in actual and actual[rel] == payload:
            unchanged += 1
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payload)
        written += 1

    removed = 0
    for rel in sorted(set(actual) - set(expected)):
        path = target / rel
        if path.exists():
            path.unlink()
            removed += 1

    # Drop directories that only held stale files, but keep the adapter root itself.
    for directory in sorted(
        (path for path in target.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    ):
        try:
            directory.rmdir()
        except OSError:
            pass

    return written, removed, unchanged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="report drift without writing")
    args = parser.parse_args(argv)

    try:
        if args.check:
            missing, stale, modified = drift()
            if missing or stale or modified:
                print("Pi adapter drift detected:", file=sys.stderr)
                for label, paths in (("missing", missing), ("stale", stale), ("modified", modified)):
                    for rel in paths:
                        print(f"  {label}: {rel}", file=sys.stderr)
                print(
                    "Run `python scripts/sync_cindy_plugin_pi_adapter.py` to regenerate it.",
                    file=sys.stderr,
                )
                return 1
            print(f"Pi adapter in sync ({len(expected_files())} files)")
            return 0
        written, removed, unchanged = sync()
        print(
            f"Pi adapter synced: {written} written, {removed} removed, "
            f"{unchanged} unchanged"
        )
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Pi adapter sync failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
