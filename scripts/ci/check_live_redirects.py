#!/usr/bin/env python3
"""Sample the deployed legacy redirects (ASCII + non-ASCII) after a publish.

The site's 301 table is ``docs/_redirects`` (generated from the sticky slug map and the persisted
old-path -> lesson-id map in ``data/lesson_redirects.json``).  A rule present in the local file is
not proof it works on Cloudflare: on 2026-12-30 live sampling found ASCII-source rules answering
301 while every sampled non-ASCII-source rule answered 404 even though those rules were in the
deployed file (148 rules affected).  This probe is the post-deploy gate for the fix: it reads the
same persisted maps the generator uses, builds an ASCII probe and a non-ASCII probe, sends requests
with redirects disabled, and requires ``301`` with a ``Location`` resolving to the current lesson
page (percent-decoded so a Unicode target and a percent-encoded one compare equal).

Usage:
    python3 scripts/ci/check_live_redirects.py [--base https://misakanet.org]
                                           [--attempts 5] [--interval 6]
Exit: 0 all probes matched; 1 mismatch/HTTP failure; 2 missing input/maps.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from json import JSONDecodeError
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO))
_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from console_utf8 import force_utf8_streams
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams

MANIFEST = Path("docs") / ".generated-pages.json"
STICKY_MANIFEST = Path("data") / "lesson-pages-manifest.json"
HISTORICAL = Path("data") / "lesson_redirects.json"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_status(url: str, timeout: int = 30) -> tuple[int, str | None]:
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "misakanet-live-redirects-check"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get("Location")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Location")


def load_maps(root: Path = REPO) -> tuple[dict[str, str], dict[str, str]]:
    try:
        manifest_path = root / MANIFEST
        if not manifest_path.is_file():
            manifest_path = root / STICKY_MANIFEST
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        historical_payload = json.loads((root / HISTORICAL).read_text(encoding="utf-8"))
    except (OSError, JSONDecodeError) as exc:
        raise SystemExit(f"missing/invalid redirect inputs: {exc}")
    slugs = manifest.get("slugs")
    aliases = historical_payload.get("aliases")
    if not isinstance(slugs, dict) or not slugs:
        raise SystemExit(f"{MANIFEST.as_posix()} has no slug map")
    if not isinstance(aliases, dict) or not aliases:
        raise SystemExit(f"{HISTORICAL.as_posix()} has no aliases")
    return slugs, aliases


def build_probes(slugs: dict[str, str], aliases: dict[str, str]) -> list[dict]:
    """Deterministic probes: one ASCII id->slug alias and one non-ASCII old path.

    Both are read from the persisted state rather than hardcoded, so the probe follows the corpus.
    """
    probes: list[dict] = []
    for lesson_id, slug in sorted(slugs.items()):
        if lesson_id != slug and lesson_id.isascii():
            probes.append({
                "kind": "ascii-id",
                "source": f"/lessons/{lesson_id}/",
                "expected": f"/lessons/{slug}/",
            })
            break
    for old_path, lesson_id in sorted(aliases.items()):
        if not any(ord(ch) > 127 for ch in old_path):
            continue
        slug = slugs.get(lesson_id)
        if slug:
            probes.append({
                "kind": "non-ascii-historical",
                "source": old_path,
                "expected": f"/lessons/{slug}/",
            })
            break
    if not any(p["kind"] == "non-ascii-historical" for p in probes):
        for lesson_id, slug in sorted(slugs.items()):
            if lesson_id != slug and any(ord(ch) > 127 for ch in lesson_id):
                probes.append({
                    "kind": "non-ascii-id",
                    "source": f"/lessons/{lesson_id}/",
                    "expected": f"/lessons/{slug}/",
                })
                break
    if not probes:
        raise SystemExit("no legacy redirect probes could be derived from the maps")
    return probes


def _logical(path: str | None) -> str:
    return urllib.parse.unquote(path or "")


def check(base: str, root: Path = REPO, *, fetch=None, attempts: int = 1,
          interval: float = 0.0, sleep=time.sleep) -> tuple[bool, dict]:
    fetch = fetch or fetch_status
    slugs, aliases = load_maps(root)
    probes = build_probes(slugs, aliases)
    base = base.rstrip("/")
    results = []
    ok = True
    for probe in probes:
        url = f"{base}{urllib.parse.quote(probe['source'], safe='/')}"
        expected = probe["expected"]
        last = None
        matched = False
        for attempt in range(1, max(1, attempts) + 1):
            status, location = fetch(url)
            last = (status, location)
            if status == 301 and _logical(location) == expected:
                matched = True
                break
            if attempt < max(1, attempts):
                sleep(interval)
        if not matched:
            ok = False
        results.append({
            "kind": probe["kind"],
            "source": probe["source"],
            "url": url,
            "expected": expected,
            "status": last[0] if last else None,
            "location": last[1] if last else None,
            "match": matched,
            "attempts": attempt if last else 0,
        })
    return ok, {"base": base, "probes": results}


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="https://misakanet.org")
    ap.add_argument("--attempts", type=int, default=1)
    ap.add_argument("--interval", type=float, default=0.0)
    ap.add_argument("--root", type=Path, default=REPO, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    ok, result = check(args.base, args.root, attempts=args.attempts, interval=args.interval)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
