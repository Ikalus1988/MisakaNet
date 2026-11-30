#!/usr/bin/env python3
"""Is misakanet.org's lesson corpus actually indexable? — one command, no setup.

Run this **before** submitting a sitemap anywhere, and again a week later. It answers the four
questions a search console will eventually answer anyway, but in seconds and with the numbers visible:

  1. Is `sitemap.xml` reachable, well-formed, and how many URLs does it list?
  2. Does every listed URL answer `200` (a sitemap full of 301/404 is a crawl-budget leak)?
  3. Do lesson pages carry the things a crawler reads (`<title>`, `meta description`, JSON-LD)?
  4. Do the three named AI/search crawlers get the page, or a block?

Why this file rather than "look in Search Console": GSC answers these only after it has crawled, which
takes days and reports one aggregate per week. The same facts are one HTTP request away, and a *wrong*
answer here is a bug you can fix before waiting a week to be told about it.

Usage:
    python3 scripts/seo_probe.py                       # the standard sample
    python3 scripts/seo_probe.py --sample 40           # more URLs
    python3 scripts/seo_probe.py --base https://staging.example  # any host

Exit status: 0 when every check passes, 1 otherwise, 2 when the sitemap cannot be read at all.
"""
from __future__ import annotations

import argparse
import random
import re
import sys
import urllib.error
import urllib.parse
import urllib.request


