#!/usr/bin/env python3
"""Sync BM25 search index to Worker KV (manual / forced sync).

NOTE (2026-09-12): the worker now builds and stores this index by itself in its
cron (`refreshSearchIndex` in workers/register-proxy-sw.js), which is why
production search no longer depends on this script — and no longer silently
degrades to the naive matcher when nobody runs it. Keep this for a forced
rebuild; it needs the worker's SYNC_TOKEN (and the same value in the repo
secrets to be usable from CI).

The index input is driven by the D1 lesson snapshot: with no ``--index`` this script builds the
BM25 index straight from a verified D1 snapshot (live or ``--snapshot-dir`` / a materialized
snapshot from ``scripts/d1_lesson_snapshot.py``), exactly like ``build_worker_index.py``.  The
legacy ``--index`` path is kept for a prebuilt index file; no Git ``lessons/`` input is read.

Usage:
    python scripts/sync_index_to_kv.py                       # build from live D1, then upload
    python scripts/sync_index_to_kv.py --snapshot-dir /tmp/d1-snapshot --dry-run
    python scripts/sync_index_to_kv.py --index data/worker-index.json

Environment variables:
    SYNC_TOKEN: Authentication token for the sync endpoint
    WORKER_URL: Worker URL (default: https://misakanet.org)
    MISAKANET_D1_SNAPSHOT_DIR: materialized D1 snapshot directory
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import build_worker_index as bwi  # noqa: E402
from scripts.d1_lesson_snapshot import (  # noqa: E402
    SnapshotError,
    add_snapshot_args,
    load_snapshot_from_args,
)


def validate_index(index: dict) -> dict:
    if not index.get("version") or not index.get("terms") or not index.get("docs"):
        raise ValueError("Invalid index format")
    return index


def sync_index_payload(index: dict, worker_url: str, sync_token: str) -> dict:
    """Upload an already-built index dict to the Worker KV endpoint."""
    validate_index(index)
    url = f"{worker_url}/api/search-index"
    data = json.dumps(index).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "X-Sync-Token": sync_token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8") if e.fp else str(e)
        raise RuntimeError(f"HTTP {e.code}: {error_body}")


def sync_index(index_path: str, worker_url: str, sync_token: str) -> dict:
    """Sync a prebuilt index JSON file to Worker KV."""
    with open(index_path, "r", encoding="utf-8") as f:
        index = json.load(f)
    return sync_index_payload(index, worker_url, sync_token)


def index_from_snapshot(args) -> dict:
    snapshot = load_snapshot_from_args(args)
    return bwi.build_index_from_snapshot(snapshot, args.k1, args.b)


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="Sync BM25 search index to Worker KV from the D1 snapshot"
    )
    add_snapshot_args(parser)
    parser.add_argument(
        "--index",
        default=None,
        help="optional prebuilt index JSON (default: build from the D1 lesson snapshot)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="optional path to write the index built from the D1 snapshot",
    )
    parser.add_argument("--k1", type=float, default=bwi.DEFAULT_K1)
    parser.add_argument("--b", type=float, default=bwi.DEFAULT_B)
    parser.add_argument(
        "--worker-url",
        default=os.environ.get("WORKER_URL", "https://misakanet.org"),
        help="Worker URL (default: WORKER_URL env or https://misakanet.org)",
    )
    parser.add_argument(
        "--sync-token",
        default=os.environ.get("SYNC_TOKEN"),
        help="Sync token (default: SYNC_TOKEN env)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="build/validate the index and print its shape without uploading",
    )
    args = parser.parse_args(argv)

    try:
        if args.index:
            with open(args.index, "r", encoding="utf-8") as f:
                index = json.load(f)
            source = args.index
        else:
            index = index_from_snapshot(args)
            source = "D1 lesson snapshot"
            if args.output:
                out = Path(args.output)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")),
                               encoding="utf-8")
        validate_index(index)
    except (SnapshotError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(2)

    if args.dry_run:
        print(json.dumps({
            "dry_run": True,
            "source": source,
            "docCount": index.get("docCount", len(index.get("docs", []))),
            "termCount": len(index.get("terms", {})),
            "version": index.get("version"),
        }, ensure_ascii=False))
        return 0

    if not args.sync_token:
        print("Error: SYNC_TOKEN not set", file=sys.stderr)
        sys.exit(1)

    print(f"Syncing index from {source}...")
    result = sync_index_payload(index, args.worker_url, args.sync_token)
    print(f"Success! {result['docCount']} documents, {result['termCount']} terms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
