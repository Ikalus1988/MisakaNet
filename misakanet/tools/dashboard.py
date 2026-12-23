"""Telemetry dashboard for MisakaNet search usage."""

from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
import sys
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from misakanet.console import force_utf8_streams

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TELEMETRY_PATH = REPO_ROOT / ".cache" / "langchain_telemetry.db"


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


def read_dashboard_data(telemetry_path: str | Path = DEFAULT_TELEMETRY_PATH) -> dict[str, Any]:
    """Read summary metrics and recent rows from the telemetry database."""
    conn = _connect(telemetry_path)
    try:
        total_searches = int(
            conn.execute("SELECT COUNT(*) FROM search_telemetry").fetchone()[0]
        )
        hit_count = int(
            conn.execute(
                "SELECT COUNT(*) FROM search_telemetry WHERE cache_hit = 1"
            ).fetchone()[0]
        )
        avg_latency_ms = float(
            conn.execute("SELECT AVG(latency_ms) FROM search_telemetry").fetchone()[0]
            or 0.0
        )
        avg_hit_latency = conn.execute(
            "SELECT AVG(latency_ms) FROM search_telemetry WHERE cache_hit = 1"
        ).fetchone()[0]
        avg_miss_latency = conn.execute(
            "SELECT AVG(latency_ms) FROM search_telemetry WHERE cache_hit = 0"
        ).fetchone()[0]
        recent_queries = conn.execute(
            """
            SELECT timestamp, query, latency_ms, cache_hit
            FROM search_telemetry
            ORDER BY timestamp DESC
            LIMIT 20
            """
        ).fetchall()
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

def _format_timestamp(timestamp: float) -> str:
    if timestamp <= 0:
        return "-"
    return datetime.fromtimestamp(timestamp).isoformat(timespec="seconds")


def _truncate_query(query: str, max_length: int = 40) -> str:
    compact = " ".join(query.split())
    if len(compact) <= max_length:
        return compact
    return f"{compact[: max_length - 3]}..."


def render_dashboard_html(data: dict[str, Any]) -> str:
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
        rows.append('<tr><td colspan="4">No telemetry recorded yet.</td></tr>')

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
  </style>
</head>
<body>
  <main>
    <h1>MisakaNet Telemetry Dashboard</h1>
    <p class="updated">Updated {generated_at}; refreshes every 10 seconds.</p>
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


def make_handler(telemetry_path: str | Path = DEFAULT_TELEMETRY_PATH):
    class DashboardHandler(BaseHTTPRequestHandler):
        def _send(
            self,
            status: int,
            content_type: str,
            payload: bytes,
            *,
            no_store: bool = False,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            if no_store:
                self.send_header("Cache-Control", "no-store")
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
                if self.path in {"/", ""}:
                    try:
                        data = read_dashboard_data(telemetry_path)
                    except Exception as exc:
                        message = f"Telemetry data unavailable: {_error_summary(exc)}\n"
                        self._send(
                            500,
                            "text/plain; charset=utf-8",
                            message.encode("utf-8"),
                        )
                        return
                    payload = render_dashboard_html(data).encode("utf-8")
                    self._send(200, "text/html; charset=utf-8", payload)
                    return

                if self.path == "/api/stats":
                    try:
                        data = read_dashboard_data(telemetry_path)
                    except Exception as exc:
                        self._send_json(500, {"error": _error_summary(exc)})
                        return
                    self._send_json(200, data)
                    return

                if self.path == "/healthz":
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

    if args.json:
        try:
            data = read_dashboard_data(args.telemetry_path)
        except Exception as exc:
            return _cli_error(f"failed to read telemetry data: {_error_summary(exc)}")
        print(json.dumps(data, ensure_ascii=False))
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
