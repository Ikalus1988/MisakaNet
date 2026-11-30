#!/usr/bin/env python3
"""One daily question: is anything about this site's indexability rotting, and when did a human last
look at Search Console?

Two different failure modes, one report:

1. **Technical regression** — checked by ``scripts/seo_probe.py`` (sitemap, per-crawler status,
   ``<title>``/description/JSON-LD, internal links, robots.txt). This can break silently on a push,
   and a broken robots.txt costs weeks before anyone notices.

2. **Nobody has looked** — the crawled-but-not-indexed count in Search Console is the number that
   actually says whether #5971 worked, and it cannot be collected here: GSC has no unauthenticated
   read path. So the reading lives in ``data/seo-baseline.json``, and this script's other job is to
   notice when that file has gone stale and say so **with the exact instruction to fix it**.

It prints a Markdown report to stdout and exits 1 when there is something to say, 0 when there is
not. The workflow turns that into one issue: opened when the exit code is 1, closed when it is 0 —
the same shape as ``d1-cost.yml``, because a daily "all fine" comment is a comment people mute.

Usage::

    python3 scripts/seo_watch.py                     # probe + baseline age, human-readable
    python3 scripts/seo_watch.py --dry-run           # same, never runs the probe
    python3 scripts/seo_watch.py --skip-probe        # baseline age only
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASELINE = ROOT / "data" / "seo-baseline.json"

#: Rendered verbatim in the issue so the fix is one copy-paste, not a hunt through docs.
GSC_INSTRUCTION = """\
Open <https://search.google.com/search-console?resource_id=https%3A%2F%2Fmisakanet.org%2F> →
**Page indexing** → read *Indexed* and *Crawled — currently not indexed*, then update
`data/seo-baseline.json` with:

    python3 scripts/seo_baseline.py --indexed <N> --crawled-not-indexed <N>

