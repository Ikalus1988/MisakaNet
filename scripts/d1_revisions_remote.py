#!/usr/bin/env python3
"""Production D1 adapter for the stage-2 revision model (``scripts/d1_revisions.py``).

``d1_revisions`` is a DB-API model (sqlite3 in the tests). Production Cloudflare D1 does not expose
an interactive SQL transaction over its HTTP API (`BEGIN` is refused with code 7500), so this adapter
keeps one source of truth for every guard by:

1. reading only the rows the operation's guards need from production D1 (fail-closed on any read
   failure);
2. replaying the schema + those rows into an in-memory SQLite database and running the real
   ``d1_revisions`` function (so stale/digest/idempotency/append-only checks are not duplicated);
3. capturing the write statements SQLite actually executed (``set_trace_callback`` gives safe SQL
   literals) and uploading them to production in one ``wrangler d1 execute --file`` call;
4. reading the result back from production and asserting the decision/revision exists.

The read/execute callbacks are injectable so tests run the whole flow against a second in-memory
SQLite database that stands in for production D1 (no network, no wrangler). The production default
uses ``scripts.d1_query.d1_query`` for reads and ``wrangler d1 execute misakanet-db --remote --file``
for writes, matching ``sync-d1.yml``/``sync_lessons_to_d1.py``.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

try:
    from scripts import d1_revisions as rev
    from scripts.d1_query import CF_ACCOUNT, d1_query, resolve_database_id
except ImportError:  # running `python3 scripts/d1_revisions_remote.py` directly
    import d1_revisions as rev  # type: ignore[no-redef]
    from d1_query import CF_ACCOUNT, d1_query, resolve_database_id  # type: ignore[no-redef]

REPO = Path(__file__).resolve().parent.parent
SCHEMA = REPO / "workers" / "d1" / "schema.sql"
D1_NAME = "misakanet-db"

WRITE_PREFIXES = ("INSERT", "UPDATE", "DELETE")


class RemoteD1Error(RuntimeError):
    """An operational failure; never treated as a review verdict."""


def _sql_literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def _in_list(values: list[str]) -> str:
    return "(" + ", ".join(_sql_literal(v) for v in values) + ")"


def production_fetch_rows(sql: str) -> list[dict]:
    rows = d1_query(D1_NAME, sql)
    if rows is None:
        raise RemoteD1Error(f"D1 read failed; refusing to run a review operation blind: {sql[:120]}")
    return rows


def split_sql_statements(script: str) -> list[str]:
    """Split a SQL script into statements on top-level semicolons.

    SQLite literals emitted by ``_rehearse`` can contain semicolons and newlines inside quoted
    values, so a plain ``str.split(';')`` would corrupt them. Tracks single/double-quoted strings
    (with doubled-quote escapes) and ``--`` line comments / ``/* */`` block comments.
    """
    statements: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(script)
    quote: str | None = None
    while i < n:
        ch = script[i]
        nxt = script[i + 1] if i + 1 < n else ""
        if quote:
            buf.append(ch)
            if ch == quote:
                if nxt == quote:  # SQL escapes quote by doubling
                    buf.append(nxt)
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "-" and nxt == "-":
            j = script.find("\n", i)
            if j == -1:
                break
            i = j  # newline stays for the next iteration
            continue
        if ch == "/" and nxt == "*":
            j = script.find("*/", i + 2)
            if j == -1:
                break
            i = j + 2
            continue
        if ch == ";":
            statement = "".join(buf).strip()
            if statement:
                statements.append(statement + ";")
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _d1_http_execute(account: str, token: str, db_id: str, sql: str, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{db_id}/query",
        data=json.dumps({"sql": sql}).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "misakanet-d1-write"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        raise RemoteD1Error(
            f"D1 HTTP execute failed: HTTP {exc.code} {exc.reason}: {body[:1200]}") from None
    except Exception as exc:  # noqa: BLE001
        raise RemoteD1Error(f"D1 HTTP execute failed: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("success") is False:
        raise RemoteD1Error(f"D1 HTTP execute failed: {str(payload)[:1200]}")
    return payload


def production_execute_sql(sql_script: str) -> None:
    """Execute one SQL batch against production D1.

    In CI (static ``CLOUDFLARE_API_TOKEN`` with D1:Edit) this uses the Cloudflare REST API, the
    same endpoint ``d1_query`` reads from. Spawning ``wrangler`` twice per candidate cost ~10 s of
    Node startup per issue and capped the auto-publish queue at tens/day; HTTP is sub-second. The
    local OAuth-only fallback still uses ``wrangler d1 execute --file`` when no token is present
    (or when ``MISAKANET_D1_FORCE_WRANGLER=1``).
    """
    if not sql_script.strip():
        return
    token = os.environ.get("CLOUDFLARE_API_TOKEN") or ""
    if token and os.environ.get("MISAKANET_D1_FORCE_WRANGLER") != "1":
        account = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or CF_ACCOUNT
        db_id = resolve_database_id(token, account=account, db_name=D1_NAME)
        if db_id:
            try:
                _d1_http_execute(account, token, db_id, sql_script)
                return
            except RemoteD1Error as exc:
                # Some D1 REST deployments reject multiple statements in one `sql` field. Only
                # retry statement-by-statement when the error says that; a real SQL/permission
                # error must surface unchanged instead of re-executing a partially applied batch.
                text = str(exc).lower()
                if "multiple statement" not in text and "one statement" not in text:
                    raise
                for statement in split_sql_statements(sql_script):
                    _d1_http_execute(account, token, db_id, statement)
                return
        # Token is set but the database id could not be resolved; fall through to wrangler so
        # failures carry the established wrangler diagnostic.
    with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False, encoding="utf-8",
                                     newline="\n") as fh:
        fh.write(sql_script)
        path = Path(fh.name)
    try:
        r = subprocess.run(
            ["wrangler", "d1", "execute", D1_NAME, "--remote", "--file", str(path)],
            cwd=str(REPO / "workers"), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=240,
        )
    except Exception as e:  # noqa: BLE001
        raise RemoteD1Error(f"wrangler d1 execute failed: {e}") from e
    finally:
        path.unlink(missing_ok=True)
    if r.returncode != 0:
        detail = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()[-1500:]
        raise RemoteD1Error(f"wrangler d1 execute exited {r.returncode}: {detail}")


def _seed(conn: sqlite3.Connection, table: str, rows: list[dict]) -> None:
    if not rows:
        return
    for row in rows:
        cols = list(row.keys())
        sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})"
        conn.execute(sql, tuple(row[c] for c in cols))


def _fetch_revision_rows(fetch_rows: Callable[[str], list[dict]], revision_id: str,
                         lesson_path: str | None = None) -> list[dict]:
    cols = ", ".join(rev.REVISION_COLUMNS)
    rows = fetch_rows(
        f"SELECT {cols} FROM lesson_revisions WHERE revision_id = {_sql_literal(revision_id)}")
    if rows is None:
        raise RemoteD1Error("D1 read failed; refusing a review operation blind")
    if lesson_path is None and rows:
        lesson_path = rows[0]["lesson_path"]
    if lesson_path:
        more = fetch_rows(
            f"SELECT {cols} FROM lesson_revisions WHERE lesson_path = {_sql_literal(lesson_path)}")
        by_id = {r["revision_id"]: r for r in rows + more}
        rows = list(by_id.values())
    return rows


def _fetch_decision_rows(fetch_rows: Callable[[str], list[dict]], revision_ids: list[str],
                         idempotency_key: str) -> list[dict]:
    cols = ", ".join(rev.DECISION_COLUMNS)
    conditions = [f"idempotency_key = {_sql_literal(idempotency_key)}"]
    if revision_ids:
        conditions.append(f"revision_id IN {_in_list(revision_ids)}")
    rows = fetch_rows(
        f"SELECT {cols} FROM lesson_revision_decisions WHERE " + " OR ".join(conditions))
    if rows is None:
        raise RemoteD1Error("D1 read failed; refusing a review operation blind")
    return rows


def _fetch_audit_rows(fetch_rows: Callable[[str], list[dict]], revision_ids: list[str],
                      idempotency_key: str) -> list[dict]:
    cols = ", ".join(rev.AUDIT_COLUMNS)
    conditions = [f"idempotency_key = {_sql_literal(idempotency_key)}"]
    if revision_ids:
        conditions.append(f"revision_id IN {_in_list(revision_ids)}")
    rows = fetch_rows(
        f"SELECT {cols} FROM lesson_audit_log WHERE " + " OR ".join(conditions))
    if rows is None:
        raise RemoteD1Error("D1 read failed; refusing a review operation blind")
    return rows


def _rehearse(operation: Callable[[sqlite3.Connection], dict],
              seed_rows: dict[str, list[dict]]) -> tuple[dict, str]:
    """Run the real d1_revisions operation against a seeded in-memory SQLite and capture writes."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    for table, rows in seed_rows.items():
        _seed(conn, table, rows)
    conn.commit()
    trace: list[str] = []
    conn.set_trace_callback(trace.append)
    try:
        result = operation(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    writes = []
    for statement in trace:
        stripped = statement.strip()
        if not stripped:
            continue
        if stripped.split(None, 1)[0].upper() in WRITE_PREFIXES:
            writes.append(stripped.rstrip(";") + ";")
    return result, "\n".join(writes) + ("\n" if writes else "")


def _verify_submitted(fetch_rows, revision_id: str) -> None:
    rows = fetch_rows(
        f"SELECT revision_id, digest FROM lesson_revisions WHERE revision_id = {_sql_literal(revision_id)}")
    if not rows:
        raise RemoteD1Error(f"production D1 has no lesson_revisions row for {revision_id} after submit")


def _verify_decision(fetch_rows, *, revision_id: str, idempotency_key: str, decision: str,
                     digest: str) -> None:
    """Read back by *revision*: exactly one decision row, with the expected decision/digest/key.

    Checking only by idempotency_key would miss a second conflicting decision written by a
    concurrent reviewer — the exact race the UNIQUE(revision_id) index and conditional insert close.
    """
    rows = fetch_rows(
        "SELECT revision_id, decision, digest, idempotency_key FROM lesson_revision_decisions "
        f"WHERE revision_id = {_sql_literal(revision_id)}")
    if (len(rows) != 1 or rows[0].get("decision") != decision
            or rows[0].get("digest") != digest
            or rows[0].get("idempotency_key") != idempotency_key):
        raise RemoteD1Error(
            f"production D1 decision readback for {revision_id} expected exactly one {decision} "
            f"decision with idempotency_key {idempotency_key!r}, got: {rows!r}")


def submit_revision(path: str, text: str, actor: str, *, now: str | None = None,
                    fetch_rows=production_fetch_rows,
                    execute_sql=production_execute_sql) -> dict:
    candidate = rev.build_candidate(path, text)
    revision_id = candidate["revision_id"]
    seed = {"lesson_revisions": _fetch_revision_rows(fetch_rows, revision_id, path)}
    result, sql = _rehearse(
        lambda conn: rev.submit_revision(conn, path, text, actor, now=now),
        seed,
    )
    if sql:
        execute_sql(sql)
        _verify_submitted(fetch_rows, revision_id)
    return result


def decide_revision(revision_id: str, reviewer: str, expected_digest: str, idempotency_key: str,
                    decision: str, reason: str = "", *, now: str | None = None,
                    fetch_rows=production_fetch_rows,
                    execute_sql=production_execute_sql) -> dict:
    if decision not in ("approve", "reject"):
        raise ValueError(f"unknown decision: {decision!r}")
    if not idempotency_key:
        raise rev.RevisionError(rev.MISSING_IDEMPOTENCY_KEY, "every decision needs an idempotency_key")
    revisions = _fetch_revision_rows(fetch_rows, revision_id)
    rev_ids = sorted({r["revision_id"] for r in revisions})
    seed = {
        "lesson_revisions": revisions,
        "lesson_revision_decisions": _fetch_decision_rows(fetch_rows, rev_ids, idempotency_key),
        "lesson_audit_log": _fetch_audit_rows(fetch_rows, rev_ids, idempotency_key),
    }
    op = rev.approve_revision if decision == "approve" else rev.reject_revision
    result, sql = _rehearse(
        lambda conn: op(conn, revision_id, reviewer, expected_digest, idempotency_key,
                        reason, now=now),
        seed,
    )
    if sql:
        execute_sql(sql)
        _verify_decision(fetch_rows, revision_id=revision_id,
                         idempotency_key=idempotency_key, decision=decision,
                         digest=expected_digest)
    return result


if __name__ == "__main__":
    print(json.dumps({"module": "d1_revisions_remote"}))
