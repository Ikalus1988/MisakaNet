#!/usr/bin/env python3
"""Read-only Cloudflare D1 query helper shared by maintenance scripts.

Uses the Cloudflare REST API when `CLOUDFLARE_API_TOKEN` is set (CI / local token), else falls back
to the local `mcporter` OAuth bridge. Every failure path returns ``None`` (never an empty list or
an empty dict): callers rely on "no answer" being distinguishable from "the table is empty", which
is the fail-closed contract the Stage 0 prune guard depends on.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CF_ACCOUNT = "6b92325b505f2b76aec49e9fe4195d31"
MC = str(REPO / ".tools" / "bin" / "mcporter")
CFG = str(REPO / ".tools" / "mcporter.json")


def _resolve_db_id(account: str, token: str, db_name: str, timeout: int) -> str | None:
    db_id = os.environ.get("MISAKANET_D1_ID") or ""
    if db_id:
        return db_id
    try:
        if token:
            req = urllib.request.Request(
                f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database?per_page=50",
                headers={"Authorization": f"Bearer {token}", "User-Agent": "misakanet-d1-query"},
            )
            with urllib.request.urlopen(req, timeout=min(timeout, 30)) as r:
                d = json.loads(r.read())
            if d.get("success") is False:
                print(f"D1 query: cannot resolve '{db_name}': {d.get('errors')}", file=sys.stderr)
                return None
        else:
            code = (
                "async () => { const r = await cloudflare.request({ method: 'GET', "
                f"path: '/accounts/{account}/d1/database' }}); return r.result || []; }}"
            )
            r = subprocess.run(
                [MC, "call", "cloudflare.execute", "code=" + code, "--config", CFG],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            )
            if r.returncode != 0:
                raise RuntimeError(f"mcporter exited {r.returncode}: {(r.stderr or '')[:200]}")
            if not r.stdout.strip():
                print(f"D1 query: cannot resolve '{db_name}': empty mcporter response",
                      file=sys.stderr)
                return None
            d = {"result": json.loads(r.stdout.strip())}
        for entry in (d.get("result") or []):
            if entry.get("name") == db_name:
                return entry.get("uuid") or entry.get("id") or ""
        print(f"D1 query: database '{db_name}' not found", file=sys.stderr)
        return None
    except Exception as e:
        print(f"D1 query: cannot resolve D1 '{db_name}': {e}", file=sys.stderr)
        return None


def d1_query(db_name: str, sql: str, *, timeout: int = 60) -> list[dict] | None:
    """Run a read-only SQL query against D1; returns the result rows or ``None`` on any failure."""
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or CF_ACCOUNT
    token = os.environ.get("CLOUDFLARE_API_TOKEN") or ""
    try:
        db_id = _resolve_db_id(account, token, db_name, timeout)
        if not db_id:
            return None
        if token:
            req = urllib.request.Request(
                f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{db_id}/query",
                data=json.dumps({"sql": sql}).encode(),
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                         "User-Agent": "misakanet-d1-query"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read())
            if d.get("success") is False:
                print(f"D1 query failed: {d.get('errors')}", file=sys.stderr)
                return None
            result = d.get("result") or []
            if not result:
                print("D1 query failed: response has no result block", file=sys.stderr)
                return None
            return result[0].get("results") or []
        code = (
            "async () => { const r = await cloudflare.request({ method: 'POST', "
            f"path: '/accounts/{account}/d1/database/{db_id}/query', "
            f"body: {{ sql: {json.dumps(sql)} }} }}); "
            "return (r.result && r.result[0] && r.result[0].results) || []; }"
        )
        r = subprocess.run(
            [MC, "call", "cloudflare.execute", "code=" + code, "--config", CFG],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=max(timeout, 90),
        )
        if r.returncode != 0:
            print(f"D1 query failed (mcporter exit {r.returncode}): {(r.stderr or '')[:200]}",
                  file=sys.stderr)
            return None
        if not r.stdout.strip():
            print("D1 query failed: empty mcporter response", file=sys.stderr)
            return None
        parsed = json.loads(r.stdout)
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict) and isinstance(parsed.get("rows"), list):
            return parsed["rows"]
        print("D1 query failed: unexpected mcporter response shape", file=sys.stderr)
        return None
    except Exception as e:
        print(f"D1 query failed: {e}", file=sys.stderr)
        return None
