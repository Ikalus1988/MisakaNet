"""Telemetry dashboard for MisakaNet search usage."""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import math
import re
import sqlite3
import sys
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from misakanet.console import force_utf8_streams

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TELEMETRY_PATH = REPO_ROOT / ".cache" / "langchain_telemetry.db"

DEFAULT_LIMIT = 20
MAX_LIMIT = 200
WINDOW_SECONDS = {
    "24h": 86_400.0,
    "7d": 604_800.0,
    "30d": 2_592_000.0,
}
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")
CSV_HEADER = ("timestamp", "query", "latency_ms", "cache_hit")


def _connect(telemetry_path: str | Path) -> sqlite3.Connection:
    path = Path(telemetry_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS search_telemetry (
                query TEXT,
                timestamp REAL,
                latency_ms REAL,
                cache_hit INTEGER
            )
            """
        )
        conn.commit()
        return conn
    except Exception:
        conn.close()
        raise


def _parse_epoch(value: Any, name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number of epoch seconds")
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{name} must be a finite number of epoch seconds")
        try:
            number = float(text)
        except ValueError as exc:
            raise ValueError(
                f"{name} must be a finite number of epoch seconds"
            ) from exc
    else:
        raise ValueError(f"{name} must be a finite number of epoch seconds")
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number of epoch seconds")
    return number


def _parse_limit(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError(f"limit must be an integer between 1 and {MAX_LIMIT}")
    if isinstance(value, int):
        limit = value
    elif isinstance(value, str):
        text = value.strip()
        if not re.fullmatch(r"\d+", text):
            raise ValueError(f"limit must be an integer between 1 and {MAX_LIMIT}")
        limit = int(text)
    else:
        raise ValueError(f"limit must be an integer between 1 and {MAX_LIMIT}")
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be an integer between 1 and {MAX_LIMIT}")
    return limit


def _normalize_filters(
    *,
    window: Any = None,
    since: Any = None,
    until: Any = None,
    hit: Any = None,
    query: Any = None,
    limit: Any = DEFAULT_LIMIT,
) -> dict[str, Any]:
    if window is not None:
        if not isinstance(window, str) or window not in WINDOW_SECONDS:
            raise ValueError("window must be one of 24h, 7d, 30d")

    since_explicit = since is not None
    until_explicit = until is not None
    since_value = _parse_epoch(since, "since")
    until_value = _parse_epoch(until, "until")

    if since_value is None and window is not None:
        since_value = time.time() - WINDOW_SECONDS[window]
    if since_value is not None and until_value is not None and since_value > until_value:
        raise ValueError("since must be less than or equal to until")

    if hit is not None and not isinstance(hit, bool):
        raise ValueError("hit must be a bool or None")

    query_value: str | None
    if query is None:
        query_value = None
    elif isinstance(query, str):
        query_value = query if query.strip() else None
    else:
        raise ValueError("query must be a string or None")

    limit_value = _parse_limit(limit)

    conditions: list[str] = []
    params: list[Any] = []
    if since_value is not None:
        conditions.append("timestamp >= ?")
        params.append(since_value)
    if until_value is not None:
        conditions.append("timestamp <= ?")
        params.append(until_value)
    if hit is not None:
        conditions.append("cache_hit = ?")
        params.append(1 if hit else 0)
    if query_value is not None:
        conditions.append("instr(lower(COALESCE(query, '')), lower(?)) > 0")
        params.append(query_value)

    active = any(
        value is not None
        for value in (window, since_value, until_value, hit, query_value)
    ) or limit_value != DEFAULT_LIMIT
    return {
        "window": window,
        "since": since_value,
        "until": until_value,
        "hit": hit,
        "query": query_value,
        "limit": limit_value,
        "conditions": conditions,
        "params": params,
        "where_sql": (" WHERE " + " AND ".join(conditions)) if conditions else "",
        "active": active,
        "since_explicit": since_explicit,
        "until_explicit": until_explicit,
        "limit_explicit": limit_value != DEFAULT_LIMIT,
    }


def _filtered_conditions(
    filters: dict[str, Any], extra: tuple[str, Any] | None = None
) -> tuple[str, list[Any]]:
    conditions = list(filters["conditions"])
    params = list(filters["params"])
    if extra is not None:
        conditions.append(extra[0])
        params.append(extra[1])
    where_sql = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    return where_sql, params


def _fetch_recent_rows(
    conn: sqlite3.Connection, filters: dict[str, Any]
) -> list[tuple[Any, ...]]:
    if filters["conditions"]:
        sql = (
            "SELECT timestamp, query, latency_ms, cache_hit "
            f"FROM search_telemetry{filters['where_sql']} "
            "ORDER BY timestamp DESC, rowid DESC LIMIT ?"
        )
    else:
        sql = (
            "SELECT timestamp, query, latency_ms, cache_hit "
            "FROM search_telemetry ORDER BY timestamp DESC LIMIT ?"
        )
    return conn.execute(
        sql, [*filters["params"], filters["limit"]]
    ).fetchall()


def _read_dashboard_data_filtered(
    telemetry_path: str | Path,
    filters: dict[str, Any],
) -> dict[str, Any]:
    conn = _connect(telemetry_path)
    try:
        total_searches = int(
            conn.execute(
                f"SELECT COUNT(*) FROM search_telemetry{filters['where_sql']}",
                filters["params"],
            ).fetchone()[0]
        )
        hit_where, hit_params = _filtered_conditions(filters, ("cache_hit = ?", 1))
        miss_where, miss_params = _filtered_conditions(filters, ("cache_hit = ?", 0))
        hit_count = int(
            conn.execute(
                f"SELECT COUNT(*) FROM search_telemetry{hit_where}", hit_params
            ).fetchone()[0]
        )
        avg_latency_ms = float(
            conn.execute(
                f"SELECT AVG(latency_ms) FROM search_telemetry{filters['where_sql']}",
                filters["params"],
            ).fetchone()[0]
            or 0.0
        )
        avg_hit_latency = conn.execute(
            f"SELECT AVG(latency_ms) FROM search_telemetry{hit_where}", hit_params
        ).fetchone()[0]
        avg_miss_latency = conn.execute(
            f"SELECT AVG(latency_ms) FROM search_telemetry{miss_where}", miss_params
        ).fetchone()[0]
        recent_queries = _fetch_recent_rows(conn, filters)
    finally:
        conn.close()

    saved_time_ms = 0.0
    if hit_count and avg_hit_latency is not None and avg_miss_latency is not None:
        saved_time_ms = (float(avg_miss_latency) - float(avg_hit_latency)) * hit_count

    return {
        "generated_at": time.time(),
        "total_searches": total_searches,
        "cache_hit_rate": hit_count / total_searches if total_searches else 0.0,
        "avg_latency_ms": avg_latency_ms,
        "saved_time_ms": max(0.0, saved_time_ms),
        "recent_queries": [
            {
                "timestamp": float(timestamp or 0.0),
                "query": str(query or ""),
                "latency_ms": float(latency_ms or 0.0),
                "cache_hit": bool(cache_hit),
            }
            for timestamp, query, latency_ms, cache_hit in recent_queries
        ],
    }


def read_dashboard_data(
    telemetry_path: str | Path = DEFAULT_TELEMETRY_PATH,
    *,
    window: str | None = None,
    since: float | str | None = None,
    until: float | str | None = None,
    hit: bool | None = None,
    query: str | None = None,
    limit: int | str = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Read summary metrics and recent rows from the telemetry database."""
    filters = _normalize_filters(
        window=window,
        since=since,
        until=until,
        hit=hit,
        query=query,
        limit=limit,
    )
    return _read_dashboard_data_filtered(telemetry_path, filters)


def _csv_safe_query(query: str) -> str:
    if query[:1] in CSV_FORMULA_PREFIXES:
        return "'" + query
    return query


def _render_csv(rows: list[tuple[Any, ...]]) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    for timestamp, query, latency_ms, cache_hit in rows:
        writer.writerow(
            [
                float(timestamp or 0.0),
                _csv_safe_query(str(query or "")),
                float(latency_ms or 0.0),
                1 if cache_hit else 0,
            ]
        )
    return output.getvalue()


def read_dashboard_csv(
    telemetry_path: str | Path = DEFAULT_TELEMETRY_PATH,
    *,
    window: str | None = None,
    since: float | str | None = None,
    until: float | str | None = None,
    hit: bool | None = None,
    query: str | None = None,
    limit: int | str = DEFAULT_LIMIT,
) -> str:
    """Render filtered telemetry rows as CSV text with formula-injection guards."""
    filters = _normalize_filters(
        window=window,
        since=since,
        until=until,
        hit=hit,
        query=query,
        limit=limit,
    )
    conn = _connect(telemetry_path)
    try:
        rows = _fetch_recent_rows(conn, filters)
    finally:
        conn.close()
    return _render_csv(rows)


def _format_timestamp(timestamp: float) -> str:
    if timestamp <= 0:
        return "-"
    return datetime.fromtimestamp(timestamp).isoformat(timespec="seconds")


def _truncate_query(query: str, max_length: int = 40) -> str:
    compact = " ".join(query.split())
    if len(compact) <= max_length:
        return compact
    return f"{compact[: max_length - 3]}..."


def render_dashboard_html(
    data: dict[str, Any], *, filters: dict[str, Any] | None = None
) -> str:
    filters = filters or {}
    query_value = filters.get("query") or ""
    window_value = filters.get("window") or ""
    hit_filter = filters.get("hit")
    hit_value = "" if hit_filter is None else ("1" if hit_filter else "0")
    limit_value = filters.get("limit", DEFAULT_LIMIT)
    active = bool(filters.get("active", False))

    rows = []
    for row in data["recent_queries"]:
        rows.append(
            "<tr>"
            f"<td>{html.escape(_format_timestamp(row['timestamp']))}</td>"
            f"<td>{html.escape(_truncate_query(row['query']))}</td>"
            f"<td>{row['latency_ms']:.1f}</td>"
            f"<td>{'yes' if row['cache_hit'] else 'no'}</td>"
            "</tr>"
        )

    if not rows:
        if active:
            rows.append('<tr><td colspan="4">No matching searches.</td></tr>')
        else:
            rows.append('<tr><td colspan="4">No telemetry recorded yet.</td></tr>')

    def _option(value: str, label: str, current: str) -> str:
        selected = " selected" if value == current else ""
        return (
            f'<option value="{html.escape(value, quote=True)}"{selected}>'
            f"{html.escape(label)}</option>"
        )

    window_options = "".join(
        [
            _option("", "All time", window_value),
            _option("24h", "Last 24 hours", window_value),
            _option("7d", "Last 7 days", window_value),
            _option("30d", "Last 30 days", window_value),
        ]
    )
    hit_options = "".join(
        [
            _option("", "All", hit_value),
            _option("1", "Hit", hit_value),
            _option("0", "Miss", hit_value),
        ]
    )

    export_params: list[tuple[str, str]] = []
    if window_value:
        export_params.append(("window", window_value))
    if filters.get("since_explicit") and filters.get("since") is not None:
        export_params.append(("since", str(filters["since"])))
    if filters.get("until_explicit") and filters.get("until") is not None:
        export_params.append(("until", str(filters["until"])))
    if hit_filter is not None:
        export_params.append(("hit", hit_value))
    if query_value:
        export_params.append(("q", query_value))
    if filters.get("limit_explicit"):
        export_params.append(("limit", str(limit_value)))
    export_query = urlencode(export_params)
    export_href = "/api/export.csv" + (f"?{export_query}" if export_query else "")

    query_escaped = html.escape(str(query_value), quote=True)
    export_href_escaped = html.escape(export_href, quote=True)
    generated_at = html.escape(_format_timestamp(float(data["generated_at"])))
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="refresh" content="10">
  <title>MisakaNet Telemetry Dashboard</title>
  <style>
    :root {{
      color-scheme: light;
      font-family:
        ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont,
        "Segoe UI", sans-serif;
      background: #f7f8fb;
      color: #172033;
    }}
    body {{
      margin: 0;
      padding: 32px;
    }}
    main {{
      max-width: 980px;
      margin: 0 auto;
    }}
    h1 {{
      margin: 0 0 6px;
      font-size: 30px;
      font-weight: 700;
    }}
    .updated {{
      margin: 0 0 24px;
      color: #5f6b7a;
    }}
    .metrics {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 12px;
      margin-bottom: 24px;
    }}
    .metric {{
      border: 1px solid #d8dde8;
      border-radius: 8px;
      background: #ffffff;
      padding: 16px;
    }}
    .metric strong {{
      display: block;
      font-size: 26px;
      margin-bottom: 4px;
    }}
    .metric span {{
      color: #5f6b7a;
      font-size: 14px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      border: 1px solid #d8dde8;
      background: #ffffff;
      border-radius: 8px;
      overflow: hidden;
    }}
    th,
    td {{
      padding: 12px 14px;
      border-bottom: 1px solid #e7ebf2;
      text-align: left;
      vertical-align: top;
    }}
    th {{
      background: #edf1f7;
      font-size: 13px;
      text-transform: uppercase;
      letter-spacing: 0;
    }}
    tr:last-child td {{
      border-bottom: 0;
    }}
    .filters {{
      border: 1px solid #d8dde8;
      border-radius: 8px;
      background: #ffffff;
      padding: 14px 16px;
      margin-bottom: 20px;
    }}
    .filters form {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px 14px;
      align-items: end;
    }}
    .filters label {{
      display: block;
      color: #5f6b7a;
      font-size: 13px;
      margin-bottom: 4px;
    }}
    .filters input,
    .filters select,
    .filters button {{
      padding: 7px 9px;
      border: 1px solid #c8d0de;
      border-radius: 6px;
      font: inherit;
    }}
    .filters button {{
      background: #172033;
      color: #ffffff;
      border-color: #172033;
      cursor: pointer;
    }}
    .filter-links {{
      margin: 12px 0 0;
      color: #5f6b7a;
    }}
    .filter-links a {{
      color: #1d4ed8;
    }}
  </style>
