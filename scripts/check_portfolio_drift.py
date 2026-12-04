#!/usr/bin/env python3
"""Does the portfolio site still quote the numbers the corpus actually has?

The site (`https://ikalus1988.github.io/`) and the Profile README quote absolute
counts — lessons, stars, MCP tools. Those numbers are produced by
`update-badges.yml` into `data/badges/*.json` on the `data` branch, but nothing
ever compared the *published prose* against them, so the pages could drift
indefinitely and no workflow would notice.

Measured 2026-12-03: the badge said `1236` lessons, the site and the Profile
README said `1,200` — off by 36, on a page whose whole argument is "every number
is checkable". `MisakaNet`'s own rule (`README.zh-CN.md`: the numbers that move
are the badges) covers the repository's README but not these two surfaces.

What this measures, and only this:

* the *insensitive* forms (`1.2k+`, `1,200+`) — a `+` claim is a floor, so the
  site may only ever be behind the corpus, never ahead of it;
* any bare `N,NNN` that appears next to the word "lessons" — still accepted, but
  reported as a finding so an absolute number does not quietly come back.

Three verdicts, and they must not blur (the same discipline as
`registry-drift-watch.yml`):

* **consistent** (exit 0) — every floor claim is at or below the badge, and no
  bare absolute count is quoted;
* **drift** (exit 1) — a page claims more than the corpus has, or quotes an
  absolute count. Reported; the run stays green.
* **could not answer** (exit 2) — a page did not load or the badge did not
  parse. The run is **red** and no verdict is written: "we could not ask" is not
  evidence that the number is wrong.

Read-only: GET requests and one `git show` against `origin/data`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request

DEFAULT_SITE = "https://ikalus1988.github.io/"
DEFAULT_BADGE_REF = "origin/data"
BADGE_PATH = "badges/lessons.json"
DEFAULT_TIMEOUT = 20

#: The pages that quote corpus numbers. `/notes/` and `/activity/` are included
#: because the same sentence was copy-pasted into them at some point.
PAGES = ("", "architecture/", "now/", "activity/", "notes/")

#: `1.2k+`, `1,200+`, `1 200+` — a claim with a floor. The `+` is what makes it
#: survive a growing corpus, which is the whole point of the convention.
FLOOR = re.compile(r"(\d[\d.,]*)\s*k?\+\s+(?:verified\s+)?lessons", re.I)

#: `1,200` with no `+`. Not rejected on its own — it is reported so an absolute
#: number cannot come back unnoticed.
ABSOLUTE = re.compile(r"(?<![\d.])(\d{1,3}(?:[,.]\d{3})+)\s+(?:verified\s+)?lessons", re.I)

#: `1.2k` — a thousands suffix without a `+`, same treatment as an absolute.
K_FORM = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)k\s+(?:verified\s+)?lessons", re.I)


def _to_number(text: str, *, k: bool = False) -> int:
    """`1,200` / `1 200` / `1.2k` → int. Raises ValueError on nonsense."""
    if k:
        return int(round(float(text.replace(",", "")) * 1000))
    return int(re.sub(r"[.,\s]", "", text))


def fetch(url: str, timeout: int = DEFAULT_TIMEOUT) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "misakanet-drift-watch"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 — fixed https URL
        return response.read().decode("utf-8", errors="replace")


def read_badge(ref: str) -> int:
    """The lesson count on the badge branch, through git so no token is needed."""
    out = subprocess.run(
        ["git", "show", f"{ref}:{BADGE_PATH}"],
        capture_output=True, text=True, check=False,
        # UTF-8 is what `update-badges.yml` writes; unnamed, the child's bytes are decoded with the
        # host locale (cp936 on Windows), and a non-ASCII byte there surfaces as `stdout is None`
        # rather than as a decode error — a verdict lost instead of raised.
        encoding="utf-8", errors="replace",
    )
    if out.returncode != 0:
        raise RuntimeError(f"git show {ref}:{BADGE_PATH} failed: {out.stderr.strip()}")
    message = json.loads(out.stdout)["message"]
    return int(str(message).replace(",", "").strip())


def scan(html: str) -> tuple[list[str], list[str]]:
    """(floor claims found, bare-absolute findings) — as the raw matched text."""
    floors = [m.group(0) for m in FLOOR.finditer(html)]
    absolutes = [m.group(0) for m in ABSOLUTE.finditer(html)]
    k_without_plus = [m.group(0) for m in K_FORM.finditer(html)]
    return floors, absolutes + k_without_plus


def compare(floor: str, truth: int) -> int:
    """The number a floor claim asserts. `1.2k+` → 1200."""
    lowered = floor.lower()
    match_k = re.search(r"(\d+(?:\.\d+)?)k", lowered)
    if match_k:
        return _to_number(match_k.group(1), k=True)
    match_n = re.search(r"(\d[\d.,]*)", lowered)
    if not match_n:
        raise ValueError(f"no number in {floor!r}")
    return _to_number(match_n.group(1))


def run(site: str, ref: str, timeout: int = DEFAULT_TIMEOUT) -> tuple[int, list[str]]:
    truth = read_badge(ref)
    lines: list[str] = [f"badge ({ref}:{BADGE_PATH}) says **{truth}** lessons", ""]
    drift = False

    for page in PAGES:
        url = site.rstrip("/") + "/" + page
        try:
            html = fetch(url, timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            lines.append(f"- `{url}` - COULD NOT READ ({exc})")
            return 2, lines

        floors, absolutes = scan(html)
        # The homepage carries the same sentence in the HTML and again inside the
        # inline terminal script, so the same claim is matched twice; report a
        # claim once per page.
        floors = list(dict.fromkeys(floors))
        absolutes = list(dict.fromkeys(absolutes))
        if not floors and not absolutes:
            lines.append(f"- `{url}` - quotes no absolute lesson count")
            continue

        for floor in floors:
            claimed = compare(floor, truth)
            if claimed > truth:
                drift = True
                lines.append(f"- `{url}` - claims `{floor}` ({claimed}) but the corpus has {truth} - AHEAD OF THE CORPUS")
            else:
                lines.append(f"- `{url}` - `{floor}` ({claimed}) <= {truth} - ok")
        for absolute in absolutes:
            drift = True
            lines.append(f"- `{url}` - quotes `{absolute}` - an absolute count will drift; use `1.2k+` instead")

    return (1 if drift else 0), lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--site", default=DEFAULT_SITE, help="portfolio base URL")
    parser.add_argument("--badge-ref", default=DEFAULT_BADGE_REF, help="git ref holding the badge")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    args = parser.parse_args(argv)

    try:
        code, lines = run(args.site, args.badge_ref, args.timeout)
    except Exception as exc:  # noqa: BLE001 — a failure to measure is a verdict of its own
        print(f"could not measure: {exc}")
        return 2

    print("\n".join(lines))
    print()
    print({0: "consistent", 1: "drift", 2: "could not answer"}[code])
    return code


if __name__ == "__main__":
    sys.exit(main())
