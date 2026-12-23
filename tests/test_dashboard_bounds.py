"""Bounds for the telemetry dashboard HTTP API and CLI.

These tests exercise the real loopback HTTP server (no mocked handler responses) and the
CLI entry point with a spy on ``create_server`` so a regression that binds during
``--json`` or before argument validation cannot pass silently.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from misakanet.tools import dashboard


def _write_telemetry_db(path) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            """
            CREATE TABLE search_telemetry (
                query TEXT,
                timestamp REAL,
                latency_ms REAL,
                cache_hit INTEGER
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO search_telemetry
                (query, timestamp, latency_ms, cache_hit)
            VALUES (?, ?, ?, ?)
            """,
            [
                ("alpha query", 1_700_000_000.0, 120.0, 0),
                ("alpha query", 1_700_000_001.0, 20.0, 1),
                ("<script>unsafe</script>", 1_700_000_002.0, 30.0, 1),
            ],
        )
        conn.commit()
    finally:
        conn.close()


def _get(url: str):
    try:
        with urlopen(url, timeout=5) as response:
            return response.status, response.headers, response.read()
    except HTTPError as exc:
        return exc.code, exc.headers, exc.read()


@contextlib.contextmanager
def _running_server(telemetry_path):
    server = dashboard.create_server(
        host="127.0.0.1", port=0, telemetry_path=telemetry_path
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_http_routes_serve_real_loopback_responses(tmp_path, capsys):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    expected = dashboard.read_dashboard_data(db)

    with _running_server(db) as base:
        status, headers, body = _get(base + "/")
        assert status == 200
        assert headers.get("Content-Type") == "text/html; charset=utf-8"
        html_text = body.decode("utf-8")
        assert "<!doctype html>" in html_text
        assert 'http-equiv="refresh" content="10"' in html_text
        assert "&lt;script&gt;unsafe&lt;/script&gt;" in html_text

        status, headers, body = _get(base + "/api/stats")
        assert status == 200
        assert headers.get("Content-Type") == "application/json; charset=utf-8"
        assert headers.get("Cache-Control") == "no-store"
        raw = body.decode("utf-8")
        assert "<!doctype html" not in raw
        stats = json.loads(raw)
        assert set(stats) == set(expected)
        assert stats["total_searches"] == 3
        assert stats["cache_hit_rate"] == pytest.approx(2 / 3)
        assert stats["avg_latency_ms"] == pytest.approx(170 / 3)
        assert stats["saved_time_ms"] == pytest.approx(190.0)
        assert len(stats["recent_queries"]) == 3
        assert any(
            row["query"] == "<script>unsafe</script>" for row in stats["recent_queries"]
        )
        assert "&lt;script&gt;" not in raw

        status, headers, body = _get(base + "/healthz")
        assert status == 200
        assert headers.get("Content-Type") == "application/json; charset=utf-8"
        health = json.loads(body.decode("utf-8"))
        assert health == {"ok": True}
        assert "alpha query" not in body.decode("utf-8")

        status, _, _ = _get(base + "/nope")
        assert status == 404

    captured = capsys.readouterr()
    assert "Traceback" not in captured.out
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("kind", ["directory", "garbage"])
def test_http_routes_report_unreadable_telemetry_without_tracebacks(
    tmp_path, capsys, kind
):
    if kind == "directory":
        bad_path = tmp_path / "telemetry.db"
        bad_path.mkdir()
    else:
        bad_path = tmp_path / "telemetry.db"
        bad_path.write_text(
            "this is not a sqlite database SECRET_QUERY_SENTINEL", encoding="utf-8"
        )

    with _running_server(bad_path) as base:
        status, headers, body = _get(base + "/healthz")
        assert status == 503
        assert headers.get("Content-Type") == "application/json; charset=utf-8"
        health = json.loads(body.decode("utf-8"))
        assert health["ok"] is False
        assert isinstance(health["error"], str) and health["error"]
        assert "SECRET_QUERY_SENTINEL" not in body.decode("utf-8")

        status, headers, body = _get(base + "/api/stats")
        assert status == 500
        assert headers.get("Content-Type") == "application/json; charset=utf-8"
        stats_error = json.loads(body.decode("utf-8"))
        assert isinstance(stats_error["error"], str) and stats_error["error"]
        assert "SECRET_QUERY_SENTINEL" not in body.decode("utf-8")

        status, headers, body = _get(base + "/")
        assert status == 500
        assert headers.get("Content-Type") == "text/plain; charset=utf-8"
        text = body.decode("utf-8")
        assert "Traceback" not in text
        assert "SECRET_QUERY_SENTINEL" not in text

    captured = capsys.readouterr()
    assert "Traceback" not in captured.out
    assert "Traceback" not in captured.err


def _forbid_bind(monkeypatch):
    calls = []

    def forbidden(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("create_server must not be called")

    monkeypatch.setattr(dashboard, "create_server", forbidden)
    return calls


@pytest.mark.parametrize(
    "args",
    [
        ["--port", "-1"],
        ["--port", "65536"],
        ["--port", "abc"],
        ["--host", "bad host"],
        ["--host", ""],
        ["--host", "127.0.0.1\x00"],
        ["--telemetry-path", ""],
        ["--telemetry-path", "bad\npath"],
    ],
)
def test_invalid_arguments_return_rc2_before_any_bind(
    tmp_path, monkeypatch, capsys, args
):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    calls = _forbid_bind(monkeypatch)

    if "--telemetry-path" not in args:
        full_args = ["--telemetry-path", str(db), *args]
    else:
        full_args = list(args)

    rc = dashboard.main(full_args)
    captured = capsys.readouterr()
    assert rc == 2
    assert calls == []
    assert captured.err.strip()
    assert "Traceback" not in captured.err
    assert captured.out == ""


def test_invalid_arguments_are_rejected_even_with_json_flag(
    tmp_path, monkeypatch, capsys
):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    calls = _forbid_bind(monkeypatch)

    rc = dashboard.main(["--json", "--telemetry-path", str(db), "--port", "70000"])
    captured = capsys.readouterr()
    assert rc == 2
    assert calls == []
    assert "[ERR]" in captured.err
    assert "Traceback" not in captured.err
    assert captured.out == ""


def test_json_snapshot_prints_data_and_never_binds(tmp_path, monkeypatch, capsys):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    expected = dashboard.read_dashboard_data(db)
    calls = _forbid_bind(monkeypatch)

    rc = dashboard.main(["--json", "--telemetry-path", str(db)])
    captured = capsys.readouterr()

    assert rc == 0
    assert calls == []
    payload = json.loads(captured.out)
    assert set(payload) == set(expected)
    assert payload["total_searches"] == expected["total_searches"] == 3
    assert payload["cache_hit_rate"] == pytest.approx(expected["cache_hit_rate"])
    assert payload["avg_latency_ms"] == pytest.approx(expected["avg_latency_ms"])
    assert payload["saved_time_ms"] == pytest.approx(expected["saved_time_ms"])
    assert payload["recent_queries"] == expected["recent_queries"]
    assert captured.err == ""


def test_json_snapshot_does_not_warn_for_non_loopback_host(
    tmp_path, monkeypatch, capsys
):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    calls = _forbid_bind(monkeypatch)

    rc = dashboard.main(
        ["--json", "--host", "0.0.0.0", "--telemetry-path", str(db)]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert calls == []
    assert "WARN" not in captured.err
    assert json.loads(captured.out)["total_searches"] == 3


@pytest.mark.parametrize("kind", ["directory", "garbage"])
def test_json_snapshot_reports_unreadable_telemetry_as_rc2(
    tmp_path, monkeypatch, capsys, kind
):
    if kind == "directory":
        bad_path = tmp_path / "telemetry.db"
        bad_path.mkdir()
    else:
        bad_path = tmp_path / "telemetry.db"
        bad_path.write_text("not sqlite", encoding="utf-8")
    calls = _forbid_bind(monkeypatch)

    rc = dashboard.main(["--json", "--telemetry-path", str(bad_path)])
    captured = capsys.readouterr()
    assert rc == 2
    assert calls == []
    assert "[ERR]" in captured.err
    assert "Traceback" not in captured.err
    assert captured.out == ""


class _FakeServer:
    def __init__(self, address=("127.0.0.1", 12345), interrupt=False):
        self.server_address = address
        self._interrupt = interrupt
        self.serve_calls = 0
        self.close_calls = 0

    def serve_forever(self):
        self.serve_calls += 1
        if self._interrupt:
            raise KeyboardInterrupt

    def server_close(self):
        self.close_calls += 1


def test_non_loopback_host_warns_and_port_zero_prints_actual_port(
    tmp_path, monkeypatch, capsys
):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    fake = _FakeServer(("127.0.0.1", 12345))
    calls = []

    def fake_create_server(host, port, telemetry_path):
        calls.append((host, port, telemetry_path))
        return fake

    monkeypatch.setattr(dashboard, "create_server", fake_create_server)

    rc = dashboard.main(
        ["--host", "0.0.0.0", "--port", "0", "--telemetry-path", str(db)]
    )
    captured = capsys.readouterr()

    assert rc == 0
    assert calls == [("0.0.0.0", 0, str(db))]
    assert "12345" in captured.out
    assert ":0/" not in captured.out
    assert "not loopback" in captured.err
    assert "trusted networks" in captured.err
    assert "Traceback" not in captured.err
    assert fake.serve_calls == 1
    assert fake.close_calls == 1


@pytest.mark.parametrize(
    "host,address",
    [
        ("127.0.0.1", ("127.0.0.1", 12345)),
        ("localhost", ("127.0.0.1", 12346)),
        ("::1", ("::1", 12347)),
    ],
)
def test_loopback_hosts_do_not_warn(tmp_path, monkeypatch, capsys, host, address):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    fake = _FakeServer(address)
    monkeypatch.setattr(
        dashboard, "create_server", lambda h, p, t: fake
    )

    rc = dashboard.main(["--host", host, "--port", "0", "--telemetry-path", str(db)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "[WARN]" not in captured.err
    assert "Traceback" not in captured.err
    assert fake.serve_calls == 1
    assert fake.close_calls == 1


def test_bind_failure_returns_rc2_without_traceback(tmp_path, monkeypatch, capsys):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)

    def fail_bind(*args, **kwargs):
        raise OSError("address already in use")

    monkeypatch.setattr(dashboard, "create_server", fail_bind)

    rc = dashboard.main(
        ["--host", "127.0.0.1", "--port", "8080", "--telemetry-path", str(db)]
    )
    captured = capsys.readouterr()
    assert rc == 2
    assert "[ERR]" in captured.err
    assert "address already in use" in captured.err
    assert "Traceback" not in captured.err
    assert captured.out == ""


def test_keyboard_interrupt_closes_server_and_returns_zero(
    tmp_path, monkeypatch, capsys
):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    fake = _FakeServer(interrupt=True)
    monkeypatch.setattr(dashboard, "create_server", lambda h, p, t: fake)

    rc = dashboard.main(["--port", "0", "--telemetry-path", str(db)])
    captured = capsys.readouterr()
    assert rc == 0
    assert fake.serve_calls == 1
    assert fake.close_calls == 1
    assert "Traceback" not in captured.err
