#!/usr/bin/env python3
"""Retention policy for the ``misakanet-d1-backup`` R2 bucket (the daily D1 snapshot).

Policy (decision doc 2026-12-27, owner item 2):

* every dated snapshot directory ``d1/<YYYY-MM-DD>/`` from the **last 30 days** is kept — including
  same-day re-run versions under it, ``d1/<YYYY-MM-DD>/v<run_id>-<attempt>/``;
* beyond that horizon, the **earliest snapshot of each calendar month** is kept (one checkpoint per
  month, forever, with the date's root snapshot only — extra same-day `v<run_id>-<attempt>/`
  versions under that old month are deleted, per Planner-on-owner ruling 4 on 2026-12-29) — so a
  "what did the corpus look like back then?" question always has an answer at month granularity,
  without the bucket growing by 365 objects a year;
* if an old month's checkpoint date somehow has only version directories and no root snapshot, keep
  that date's earliest version instead of deleting the whole month (fail-safe);
* everything else under ``d1/`` is deleted; stale staging objects under ``tmp/`` (older than
  ``--tmp-days``, default 7 — a run that died mid-upload) are deleted too.

Fail-closed rules, because a retention bug in a backup bucket is a data-loss bug:

* only keys matching ``^d1/<date>/<name>`` (root or ``v<run_id>-<attempt>/<name>`` versions) or
  ``^tmp/...`` are ever considered — anything else in the bucket (a hand-placed object, a future
  layout) is reported and kept;
* a date that does not parse is kept, not deleted;
* if the bucket listing fails, nothing is deleted and the tool exits 2 — "could not run" is never
  allowed to look like "cleaned up".

Deletion is one REST call per object (the R2 REST API has no bulk-delete route — measured
2026-12-28, ``POST .../objects/delete`` answers 404 no-route), which is fine at this volume: the
prune deletes at most a handful of directories a day.

``--dry-run`` prints the decisions and touches nothing; ``--list-file`` feeds a canned listing so
the tests can run the policy without a bucket.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.request
import urllib.error
from pathlib import Path

CF_ACCOUNT = "6b92325b505f2b76aec49e9fe4195d31"
API = "https://api.cloudflare.com/client/v4/accounts/{account}/r2/buckets/{bucket}"
LIST_RE = re.compile(r"^d1/(\d{4}-\d{2}-\d{2})/")  # matches root keys and version dirs under the date
TMP_RE = re.compile(r"^tmp/")
PER_PAGE = 1000  # the whole bucket is ~90 objects/month; one page is the design, more is a bug


def fail(msg: str) -> None:
    print(f"2 {msg}", file=sys.stderr)
    raise SystemExit(2)


def _http_json(url: str, token: str, method: str = "GET") -> dict:
    req = urllib.request.Request(url, method=method,
                                 headers={"Authorization": f"Bearer {token}",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        fail(f"{method} {url} -> HTTP {e.code}: {body}")
    except Exception as e:
        fail(f"{method} {url} failed: {e}")


def list_objects(bucket: str, account: str, token: str) -> list[dict]:
    """Every object in the bucket as ``{key, last_modified, size}``, or exit 2."""
    d = _http_json(f"{API.format(account=account, bucket=bucket)}/objects?per_page={PER_PAGE}",
                   token)
    rows = d.get("result")
    if not isinstance(rows, list):
        fail(f"bucket listing for {bucket} has no result array: {json.dumps(d)[:200]}")
    if len(rows) >= PER_PAGE:
        fail(f"bucket {bucket} returned {len(rows)} objects (>= one full page); the single-page "
             "assumption in this tool is wrong now — paginate before trusting the prune")
    out = []
    for r in rows:
        if isinstance(r, dict) and r.get("key"):
            out.append({"key": str(r["key"]),
                        "last_modified": str(r.get("last_modified") or ""),
                        "size": r.get("size")})
    return out


def decide(objects: list[dict], *, today: dt.date, keep_days: int, tmp_days: int) -> dict:
    """Return ``{"keep": [...], "delete": [...]}`` — the policy, pure and unit-testable."""
    by_date: dict[dt.date, list[str]] = {}
    tmp: dict[str, str] = {}
    untouched: list[str] = []

    for obj in objects:
        key = obj["key"]
        m = LIST_RE.match(key)
        if m:
            try:
                date = dt.date.fromisoformat(m.group(1))
            except ValueError:
                untouched.append(key)
                continue
            by_date.setdefault(date, []).append(key)
            continue
        if TMP_RE.match(key):
            tmp[key] = obj["last_modified"]
            continue
        untouched.append(key)

    keep: set[str] = set()
    delete: list[str] = []
    cutoff = today - dt.timedelta(days=keep_days)
    recent = {d for d in by_date if d >= cutoff}
    # One checkpoint per calendar month, forever: the earliest snapshot dir of each month survives
    # the 30-day horizon. (Within the horizon everything is kept anyway, so this only bites old
    # months.)
    monthly_first = set()
    for month in {d.strftime("%Y-%m") for d in by_date}:
        monthly_first.add(min(d for d in by_date if d.strftime("%Y-%m") == month))
    monthly_pruned_versions = 0
    for date, keys in by_date.items():
        if date in recent:
            # Inside the 30-day window every root key and same-day version is kept in full.
            keep.update(keys)
        elif date in monthly_first:
            # Old monthly checkpoint: keep the date's root snapshot (`d1/<date>/<name>`), drop the
            # extra version directories (`d1/<date>/v.../<name>`). If no root exists, keep the
            # earliest version group instead of deleting the entire month (fail-safe).
            roots = [k for k in keys if len(k.split("/")) == 3]
            if roots:
                keep.update(roots)
                versions = [k for k in keys if k not in roots]
                delete.extend(versions)
                monthly_pruned_versions += len(versions)
            else:
                prefixes = sorted({"/".join(k.split("/")[:3]) for k in keys})
                earliest = prefixes[0]
                for k in keys:
                    if k.startswith(earliest + "/"):
                        keep.add(k)
                    else:
                        delete.append(k)
                        monthly_pruned_versions += 1
        else:
            delete.extend(keys)

    tmp_cutoff = today - dt.timedelta(days=tmp_days)
    for key, last_modified in sorted(tmp.items()):
        lm = last_modified[:10]
        try:
            lm_date = dt.date.fromisoformat(lm)
        except ValueError:
            keep.add(key)  # cannot date it, cannot judge it — keep
            continue
        if lm_date < tmp_cutoff:
            delete.append(key)
        else:
            keep.add(key)

    return {
        "keep": sorted(keep | set(untouched)),
        "delete": sorted(set(delete)),
        "report": {
            "snapshot_dirs": len(by_date),
            "kept_dirs": len({LIST_RE.match(k).group(1) for k in keep if LIST_RE.match(k)}),
            "deleted_keys": len(set(delete)),
            "deleted_tmp_keys": len([k for k in delete if TMP_RE.match(k)]),
            "monthly_pruned_versions": monthly_pruned_versions,
            "untouched_keys": len(untouched),
        },
    }


def assert_monthly_roots_safe(objects: list[dict], plan: dict, *, today: dt.date,
                              keep_days: int) -> None:
    """Fail-closed pre-delete assertion: a monthly checkpoint's date root must never be deleted."""
    overlap = set(plan["keep"]) & set(plan["delete"])
    if overlap:
        fail(f"retention plan puts {len(overlap)} key(s) in both keep and delete: {sorted(overlap)[:3]}")
    by_date: dict[dt.date, list[str]] = {}
    for obj in objects:
        m = LIST_RE.match(str(obj.get("key", "")))
        if not m:
            continue
        try:
            date = dt.date.fromisoformat(m.group(1))
        except ValueError:
            continue
        by_date.setdefault(date, []).append(obj["key"])
    cutoff = today - dt.timedelta(days=keep_days)
    monthly_first = {
        min(d for d in by_date if d.strftime("%Y-%m") == month)
        for month in {d.strftime("%Y-%m") for d in by_date}
    }
    for date in sorted(monthly_first):
        if date >= cutoff:
            continue
        roots = [k for k in by_date[date] if len(k.split("/")) == 3]
        for root in roots:
            if root in plan["delete"] or root not in plan["keep"]:
                fail(f"refusing to delete monthly checkpoint date root {root}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Retention policy for misakanet-d1-backup")
    ap.add_argument("--bucket", default="misakanet-d1-backup")
    ap.add_argument("--account", default=CF_ACCOUNT)
    ap.add_argument("--keep-days", type=int, default=30)
    ap.add_argument("--tmp-days", type=int, default=7,
                    help="staging objects under tmp/ older than this are deleted")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--list-file", help="read a canned listing JSON instead of the live bucket")
    args = ap.parse_args()

    token = ""
    if not args.list_file:
        import os
        token = os.environ.get("CLOUDFLARE_API_TOKEN") or ""
        if not token:
            fail("CLOUDFLARE_API_TOKEN is not set — refusing to run retention blind")
    if args.list_file:
        objects = json.loads(Path(args.list_file).read_text(encoding="utf-8"))
    else:
        objects = list_objects(args.bucket, args.account, token)

    today = dt.datetime.now(dt.timezone.utc).date()
    plan = decide(objects, today=today, keep_days=args.keep_days, tmp_days=args.tmp_days)
    assert_monthly_roots_safe(objects, plan, today=today, keep_days=args.keep_days)
    rep = plan["report"]
    print(f"retention: {rep['snapshot_dirs']} dated snapshot dirs, keep {rep['kept_dirs']} dirs / "
          f"delete {rep['deleted_keys']} keys ({rep['deleted_tmp_keys']} staging, "
          f"{rep['monthly_pruned_versions']} old monthly versions), "
          f"{rep['untouched_keys']} untouched", file=sys.stderr)
    for key in plan["delete"]:
        print(f"delete {key}")
    for key in plan["keep"]:
        print(f"keep   {key}")

    if args.dry_run or args.list_file:
        return 0
    import urllib.parse
    for key in plan["delete"]:
        url = (f"{API.format(account=args.account, bucket=args.bucket)}"
               f"/objects/{urllib.parse.quote(key, safe='')}")
        d = _http_json(url, token, method="DELETE")
        if d.get("success") is False:
            fail(f"delete of {key} was refused: {json.dumps(d.get('errors'))[:200]}")
        print(f"deleted {key}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