</head>
<body>
  <main>
    <h1>MisakaNet Telemetry Dashboard</h1>
    <p class="updated">Updated {generated_at}; refreshes every 10 seconds.</p>
    <section class="filters" aria-label="Dashboard filters">
      <form method="get" action="/">
        <div>
          <label for="window">Window</label>
          <select id="window" name="window">{window_options}</select>
        </div>
        <div>
          <label for="hit">Cache</label>
          <select id="hit" name="hit">{hit_options}</select>
        </div>
        <div>
          <label for="q">Query</label>
          <input id="q" name="q" type="text" value="{query_escaped}">
        </div>
        <div>
          <label for="limit">Limit</label>
          <input id="limit" name="limit" type="number" min="1" max="200"
            value="{html.escape(str(limit_value), quote=True)}">
        </div>
        <div>
          <button type="submit">Apply filters</button>
        </div>
      </form>
      <p class="filter-links">
        Time window:
        <a href="/?window=24h">24h</a> ·
        <a href="/?window=7d">7d</a> ·
        <a href="/?window=30d">30d</a> ·
        <a href="{export_href_escaped}" download>Download CSV</a>
      </p>
    </section>
    <section class="metrics" aria-label="Dashboard metrics">
      <div class="metric"><strong>{data['total_searches']}</strong><span>Total searches</span></div>
      <div class="metric">
        <strong>{data['cache_hit_rate'] * 100:.1f}%</strong><span>Cache hit rate</span>
      </div>
      <div class="metric">
        <strong>{data['avg_latency_ms']:.1f} ms</strong><span>Average latency</span>
      </div>
      <div class="metric">
        <strong>{data['saved_time_ms']:.1f} ms</strong><span>Saved time</span>
      </div>
    </section>
    <table>
      <thead>
        <tr>
          <th>Timestamp</th>
          <th>Query</th>
          <th>Latency</th>
          <th>Cache hit</th>
        </tr>
      </thead>
      <tbody>
        {''.join(rows)}
      </tbody>
    </table>
  </main>
