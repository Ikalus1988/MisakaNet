#!/usr/bin/env python3
"""Read-only Cloudflare D1 query helper shared by maintenance scripts.

Uses the Cloudflare REST API when `CLOUDFLARE_API_TOKEN` is set (CI / local token), else falls back
to the local `mcporter` OAuth bridge. Every failure path returns ``None`` (never an empty list or
an empty dict): callers rely on "no answer" being distinguishable from "the table is empty", which
is the fail-closed contract the Stage 0 prune guard depends on.

A third, **opt-in** backend runs the query through an interactive `wrangler` OAuth session
(`MISAKANET_D1_WRANGLER=1`, no token needed): a maintainer machine with `wrangler login` but no
`CLOUDFLARE_API_TOKEN` could otherwise not run the production verifiers at all (2026-12-28). It is
gated on the env var rather than tried by default so CI keeps the token path and the mcporter
fallback (and the failure-path tests around it) stay exactly what they were.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CF_ACCOUNT = "6b92325b505f2b76aec49e9fe4195d31"
MC = str(REPO / ".tools" / "bin" / "mcporter")
CFG = str(REPO / ".tools" / "mcporter.json")

#: Resolve the database UUID once per process. A batch run issues dozens of reads; resolving the
#: id through `GET /d1/database` on every read doubled HTTP calls and was pure overhead. Keyed by
#: (account, token) so tests/prod credentials cannot leak a UUID across contexts.
_DB_ID_CACHE: dict[tuple[str, str, str], str] = {}


def resolve_database_id(token: str | None = None, *, account: str | None = None,
                        db_name: str = "misakanet-db", timeout: int = 60) -> str | None:
    """Public, cached database-id resolver shared by read and write helpers."""
    acct = account or os.environ.get("CLOUDFLARE_ACCOUNT_ID") or CF_ACCOUNT
    tok = os.environ.get("CLOUDFLARE_API_TOKEN") if token is None else token
    tok = tok or ""
    return _resolve_db_id(acct, tok, db_name, timeout)


def _resolve_db_id(account: str, token: str, db_name: str, timeout: int) -> str | None:
    db_id = os.environ.get("MISAKANET_D1_ID") or ""
    if db_id:
        return db_id
    cache_key = (account, token, db_name)
    cached = _DB_ID_CACHE.get(cache_key)
    if cached:
        return cached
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
                found = entry.get("uuid") or entry.get("id") or ""
                if found:
                    _DB_ID_CACHE[cache_key] = found
                return found
        print(f"D1 query: database '{db_name}' not found", file=sys.stderr)
        return None
    except Exception as e:
        print(f"D1 query: cannot resolve D1 '{db_name}': {e}", file=sys.stderr)
        return None


def _wrangler_query(db_name: str, sql: str, timeout: int) -> list[dict] | None:
    """Run the query through the local wrangler OAuth session, or ``None`` on any failure."""
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if not npx:
        print("D1 query (wrangler): npx not found on PATH", file=sys.stderr)
        return None
    try:
        # `--command`, not `--file`: `--file` only prints a "Total queries executed" summary (no
        # rows), so a read has to go through the command path — and that path is bounded by
        # Windows' ~8 KB arg limit for `npx.cmd`, which is why callers that build long IN (...) lists
        # shrink their chunk under this backend (see verify_source_roundtrip.CHUNK_SIZE).
        r = subprocess.run(
            [npx, "wrangler", "d1", "execute", db_name, "--remote", "--json",
             "--command", sql],
            cwd=str(REPO / "workers"), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=max(timeout, 120),
        )
    except Exception as e:
        print(f"D1 query (wrangler) failed: {e}", file=sys.stderr)
        return None
    if r.returncode != 0:
        print(f"D1 query (wrangler) exited {r.returncode}: {(r.stderr or '')[:200]}", file=sys.stderr)
        return None
    stdout = r.stdout or ""
    # wrangler prints progress lines before the JSON block on some commands; drop everything before
    # the first line that starts the JSON value.
    lines = stdout.splitlines()
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("[", "{")):
            stdout = "\n".join(lines[i:])
            break
    try:
        parsed = json.loads(stdout.strip())
    except Exception as e:
        print(f"D1 query (wrangler): unparseable output: {e}", file=sys.stderr)
        return None
    # `wrangler d1 execute --json` prints a list of result sets: [{"results": [...], "success": true}].
    if not isinstance(parsed, list) or not parsed:
        print("D1 query (wrangler): unexpected response shape", file=sys.stderr)
        return None
    first = parsed[0]
    if not isinstance(first, dict) or first.get("success") is False or "results" not in first:
        print("D1 query (wrangler): query did not succeed", file=sys.stderr)
        return None
    rows = first.get("results")
    return rows if isinstance(rows, list) else None


def d1_query(db_name: str, sql: str, *, timeout: int = 60) -> list[dict] | None:
    """Run a read-only SQL query against D1; returns the result rows or ``None`` on any failure."""
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or CF_ACCOUNT
    token = os.environ.get("CLOUDFLARE_API_TOKEN") or ""
    if not token and os.environ.get("MISAKANET_D1_WRANGLER") == "1":
        return _wrangler_query(db_name, sql, timeout)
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
