#!/usr/bin/env python3
"""Replay the 267-query retrieval benchmark against a live endpoint — and report what it measured.

This is deliberately **not** the 2026-10-27 report's shape. That one had two arms (BM25 vs
BM25+semantic fallback) over one eval worker and a 300-lesson corpus, with `MISAKANET_SEMANTIC`
toggled between them. None of that exists today:

* the `misakanet-eval` worker was never committed (the report says so itself);
* `MISAKANET_SEMANTIC` / `MISAKANET_CJK_FUSE` are **deploy-level** variables with no per-request
  switch, so a live endpoint can only be measured as one arm;
* the production corpus is 1200 rows against that run's 300, and the ranking changed three times
  after 2026-10-27 (`b 0.75 -> 0.5`, superseded-lesson demotion, CJK fusion).

So a number from this script is a **new baseline**, not a re-measurement of 0.446. It refuses to
print a "delta vs 0.446" column for that reason — the two numbers come from different corpora and
different implementations, and putting them side by side is how a benchmark becomes decoration.

Scoring is the original's: top-5 retrieved, the target counted at rank 1/3/5, no result = no_match.

The aggregate is reported **and** split by the two axes the 2026-10-27 report published on —
`lang` and `overlap_bucket` — because the 267 queries are synthetic: `high`-overlap rows are
near-paraphrases of the target lesson, `low`-overlap rows are the only ones that speak to real
phrasing, and one number averaging the two reads as if the whole set were realistic (#6139).

Usage:
    python3 scripts/benchmarks/bench_live_267.py                    # human-readable
    python3 scripts/benchmarks/bench_live_267.py --json out.json    # machine-readable
    python3 scripts/benchmarks/bench_live_267.py --limit 20          # a smoke run before spending 9 minutes
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
QUERIES = REPO / "docs" / "benchmarks" / "retrieval-l1-267-queries.jsonl"
ENDPOINT = "https://misakanet.org/mcp"
#: The original paced 30 queries/minute and so does this: the endpoint has a burst guard, and a
#: run that spends half its queries on 429s measures the guard instead of the retrieval.
DELAY_S = 2.0
HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "MCP-Protocol-Version": "2025-06-18",
    "Origin": "https://misakanet.org",
    "User-Agent": "MisakaNet-bench-l1-267",
}


#: The two axes the 2026-10-27 report split on. Kept in one place because the offline arm
#: (`scripts/benchmarks/bench_267_buckets.mjs`) reports the same table and the two must agree
#: (`tests/test_bench_267_buckets_agree.py` compares them on a fixture rather than trusting the pair).
BUCKET_KEYS = ("lang", "overlap_bucket")


def _rate(part: int, whole: int) -> float:
    return 0.0 if whole == 0 else round(part / whole, 3)


def bucket_rates(rows: list[dict]) -> dict:
    """Rates per value of each bucket key, and per (lang x overlap) pair.

    `rows` are per-query results (`{lang, overlap_bucket, rank, no_match, ids, ok}`), `rank` 1-based
    or `None`, `ok=False` for a call that never answered.

    Three rules, each of which has a plausible-looking wrong version:

    * a transport failure never enters a denominator — a reset connection and a genuine `no_match`
      both have zero results, and making that mistake once turned 20 resets into a 31% recall
      "collapse" in `bench_zh_crosslingual.py`;
    * a bucket with no successful row is **absent**, not present-with-zero: a zero reads as
      "measured, nothing worked", the opposite of "there was nothing to measure";
    * every rate travels with its `n`.
    """
    ok = [r for r in rows if r.get("ok", True)]
    out: dict = {
        "n_total": len(rows),
        "transport_failures": len(rows) - len(ok),
        "buckets": {},
    }

    def add(name: str, sub: list[dict]) -> None:
        if not sub:
            return
        n = len(sub)
        out["buckets"][name] = {
            "n": n,
            "R@1": _rate(sum(1 for r in sub if r.get("rank") == 1), n),
            "R@3": _rate(sum(1 for r in sub if r.get("rank") and r["rank"] <= 3), n),
            "R@5": _rate(sum(1 for r in sub if r.get("rank") and r["rank"] <= 5), n),
            "no_match": _rate(sum(1 for r in sub if r.get("no_match")), n),
            # A miss that returned *something* never reaches the semantic fallback (it is gated on an
            # empty result set), so the two kinds of miss are counted apart.
            "miss_with_results": sum(1 for r in sub if r.get("rank") is None and r.get("ids")),
            "miss_with_no_results": sum(1 for r in sub if r.get("rank") is None and not r.get("ids")),
        }

    # The key space comes from **every** row, failures included, so a bucket whose every query failed
    # is filtered out by `add` rather than never being named.
    for key in BUCKET_KEYS:
        for value in sorted({r.get(key) for r in rows if r.get(key) is not None}):
            add(f"{key}/{value}", [r for r in ok if r.get(key) == value])
    for lang in sorted({r.get("lang") for r in rows if r.get("lang") is not None}):
        for overlap in ("high", "low"):
            add(f"{lang}/{overlap}",
                [r for r in ok if r.get("lang") == lang and r.get("overlap_bucket") == overlap])
    return out


def render_buckets(summary: dict, rows: list[dict]) -> str:
    lines = [
        "",
        f"  transport failures (excluded from every denominator): "
        f"{summary['transport_failures']}/{summary['n_total']}",
        "",
        "  bucket                n    R@1    R@3    R@5   no_match  miss+results  miss+empty",
    ]
    for name, b in summary["buckets"].items():
        lines.append(
            f"  {name:18s} {b['n']:3d}  {b['R@1']:.3f}  {b['R@3']:.3f}  {b['R@5']:.3f}   "
            f"{b['no_match']:.3f}  {b['miss_with_results']:11d}  {b['miss_with_no_results']:10d}")
    return "\n".join(lines)


def call(query: str, top: int, timeout: int, attempts: int) -> tuple[list[str], str]:
    """One search. Returns (ids in rank order, source). Raises after `attempts` failures."""
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "misakanet_search", "arguments": {"query": query, "top": top}},
    }).encode()
    last = ""
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(ENDPOINT, data=body, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode())
            inner = json.loads(payload["result"]["content"][0]["text"])
            ids = [row.get("id") for row in (inner.get("results") or []) if row.get("id")]
            return ids, str(inner.get("source") or "")
        except Exception as exc:  # noqa: BLE001 - the run must survive one bad query
            last = f"{type(exc).__name__}: {exc}"
            if attempt + 1 < attempts:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(last)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="only the first N queries (smoke run)")
    ap.add_argument("--top", type=int, default=5, help="rank window; the original scored top-5")
    ap.add_argument("--delay", type=float, default=DELAY_S)
    ap.add_argument("--timeout", type=int, default=45)
    ap.add_argument("--attempts", type=int, default=3)
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()

    rows = [json.loads(line) for line in QUERIES.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit:
        rows = rows[: args.limit]

    hits = {1: 0, 3: 0, 5: 0}
    rr = 0.0
    no_match = 0
    errors = 0
    sources: dict[str, int] = {}
    failures: list[dict] = []
    #: One entry per query, in the shape `bucket_rates` expects.
    per_query: list[dict] = []

    print(f"endpoint {ENDPOINT} · {len(rows)} queries · top{args.top} · {args.delay}s apart", flush=True)
    for i, row in enumerate(rows, 1):
        target = row["lesson_id"]
        try:
            ids, source = call(row["query"], args.top, args.timeout, args.attempts)
        except Exception as exc:  # noqa: BLE001
            errors += 1
            failures.append({"lesson_id": target, "error": str(exc)})
            ids, source = [], "error"
        rank = None
        for pos, got in enumerate(ids, 1):
            if got == target:
                rank = pos
                break
        if not ids:
            no_match += 1
        else:
            for k in hits:
                if target in ids[:k]:
                    hits[k] += 1
            if rank is not None:
                rr += 1.0 / rank
        per_query.append({
            "lesson_id": target,
            "lang": row.get("lang"),
            "overlap_bucket": row.get("overlap_bucket"),
            "rank": rank,
            "no_match": not ids,
            "ids": ids,
            # A call that raised never answered: it is a transport failure, not a miss.
            "ok": source != "error",
        })
        sources[source] = sources.get(source, 0) + 1
        if i % 25 == 0 or i == len(rows):
            print(f"  {i}/{len(rows)}  R@1 {hits[1] / i:.3f}  no_match {no_match / i:.3f}", flush=True)
        if i < len(rows):
            time.sleep(args.delay)

    n = len(rows)
    summary = {
        "benchmark": "L1 retrieval (live endpoint replay)",
        "run_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "endpoint": ENDPOINT,
        "query_count": n,
        "query_artifact": QUERIES.name,
        "top": args.top,
        "target": "R@1 >= 0.46 OR no_match <= 0.50",
        "comparable_to_2026_10_27": False,
        "why_not_comparable": (
            "different corpus (1200 rows vs that run's 300-lesson pool), one arm instead of two "
            "(MISAKANET_SEMANTIC is deploy-level, no per-request switch), and three ranking changes "
            "after 2026-10-27 (b 0.75->0.5, superseded-lesson demotion, CJK fusion)"),
        "R@1": hits[1] / n if n else 0.0,
        "R@3": hits[3] / n if n else 0.0,
        "R@5": hits[5] / n if n else 0.0,
        "MRR": rr / n if n else 0.0,
        "no_match": no_match / n if n else 0.0,
        "errors": errors,
        "sources": sources,
        "failures": failures,
        "buckets": bucket_rates(per_query),
    }
    passed = summary["R@1"] >= 0.46 or summary["no_match"] <= 0.50
    summary["target_met"] = passed

    print()
    print(f"R@1 {summary['R@1']:.3f}   R@3 {summary['R@3']:.3f}   R@5 {summary['R@5']:.3f}   "
          f"MRR {summary['MRR']:.3f}   no_match {summary['no_match']:.3f}   errors {errors}")
    print(f"sources: {sources}")
    print(render_buckets(summary["buckets"], per_query))
    print(f"target (R@1 >= 0.46 or no_match <= 0.50): {'MET' if passed else 'NOT MET'}")
    print("not comparable to the 2026-10-27 report: different corpus, one arm, ranking changed since")

    if args.json:
        args.json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