</body>
</html>
"""


def _error_summary(exc: Exception, limit: int = 200) -> str:
    """A single-line, bounded error description that never includes a traceback."""
    text = " ".join(f"{type(exc).__name__}: {exc}".split())
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text


def _http_query_value(qs: dict[str, list[str]], name: str) -> str | None:
    values = qs.get(name)
    if not values:
        return None
    value = values[-1]
    return value if value != "" else None


def _parse_http_hit(raw: str) -> bool:
    text = raw.strip().lower()
    if text in {"1", "true"}:
        return True
    if text in {"0", "false"}:
        return False
    raise ValueError("hit must be one of 0, 1, true, false")


def _parse_http_filter_params(query_string: str) -> dict[str, Any]:
    qs = parse_qs(query_string, keep_blank_values=True)
    kwargs: dict[str, Any] = {}
    for name, key in (
        ("window", "window"),
        ("since", "since"),
        ("until", "until"),
        ("q", "query"),
        ("limit", "limit"),
    ):
        value = _http_query_value(qs, name)
        if value is not None:
            kwargs[key] = value
    hit_raw = _http_query_value(qs, "hit")
    if hit_raw is not None:
        kwargs["hit"] = _parse_http_hit(hit_raw)
    return kwargs


def make_handler(telemetry_path: str | Path = DEFAULT_TELEMETRY_PATH):
    class DashboardHandler(BaseHTTPRequestHandler):
        def _send(
            self,
            status: int,
            content_type: str,
            payload: bytes,
            *,
            no_store: bool = False,
            content_disposition: str | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            if no_store:
                self.send_header("Cache-Control", "no-store")
            if content_disposition is not None:
                self.send_header("Content-Disposition", content_disposition)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self._response_started = True
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _send_json(self, status: int, obj: dict[str, Any], *, no_store: bool = True) -> None:
            payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send(status, "application/json; charset=utf-8", payload, no_store=no_store)

        def do_GET(self) -> None:
            self._response_started = False
            try:
                parsed = urlsplit(self.path)
                route = parsed.path or "/"
                if route == "/":
                    try:
                        filter_kwargs = _parse_http_filter_params(parsed.query)
                        filters = _normalize_filters(**filter_kwargs)
                        data = _read_dashboard_data_filtered(
                            telemetry_path, filters
                        )
                    except ValueError as exc:
                        message = f"Invalid filter: {_error_summary(exc)}\n"
                        self._send(
                            400,
                            "text/plain; charset=utf-8",
                            message.encode("utf-8"),
                        )
                        return
                    except Exception as exc:
                        message = f"Telemetry data unavailable: {_error_summary(exc)}\n"
                        self._send(
                            500,
                            "text/plain; charset=utf-8",
                            message.encode("utf-8"),
                        )
                        return
                    payload = render_dashboard_html(data, filters=filters).encode("utf-8")
                    self._send(200, "text/html; charset=utf-8", payload)
                    return

                if route == "/api/stats":
                    try:
                        filter_kwargs = _parse_http_filter_params(parsed.query)
                        filters = _normalize_filters(**filter_kwargs)
                        data = _read_dashboard_data_filtered(
                            telemetry_path, filters
                        )
                    except ValueError as exc:
                        self._send_json(400, {"error": _error_summary(exc)})
                        return
                    except Exception as exc:
                        self._send_json(500, {"error": _error_summary(exc)})
                        return
                    self._send_json(200, data)
                    return

                if route == "/api/export.csv":
                    try:
                        filter_kwargs = _parse_http_filter_params(parsed.query)
                        csv_text = read_dashboard_csv(
                            telemetry_path, **filter_kwargs
                        )
                    except ValueError as exc:
                        self._send_json(400, {"error": _error_summary(exc)})
                        return
                    except Exception as exc:
                        self._send_json(500, {"error": _error_summary(exc)})
                        return
                    self._send(
                        200,
                        "text/csv; charset=utf-8",
                        csv_text.encode("utf-8"),
                        no_store=True,
                        content_disposition=(
                            'attachment; filename="misakanet-telemetry.csv"'
                        ),
                    )
                    return

                if route == "/healthz":
                    try:
                        read_dashboard_data(telemetry_path)
                    except Exception as exc:
                        self._send_json(503, {"ok": False, "error": _error_summary(exc)})
                        return
                    self._send_json(200, {"ok": True})
                    return

                self.send_error(404, "Not found")
            except Exception as exc:
                # Last-resort guard: never leak a traceback to the client or the server log.
                if not self._response_started:
                    self._send_json(500, {"error": _error_summary(exc)})

        def log_message(self, format: str, *args: object) -> None:
            return

    return DashboardHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8080,
    telemetry_path: str | Path = DEFAULT_TELEMETRY_PATH,
) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(telemetry_path))


_HOST_PATTERN = re.compile(r"^[A-Za-z0-9._:%-]+$")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _has_control_char(value: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _validate_host(host: str) -> str | None:
    if not host:
        return "--host must not be empty"
    if _has_control_char(host) or any(ch.isspace() for ch in host):
        return "--host must not contain whitespace or control characters"
    if not _HOST_PATTERN.fullmatch(host):
        return f"--host must be a hostname or IP address (got {host!r})"
    return None


def _validate_telemetry_path(value: str) -> str | None:
    if not value:
        return "--telemetry-path must not be empty"
    if _has_control_char(value):
        return "--telemetry-path must not contain control characters"
    return None


def _cli_error(message: str) -> int:
    print(f"[ERR] {message}", file=sys.stderr)
    return 2


def _is_loopback(host: str) -> bool:
    return host.lower() in _LOOPBACK_HOSTS


def _format_url_host(host: object) -> str:
    text = str(host)
    if ":" in text and not text.startswith("["):
        return f"[{text}]"
    return text


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    parser = argparse.ArgumentParser(description="Serve the MisakaNet telemetry dashboard.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8080, type=int)
    parser.add_argument("--telemetry-path", default=str(DEFAULT_TELEMETRY_PATH))
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print one telemetry snapshot as JSON and exit without starting the server.",
    )
    parser.add_argument(
        "--csv",
        action="store_true",
        help="Print filtered telemetry rows as CSV and exit without starting the server.",
    )
    parser.add_argument("--window", default=None)
    parser.add_argument("--hit", default=None)
    parser.add_argument("--q", default=None)
    parser.add_argument("--limit", default=None)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 2

    host_error = _validate_host(args.host)
    if host_error:
        return _cli_error(host_error)
    if not 0 <= args.port <= 65535:
        return _cli_error(f"--port must be between 0 and 65535 (got {args.port})")
    telemetry_error = _validate_telemetry_path(args.telemetry_path)
    if telemetry_error:
        return _cli_error(telemetry_error)
    if args.json and args.csv:
        return _cli_error("--json and --csv are mutually exclusive")

    hit_filter: bool | None = None
    if args.hit is not None:
        if args.hit == "hit":
            hit_filter = True
        elif args.hit == "miss":
            hit_filter = False
        else:
            return _cli_error("--hit must be one of hit, miss")

    query_filter: str | None = None
    if args.q is not None:
        if not args.q.strip():
            return _cli_error("--q must not be empty")
        if _has_control_char(args.q):
            return _cli_error("--q must not contain control characters")
        query_filter = args.q

    try:
        filters = _normalize_filters(
            window=args.window,
            hit=hit_filter,
            query=query_filter,
            limit=args.limit if args.limit is not None else DEFAULT_LIMIT,
        )
    except ValueError as exc:
        return _cli_error(str(exc))

    if args.json:
        try:
            data = _read_dashboard_data_filtered(args.telemetry_path, filters)
        except Exception as exc:
            return _cli_error(f"failed to read telemetry data: {_error_summary(exc)}")
        print(json.dumps(data, ensure_ascii=False))
        return 0

    if args.csv:
        try:
            conn = _connect(args.telemetry_path)
            try:
                rows = _fetch_recent_rows(conn, filters)
            finally:
                conn.close()
        except Exception as exc:
            return _cli_error(f"failed to read telemetry data: {_error_summary(exc)}")
        sys.stdout.write(_render_csv(rows))
        return 0

    try:
        server = create_server(args.host, args.port, args.telemetry_path)
    except OSError as exc:
        return _cli_error(
            f"could not bind http://{args.host}:{args.port}/: {_error_summary(exc)}"
        )
    except Exception as exc:
        return _cli_error(f"could not start dashboard server: {_error_summary(exc)}")

    if not _is_loopback(args.host):
        print(
            f"[WARN] --host {args.host} is not loopback: this dashboard has no "
            "authentication and displays local query records; only expose it on "
            "trusted networks or via a local tunnel.",
            file=sys.stderr,
        )

    address = getattr(server, "server_address", None) or ()
    actual_host = address[0] if isinstance(address, tuple) and address else args.host
    actual_port = (
        address[1] if isinstance(address, tuple) and len(address) > 1 else args.port
    )
    print(
        "MisakaNet telemetry dashboard listening on "
        f"http://{_format_url_host(actual_host)}:{actual_port}/"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        close = getattr(server, "server_close", None)
        if callable(close):
            close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