That command moves today's numbers into `previous` and stamps today's date, so the file's git
history stays the trend line."""

#: Kept out of the triple-quoted block above on purpose: a source line that begins with a fenced-code
#: marker trips `.github/workflows/pr-shape-guard.yml` rule 3 ("pasted markdown"), which cannot tell a
#: template string from a paste. Indenting the command four spaces renders identically in Markdown and
#: keeps the guard honest about what it is actually looking for. Measured 2026-11-30, PR #5999.


def load_baseline(path: pathlib.Path = BASELINE) -> dict:
    """Read the baseline, raising a message a reader can act on rather than a bare KeyError."""
    if not path.exists():
        raise SystemExit(f"{path} is missing — the GSC reading has no home, so nothing can age.")
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("measured_on", "indexed", "not_indexed", "not_indexed_breakdown"):
        if key not in data:
            raise SystemExit(f"{path} has no `{key}` — refusing to report a half-filled baseline.")
    return data


def baseline_age_days(baseline: dict, today: dt.date) -> int:
    measured = dt.date.fromisoformat(str(baseline["measured_on"]))
    return (today - measured).days


def delta_line(baseline: dict) -> str | None:
    """`154 → 120 (−34)` when a previous reading exists, else None.

    The direction is the whole point of tracking this number, so it is printed as a signed change
    rather than two figures a reader has to subtract.
    """
    prev = baseline.get("previous") or {}
    if "crawled_not_indexed" not in prev:
        return None
    now = baseline["not_indexed_breakdown"]["crawled_not_indexed"]
    was = prev["crawled_not_indexed"]
    change = now - was
    sign = "+" if change > 0 else ("−" if change < 0 else "±")
    return (f"{was} → {now} ({sign}{abs(change)}) since {prev.get('measured_on', 'the previous reading')}")


def render(baseline: dict, *, today: dt.date, probe_exit: int | None, probe_output: str) -> tuple[str, bool]:
    """Return (markdown, needs_attention).

    `needs_attention` is true for either reason: the probe found something, or the reading is stale.
    A stale reading is not a smaller problem than a broken sitemap — it is the reason nobody noticed
    the last three regressions.
    """
    age = baseline_age_days(baseline, today)
    overdue_after = int(baseline.get("check_interval_days", 7))
    stale = age > overdue_after
    broken = probe_exit not in (0, None)

    out: list[str] = []
    out.append(f"### Search Console reading — {baseline['measured_on']} ({age} day(s) ago)")
    out.append("")
    out.append(f"- Indexed: **{baseline['indexed']}**")
    out.append(f"- Not indexed: **{baseline['not_indexed']}**")

    breakdown = baseline["not_indexed_breakdown"]
    out.append(f"  - crawled, not indexed: **{breakdown['crawled_not_indexed']}** ← the one #5971 targets")
    others = ", ".join(f"{k} {v}" for k, v in breakdown.items() if k != "crawled_not_indexed")
    out.append(f"  - the rest: {others}")

    line = delta_line(baseline)
    if line:
        out.append("")
        out.append(f"Change in crawled-not-indexed: **{line}**")
    else:
        out.append("")
        out.append("_No previous reading recorded yet, so there is no direction to report._")

    if stale:
        out.append("")
        out.append(f"⚠️ **Overdue** — this reading is {age} days old and the interval is "
                   f"{overdue_after}. Until it is refreshed, the number above describes a site that "
                   f"no longer exists, and a regression in it would be invisible.")
        out.append("")
        out.append(GSC_INSTRUCTION)

    out.append("")
    out.append("### Technical surface")
    out.append("")
    if probe_exit is None:
        out.append("_Skipped (`--skip-probe`)._")
    elif probe_exit == 0:
        out.append("✅ sitemap, per-crawler status, page head, internal links and robots.txt all pass.")
    else:
        out.append(f"❌ `scripts/seo_probe.py` exited {probe_exit} — it prints the reason underneath.")
        if probe_output.strip():
            out.append("")
            out.append("```")
            out.append(probe_output.strip()[-3000:])
            out.append("```")

    out.append("")
    out.append("<sub>Trend is `git log -p data/seo-baseline.json` — the file changes only when a human "
               "reads Search Console, so every diff is a real measurement, not a scheduled guess.</sub>")

    return "\n".join(out), (stale or broken)


def run_probe(argv: list[str] | None = None) -> tuple[int, str]:
    """Run the probe as a subprocess so its own exit code stays the verdict (no re-judging here)."""
    cmd = argv or [sys.executable, str(ROOT / "scripts" / "seo_probe.py"), "--sample", "8"]
    try:
        # `encoding=` is not optional here. Without it `text=True` decodes the child's output with the
        # *locale* codec — cp936/GBK on a Windows host — and the probe's ✅/❌ and the `—` in its
        # headers die inside the reader thread with a UnicodeDecodeError. Measured 2026-11-30: the
        # thread raised, `returncode` still came back 0, and the report printed "all pass" while the
        # probe's actual findings had been thrown away. A verdict that survives its own output being
        # lost is the exact shape of failure this repository keeps finding.
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=300, check=False,
                              # Belt and braces: the probe reconfigures its own stdout, but a child
                              # started with a piped stdout inherits the locale codec (cp936 here),
                              # not the parent's. Measured 2026-11-30: without this the probe died
                              # printing its first ✅ and the watcher reported it as a real failure.
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except (subprocess.TimeoutExpired, OSError) as exc:
        return 2, f"probe could not run: {type(exc).__name__}: {exc}"
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _force_utf8_stdout() -> None:
    """Write UTF-8 no matter what codec the host console advertises.

    The report contains ✅/❌/—, and a Windows console reports cp936, where `print` raises
    `UnicodeEncodeError` on the first of them. Reconfiguring costs nothing on Linux (already UTF-8)
    and turns a dead report into a readable one here. It is also why the CI step sets
    `PYTHONIOENCODING` — belt and braces, because a monitor that dies on its own output is worse than
    no monitor: the job goes red for a reason that has nothing to do with the site.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):     # pragma: no cover - exotic stdout wrappers
                pass


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--baseline", type=pathlib.Path, default=BASELINE)
    ap.add_argument("--today", default=None, help="ISO date; defaults to today (tests pin it)")
    ap.add_argument("--skip-probe", action="store_true", help="baseline age only, no network")
    ap.add_argument("--dry-run", action="store_true", help="alias for --skip-probe")
    args = ap.parse_args(argv)

    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    baseline = load_baseline(args.baseline)

    if args.skip_probe or args.dry_run:
        probe_exit, probe_output = None, ""
    else:
        probe_exit, probe_output = run_probe()

    markdown, attention = render(baseline, today=today, probe_exit=probe_exit, probe_output=probe_output)
    print(markdown)
    return 1 if attention else 0


if __name__ == "__main__":
    sys.exit(main())