def _force_utf8_stdout() -> None:
    """Write UTF-8 regardless of the host console's codec.

    Every line of this report starts with ✅ or ❌. A Windows console reports cp936, where printing
    either raises `UnicodeEncodeError` — measured 2026-11-30: the script died on the first line of its
    own output, which reads as "the sitemap is broken" to anyone running it locally. It never showed
    up in CI because the runner is UTF-8; that is a property of the runner, not of the script.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):     # pragma: no cover - exotic stdout wrappers
                pass


BASE = "https://misakanet.org"

#: The crawlers this repository explicitly welcomes in `docs/robots.txt`. They are also the three that
#: feed AI answer engines (ChatGPT Search / Copilot / Perplexity), which is the audience this corpus
#: exists for — so "does the page come back" is worth asking with their own User-Agent.
CRAWLERS = {
    "Googlebot": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "OAI-SearchBot": "Mozilla/5.0 (compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot)",
    "PerplexityBot": "Mozilla/5.0 (compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)",
}

LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")


#: Characters that are legal in an IRI but not in a URI: every non-ASCII (Chinese lesson slugs are
#: common in this corpus) and the space. `urllib` sends `Request(url)` byte-for-byte, so an
#: un-percent-encoded path reaches the origin as a raw UTF-8 sequence — measured 2026-11-29: the
#: Chinese-slug pages answered **404** to a raw request and **200** to the encoded form. That is a
#: property of the *client*, not of the site, and a probe that gets it wrong reports a false outage.
_IRI_SAFE = "/:?=&%#~+@!$'()*,;[]"


def _encode_iri(url: str) -> str:
    return urllib.parse.quote(url, safe=_IRI_SAFE)


def fetch(url: str, ua: str, *, timeout: int = 30) -> tuple[int, dict[str, str], bytes]:
    """One GET, no redirect following — a redirect is a finding, not a shortcut."""
    req = urllib.request.Request(_encode_iri(url), headers={"User-Agent": ua, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), b""
    except Exception as exc:                                    # noqa: BLE001 — report, do not raise
        return 0, {"x-error": f"{type(exc).__name__}: {exc}"}, b""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--sample", type=int, default=8, help="lesson URLs to check (sampled at random)")
    ap.add_argument("--seed", type=int, default=0, help="sample seed; 0 = random each run")
    args = ap.parse_args(argv)
    _force_utf8_stdout()

    base = args.base.rstrip("/")
    failures: list[str] = []

    print(f"== {base} ==")

    # 1. the sitemap itself
    status, headers, body = fetch(f"{base}/sitemap.xml", CRAWLERS["Googlebot"])
    if status != 200 or not body:
        print(f"❌ /sitemap.xml -> {status} {headers.get('x-error', '')}")
        print("   Nothing else can be checked without it. A sitemap that 404s or 500s is the first")
        print("   thing a search console reports, and the last thing anyone looks at.")
        return 2
    locs = LOC_RE.findall(body.decode("utf-8", "replace"))
    lesson_locs = [u for u in locs if "/lessons/" in u]
    print(f"✅ /sitemap.xml  200 · {len(body):,} bytes · {len(locs)} urls ({len(lesson_locs)} lessons)")
    print(f"   cache-control: {headers.get('Cache-Control', '<none>')}")
    if "max-age=0" in headers.get("Cache-Control", ""):
        failures.append("sitemap.xml is served with max-age=0 — every crawl re-reads 225 KB from origin")
    if not lesson_locs:
        failures.append("the sitemap lists no lesson URLs — the corpus is not in it")

    # 2. a sample of lesson URLs, asked with each crawler's own User-Agent
    if lesson_locs:
        rng = random.Random(args.seed or None)
        sample = rng.sample(lesson_locs, min(args.sample, len(lesson_locs)))
        print(f"\n-- {len(sample)} lesson URLs, as each named crawler --")
        for url in sample:
            row = []
            for name, ua in CRAWLERS.items():
                status, headers, body = fetch(url, ua)
                row.append(f"{name}={status}")
                if status != 200:
                    failures.append(f"{url} answered {status} to {name}")
            name_part = url.rsplit("/", 2)[-2][:44] if url.endswith("/") else url.rsplit("/", 1)[-1][:44]
            print(f"  {'  '.join(row):<58} {name_part}")

        # 3. what a crawler actually reads on one page
        print("\n-- page head (first lesson, as Googlebot) --")
        _status, _h, page = fetch(sample[0], CRAWLERS["Googlebot"])
        text = page.decode("utf-8", "replace")
        has_title = bool(re.search(r"<title>[^<]{5,}</title>", text))
        has_desc = "name=\"description\"" in text
        has_jsonld = "application/ld+json" in text
        for label, ok in (("<title>", has_title), ("meta description", has_desc),
                          ("JSON-LD", has_jsonld)):
            print(f"   {'✅' if ok else '❌'} {label}")
            if not ok:
                failures.append(f"lesson page has no {label}")

        # 4. internal links: the crawl path into the rest of the corpus
        links = len(set(re.findall(r'href="(/lessons/[^"]+)"', text)))
        print(f"   {'✅' if links else '❌'} {links} link(s) to other lessons on this page")
        if not links:
            failures.append("lesson pages do not link to each other — the corpus is a set of islands")

    # 5. robots.txt tells the same story as the pages
    print("\n-- robots.txt --")
    status, _h, robots = fetch(f"{base}/robots.txt", CRAWLERS["Googlebot"])
    rtext = robots.decode("utf-8", "replace") if status == 200 else ""
    if status != 200:
        failures.append(f"robots.txt answered {status}")
        print(f"❌ robots.txt -> {status}")
    else:
        for name in ("OAI-SearchBot", "PerplexityBot", "Googlebot"):
            allowed = bool(re.search(rf"User-agent:\s*{name}\s*\n\s*Allow:\s*/", rtext, re.I))
            blanket = bool(re.search(r"User-agent:\s*\*\s*\n\s*Allow:\s*/", rtext, re.I))
            ok = allowed or blanket
            print(f"   {'✅' if ok else '❌'} {name} allowed")
            if not ok:
                failures.append(f"robots.txt does not allow {name}")

    print()
    if failures:
        print(f"❌ {len(failures)} problem(s):")
        for f in failures[:12]:
            print(f"   - {f}")
        if len(failures) > 12:
            print(f"   … and {len(failures) - 12} more")
        return 1
    print("✅ every check passed — this site is indexable as configured.")
    print("   Next: submit the sitemap URL (not each page) to each search console, and re-run this")
    print("   after a week to see whether the crawl followed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
