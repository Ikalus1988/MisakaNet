#!/usr/bin/env python3
"""Split a `wrangler d1 export --no-schema` dump into per-table files, by parsing statements.

Why this exists (measured 2026-12-28): the restore drill imported the whole 69 MB / 172,322-
statement dump into a scratch D1 database in one `d1 execute --file`. The import advanced to
"Processed 20401 queries" in seconds and then **sat there for the remaining ~55 minutes** until the
job's 60-minute timeout cancelled it — so the drill proved nothing and, because GitHub reports a
timeout as `cancelled` rather than `failure`, it did not even alert. A restore path that can only be
attempted as one all-or-nothing blob is not a restore path.

Splitting lets the drill restore the **corpus** tables (the thing the snapshot exists for) as two
small imports, while the operational tables (kv_store ~41 MB, lesson_usage, questions, counters,
search_signals — caches and telemetry the worker rebuilds) stay in the snapshot and are restorable
individually by an operator if that day ever comes.

Parsing is a character-level quote-aware scan, not a line split: `wrangler d1 export` writes string
values verbatim, so a lesson body's newlines (and even a line ending in `);`) appear inside the
statement. Splitting on `;` at end-of-line would cut statements in half — and a half statement still
looks like SQL, so the failure would surface later as a count mismatch. SQLite string literals escape
a quote by doubling it (`''`) and have no backslash escapes, so the scanner only has to track
`'`-string state and `--` line comments.

Exit codes: 0 = files written, 2 = could not run (missing dump, unreadable input, a requested table
that produced no statements — the "an empty import would succeed" trap this suite keeps closing).
``--optional-tables`` names tables that may legitimately be absent from an older snapshot: when
they produce no INSERT statements they are not an error, and an empty (0-byte) ``<table>.sql`` is
still written so the restore loop can skip it explicitly.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

TABLE_RE = re.compile(r"^\s*insert\s+into\s+(?:\"([^\"]+)\"|'([^']+)'|([A-Za-z_][\w$]*))", re.I)
INSERT_RE = re.compile(r"^\s*insert\b", re.I)


def fail(msg: str) -> None:
    print(f"2 {msg}", file=sys.stderr)
    raise SystemExit(2)


def split_statements(text: str) -> list[str]:
    """Every complete statement in a data-only dump, quote-aware and comment-aware."""
    out: list[str] = []
    buf: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and text[i + 1] == "'":   # '' is an escaped quote, not the end
                    buf.append(text[i + 1])
                    i += 2
                    continue
                in_string = False
            i += 1
            continue
        if ch == "'":
            in_string = True
            buf.append(ch)
            i += 1
            continue
        if ch == "-" and i + 1 < n and text[i + 1] == "-":
            nl = text.find("\n", i)
            if nl == -1:
                break
            i = nl + 1
            continue
        if ch == ";":
            statement = "".join(buf).strip()
            if statement:
                out.append(statement)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        # An unterminated statement means the dump is truncated: that is exactly the condition the
        # backup's own guard exists for, so it must not pass silently here either.
        fail(f"dump ends with an unterminated statement (starts: {tail[:80]!r}) — the dump is truncated")
    return out


def table_of(statement: str) -> str | None:
    m = TABLE_RE.match(statement)
    if not m:
        return None
    return m.group(1) or m.group(2) or m.group(3)


def split(dump_text: str, tables: list[str]) -> dict[str, tuple[str, int]]:
    """Return ``{table: (sql, statement_count)}`` for the requested tables."""
    by_table: dict[str, list[str]] = {t: [] for t in tables}
    wanted = set(tables)
    for statement in split_statements(dump_text):
        if not INSERT_RE.match(statement):
            continue  # a data-only dump carries no schema; ignore anything else
        name = table_of(statement)
        if name in wanted:
            by_table[name].append(f"{statement};")
    out: dict[str, tuple[str, int]] = {}
    for t, stmts in by_table.items():
        out[t] = ("\n".join(stmts) + "\n" if stmts else "", len(stmts))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Split a wrangler d1 dump into per-table files")
    ap.add_argument("--dump", required=True, help="the data-only dump to split")
    ap.add_argument("--tables", required=True, help="comma-separated table names to write out")
    ap.add_argument("--optional-tables", default="",
                    help="comma-separated table names that may be absent (empty file, exit 0)")
    ap.add_argument("--out", required=True, help="directory for <table>.sql files")
    ap.add_argument("--evidence", help="write a one-line-per-table summary here")
    args = ap.parse_args()

    dump = Path(args.dump)
    if not dump.is_file() or dump.stat().st_size == 0:
        fail(f"dump file missing or empty: {dump}")
    tables = [t.strip() for t in args.tables.split(",") if t.strip()]
    if not tables:
        fail("--tables is empty")
    optional = [t.strip() for t in args.optional_tables.split(",") if t.strip()]
    all_tables = list(dict.fromkeys(tables + optional))
    try:
        text = dump.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        fail(f"cannot read {dump}: {e}")

    parts = split(text, all_tables)
    required = set(tables)
    empty = sorted(t for t, (sql, _n) in parts.items() if not sql and t in required)
    if empty:
        fail(f"these requested tables produced no statements: {empty} — an empty import restores "
             "nothing and still succeeds")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = []
    for table, (sql, count) in parts.items():
        path = out_dir / f"{table}.sql"
        path.write_text(sql, encoding="utf-8")
        summary.append(f"{table}: {count} statements, {len(sql.encode('utf-8'))} bytes")
    report = "\n".join(summary) + "\n"
    print(report, end="")
    if args.evidence:
        Path(args.evidence).write_text(report, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
