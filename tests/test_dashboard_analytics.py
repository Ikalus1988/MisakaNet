"""Analytics filters, CSV export, HTML controls and CLI boundaries for the dashboard.

The HTTP tests exercise a real loopback server (port 0, background thread) with
``urlopen`` so route parsing, status codes, headers and CSV/HTML payloads are
verified end to end rather than through a mocked handler.
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import sqlite3
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import pytest

from misakanet.tools import dashboard


def _seed_rows() -> list[tuple[str, float, float, int]]:
    now = time.time()
    return [
        ("alpha cache hit", now - 3_600.0, 10.0, 1),
        ('alpha cache miss, with "quotes"', now - 7_200.0, 110.0, 0),
        ("Beta gamma\nmultiline", now - 3 * 86_400.0, 50.0, 1),
        ("=1+1", now - 10 * 86_400.0, 30.0, 0),
        ("+SUM(A1:A2)", now - 11 * 86_400.0, 20.0, 0),
        ("-cmd", now - 12 * 86_400.0, 25.0, 1),
        ("@import", now - 13 * 86_400.0, 35.0, 0),
        ("alpha older than month", now - 60 * 86_400.0, 80.0, 0),
    ]


def _write_telemetry_db(path, rows=None) -> None:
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
            INSERT INTO search_telemetry (query, timestamp, latency_ms, cache_hit)
            VALUES (?, ?, ?, ?)
            """,
            _seed_rows() if rows is None else rows,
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


def _get_json(url: str):
    status, headers, body = _get(url)
    return status, headers, body.decode("utf-8")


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


def _csv_rows(raw: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(raw)))


def _url_with(base: str, path: str, params: dict[str, object] | None = None) -> str:
    if not params:
        return base + path
    return base + path + "?" + urlencode(params)


def test_read_dashboard_data_no_filter_shape_and_values_unchanged(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)

    data = dashboard.read_dashboard_data(db)

    assert set(data) == {
        "generated_at",
        "total_searches",
        "cache_hit_rate",
        "avg_latency_ms",
        "saved_time_ms",
        "recent_queries",
    }
    assert data["total_searches"] == 8
    assert data["cache_hit_rate"] == pytest.approx(3 / 8)
    assert data["avg_latency_ms"] == pytest.approx(45.0)
    assert data["saved_time_ms"] == pytest.approx(80.0)
    assert len(data["recent_queries"]) == 8
    assert data["recent_queries"][0]["query"] == "alpha cache hit"
    assert set(data["recent_queries"][0]) == {
        "timestamp",
        "query",
        "latency_ms",
        "cache_hit",
    }


@pytest.mark.parametrize(
    "kwargs",
    [
        {"window": "1y"},
        {"window": ""},
        {"since": "abc"},
        {"until": "nan"},
        {"since": float("inf")},
        {"hit": "yes"},
        {"limit": 0},
        {"limit": 201},
        {"limit": "abc"},
    ],
)
def test_read_dashboard_data_rejects_invalid_filters(tmp_path, kwargs):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)

    with pytest.raises(ValueError):
        dashboard.read_dashboard_data(db, **kwargs)


def test_read_dashboard_data_rejects_since_after_until(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    now = time.time()

    with pytest.raises(ValueError):
        dashboard.read_dashboard_data(db, since=now, until=now - 10)


def test_http_stats_no_filter_is_identical_to_legacy_shape(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    expected = dashboard.read_dashboard_data(db)

    with _running_server(db) as base:
        status, headers, body = _get(base + "/api/stats")

    assert status == 200
    assert headers.get("Content-Type") == "application/json; charset=utf-8"
    assert headers.get("Cache-Control") == "no-store"
    stats = json.loads(body.decode("utf-8"))
    assert set(stats) == set(expected)
    assert stats["total_searches"] == 8
    assert stats["cache_hit_rate"] == pytest.approx(3 / 8)
    assert stats["avg_latency_ms"] == pytest.approx(45.0)
    assert stats["saved_time_ms"] == pytest.approx(80.0)
    assert stats["recent_queries"] == expected["recent_queries"]


def test_http_stats_window_filters_change_metrics(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)

    with _running_server(db) as base:
        status, _, body = _get_json(base + "/api/stats?window=24h")
        assert status == 200
        day = json.loads(body)
        assert day["total_searches"] == 2
        assert day["cache_hit_rate"] == pytest.approx(1 / 2)
        assert day["avg_latency_ms"] == pytest.approx(60.0)
        assert day["saved_time_ms"] == pytest.approx(100.0)
        assert [row["query"] for row in day["recent_queries"]] == [
            "alpha cache hit",
            'alpha cache miss, with "quotes"',
        ]

        status, _, body = _get_json(base + "/api/stats?window=7d")
        assert status == 200
        week = json.loads(body)
        assert week["total_searches"] == 3
        assert week["cache_hit_rate"] == pytest.approx(2 / 3)
        assert week["avg_latency_ms"] == pytest.approx(170 / 3)
        assert week["saved_time_ms"] == pytest.approx(160.0)
        assert len(week["recent_queries"]) == 3

        status, _, body = _get_json(base + "/api/stats?window=30d")
        assert status == 200
        month = json.loads(body)
        assert month["total_searches"] == 7
        assert month["cache_hit_rate"] == pytest.approx(3 / 7)
        assert month["avg_latency_ms"] == pytest.approx(40.0)
        assert len(month["recent_queries"]) == 7
        assert all(
            row["query"] != "alpha older than month"
            for row in month["recent_queries"]
        )

        assert day["total_searches"] != week["total_searches"] != month["total_searches"]


def test_http_stats_since_until_filters_exact_bounds(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    now = time.time()

    with _running_server(db) as base:
        url = _url_with(
            base,
            "/api/stats",
            {
                "since": now - 12 * 86_400.0 - 10,
                "until": now - 9 * 86_400.0 + 10,
            },
        )
        status, _, body = _get_json(url)

    assert status == 200
    stats = json.loads(body)
    assert stats["total_searches"] == 3
    assert stats["cache_hit_rate"] == pytest.approx(1 / 3)
    assert stats["avg_latency_ms"] == pytest.approx(25.0)
    assert [row["query"] for row in stats["recent_queries"]] == [
        "=1+1",
        "+SUM(A1:A2)",
        "-cmd",
    ]


def test_http_stats_hit_and_query_and_limit_combinations(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)

    with _running_server(db) as base:
        status, _, body = _get_json(base + "/api/stats?hit=1")
        assert status == 200
        hits = json.loads(body)
        assert hits["total_searches"] == 3
        assert hits["cache_hit_rate"] == pytest.approx(1.0)
        assert hits["avg_latency_ms"] == pytest.approx(85 / 3)
        assert all(row["cache_hit"] is True for row in hits["recent_queries"])

        status, _, body = _get_json(base + "/api/stats?hit=0&limit=2")
        assert status == 200
        misses = json.loads(body)
        assert misses["total_searches"] == 5
        assert misses["cache_hit_rate"] == pytest.approx(0.0)
        assert len(misses["recent_queries"]) == 2
        assert all(row["cache_hit"] is False for row in misses["recent_queries"])

        for query in ("alpha", "ALPHA"):
            status, _, body = _get_json(
                _url_with(base, "/api/stats", {"q": query})
            )
            assert status == 200
            matched = json.loads(body)
            assert matched["total_searches"] == 3
            assert matched["cache_hit_rate"] == pytest.approx(1 / 3)
            assert matched["avg_latency_ms"] == pytest.approx(200 / 3)
            assert all(
                "alpha" in row["query"].lower()
                for row in matched["recent_queries"]
            )

        status, _, body = _get_json(base + "/api/stats?q=%25")
        assert status == 200
        assert json.loads(body)["total_searches"] == 0

        status, _, body = _get_json(
            _url_with(base, "/api/stats", {"q": 'miss, with "quotes"'})
        )
        assert status == 200
        quoted = json.loads(body)
        assert quoted["total_searches"] == 1
        assert quoted["recent_queries"][0]["query"] == 'alpha cache miss, with "quotes"'

        status, _, body = _get_json(
            base + "/api/stats?window=30d&hit=0&q=alpha&limit=1"
        )
        assert status == 200
        combo = json.loads(body)
        assert combo["total_searches"] == 1
        assert combo["cache_hit_rate"] == pytest.approx(0.0)
        assert combo["avg_latency_ms"] == pytest.approx(110.0)
        assert [row["query"] for row in combo["recent_queries"]] == [
            'alpha cache miss, with "quotes"'
        ]


@pytest.mark.parametrize(
    "query_string",
    [
        "window=1y",
        "since=abc",
        "until=nan",
        "limit=0",
        "limit=999",
        "limit=abc",
        "hit=x",
        "hit=maybe",
    ],
)
def test_http_invalid_filter_returns_400_json_without_traceback(
    tmp_path, capsys, query_string
):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)

    with _running_server(db) as base:
        for path in ("/api/stats", "/api/export.csv"):
            status, headers, body = _get(f"{base}{path}?{query_string}")
            assert status == 400
            assert headers.get("Content-Type") == "application/json; charset=utf-8"
            payload = json.loads(body.decode("utf-8"))
            assert set(payload) == {"error"}
            assert isinstance(payload["error"], str) and payload["error"]
            assert "total_searches" not in payload
            assert "recent_queries" not in payload

        status, headers, body = _get(f"{base}/?{query_string}")
        assert status == 400
        assert headers.get("Content-Type") == "text/plain; charset=utf-8"
        assert "Traceback" not in body.decode("utf-8")

    captured = capsys.readouterr()
    assert "Traceback" not in captured.out
    assert "Traceback" not in captured.err


def test_http_invalid_filter_since_after_until_returns_400(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    now = time.time()
    query_string = urlencode({"since": now, "until": now - 60})

    with _running_server(db) as base:
        status, headers, body = _get(f"{base}/api/stats?{query_string}")
        assert status == 400
        assert headers.get("Content-Type") == "application/json; charset=utf-8"
        payload = json.loads(body.decode("utf-8"))
        assert "error" in payload and "total_searches" not in payload


def test_http_export_csv_headers_roundtrip_escape_and_formula_guard(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)

    with _running_server(db) as base:
        status, headers, body = _get(base + "/api/export.csv")

    assert status == 200
    assert headers.get("Content-Type") == "text/csv; charset=utf-8"
    disposition = headers.get("Content-Disposition")
    assert disposition == 'attachment; filename="misakanet-telemetry.csv"'
    assert headers.get("Cache-Control") == "no-store"

    raw = body.decode("utf-8")
    rows = _csv_rows(raw)
    assert rows[0] == ["timestamp", "query", "latency_ms", "cache_hit"]
    assert len(rows) == 9  # header + 8 telemetry rows
    assert all(len(row) == 4 for row in rows)

    queries = [row[1] for row in rows[1:]]
    assert queries[0] == "alpha cache hit"
    assert 'alpha cache miss, with "quotes"' in queries
    assert "Beta gamma\nmultiline" in queries

    formula_cells = {
        "=1+1": "'=1+1",
        "+SUM(A1:A2)": "'+SUM(A1:A2)",
        "-cmd": "'-cmd",
        "@import": "'@import",
    }
    for original, expected in formula_cells.items():
        assert expected in queries
        assert original not in queries
        assert not expected.startswith(original[0])

    by_query = {row[1]: row for row in rows[1:]}
    assert by_query['alpha cache miss, with "quotes"'][3] == "0"
    assert by_query["alpha cache hit"][3] == "1"
    assert float(by_query["alpha cache hit"][2]) == pytest.approx(10.0)
    assert float(by_query["alpha cache hit"][0]) > 0


def test_http_export_csv_applies_same_filters_and_limit(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)

    with _running_server(db) as base:
        status, _, body = _get(base + "/api/export.csv?window=7d")
        assert status == 200
        week_rows = _csv_rows(body.decode("utf-8"))
        assert len(week_rows) == 4  # header + 3 rows
        assert [row[1] for row in week_rows[1:]] == [
            "alpha cache hit",
            'alpha cache miss, with "quotes"',
            "Beta gamma\nmultiline",
        ]

        status, _, body = _get(base + "/api/export.csv?window=24h&hit=1&limit=2")
        assert status == 200
        filtered_rows = _csv_rows(body.decode("utf-8"))
        assert len(filtered_rows) == 2
        assert filtered_rows[1][1] == "alpha cache hit"
        assert filtered_rows[1][3] == "1"

        query = urlencode({"q": 'miss, with "quotes"'})
        status, _, body = _get(f"{base}/api/export.csv?{query}")
        assert status == 200
        quoted_rows = _csv_rows(body.decode("utf-8"))
        assert len(quoted_rows) == 2
        assert quoted_rows[1][1] == 'alpha cache miss, with "quotes"'

        status, _, body = _get(_url_with(base, "/api/export.csv", {"q": "multiline"}))
        assert status == 200
        # Substring match on the full multiline query keeps the embedded newline
        # as one CSV field when parsed back through csv.reader.
        assert _csv_rows(body.decode("utf-8"))[1][1] == "Beta gamma\nmultiline"


def test_http_html_controls_links_echo_and_xss_escaping(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)

    with _running_server(db) as base:
        status, headers, body = _get(base + "/")
        assert status == 200
        assert headers.get("Content-Type") == "text/html; charset=utf-8"
        page = body.decode("utf-8")
        for text in (
            "<!doctype html>",
            'http-equiv="refresh" content="10"',
            "MisakaNet Telemetry Dashboard",
            "Total searches",
            "Cache hit rate",
            "Average latency",
            "Saved time",
            '<form method="get" action="/">',
            '<select id="window" name="window">',
            '<select id="hit" name="hit">',
            '<input id="q" name="q"',
            '<input id="limit" name="limit"',
            "Download CSV",
            "/api/export.csv",
            "/?window=24h",
            "/?window=7d",
            "/?window=30d",
        ):
            assert text in page

        params = {"window": "24h", "hit": "1", "q": "alpha", "limit": "5"}
        status, _, body = _get(_url_with(base, "/", params))
        assert status == 200
        filtered_page = body.decode("utf-8")
        assert 'value="alpha"' in filtered_page
        assert 'value="5"' in filtered_page
        assert 'value="24h" selected' in filtered_page
        assert 'value="1" selected' in filtered_page
        assert "Download CSV" in filtered_page
        link_line = next(
            line for line in filtered_page.splitlines() if "Download CSV" in line
        )
        href = link_line.split('href="', 1)[1].split('"', 1)[0]
        assert href.startswith("/api/export.csv?")
        for expected in ("window=24h", "hit=1", "q=alpha", "limit=5"):
            assert expected in href

        xss = "<script>SENTINEL</script>"
        status, _, body = _get(_url_with(base, "/", {"q": xss}))
        assert status == 200
        xss_page = body.decode("utf-8")
        assert xss not in xss_page
        assert "<script>SENTINEL" not in xss_page
        assert "&lt;script&gt;SENTINEL&lt;/script&gt;" in xss_page
        assert "No matching searches." in xss_page

        payload = '"><img src=x onerror=SENTINEL>'
        status, _, body = _get(_url_with(base, "/", {"q": payload}))
        assert status == 200
        payload_page = body.decode("utf-8")
        assert payload not in payload_page
        assert '"><img src=x onerror=SENTINEL>' not in payload_page
        assert "&quot;&gt;&lt;img src=x onerror=SENTINEL&gt;" in payload_page

        status, _, body = _get(base + "/api/export.csv?q=alpha")
        assert status == 200
        assert "alpha cache hit" in body.decode("utf-8")


def test_http_html_empty_database_keeps_readable_empty_state(tmp_path):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db, rows=[])

    with _running_server(db) as base:
        status, _, body = _get(base + "/")
        assert status == 200
        assert "No telemetry recorded yet." in body.decode("utf-8")
        assert "No matching searches." not in body.decode("utf-8")

        status, _, body = _get(base + "/?q=missing")
        assert status == 200
        assert "No matching searches." in body.decode("utf-8")


def test_cli_json_with_filters_matches_http_stats(tmp_path, monkeypatch, capsys):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    with monkeypatch.context() as patch:
        patch.setattr(
            dashboard,
            "create_server",
            lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("create_server must not be called")
            ),
        )

        rc = dashboard.main(
            [
                "--json",
                "--window",
                "24h",
                "--hit",
                "hit",
                "--q",
                "alpha",
                "--limit",
                "2",
                "--telemetry-path",
                str(db),
            ]
        )
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert set(payload) == {
        "generated_at",
        "total_searches",
        "cache_hit_rate",
        "avg_latency_ms",
        "saved_time_ms",
        "recent_queries",
    }

    with _running_server(db) as base:
        status, _, body = _get_json(
            base + "/api/stats?window=24h&hit=1&q=alpha&limit=2"
        )
    assert status == 200
    api = json.loads(body)
    assert payload["total_searches"] == api["total_searches"] == 1
    assert payload["cache_hit_rate"] == pytest.approx(api["cache_hit_rate"])
    assert payload["avg_latency_ms"] == pytest.approx(api["avg_latency_ms"])
    assert payload["saved_time_ms"] == pytest.approx(api["saved_time_ms"])
    assert payload["recent_queries"] == api["recent_queries"]


def test_cli_json_no_filter_matches_legacy_contract(tmp_path, monkeypatch, capsys):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    expected = dashboard.read_dashboard_data(db)

    def forbidden(*args, **kwargs):
        raise AssertionError("create_server must not be called")

    monkeypatch.setattr(dashboard, "create_server", forbidden)

    rc = dashboard.main(["--json", "--telemetry-path", str(db)])
    captured = capsys.readouterr()

    assert rc == 0
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert set(payload) == set(expected)
    assert payload["total_searches"] == expected["total_searches"] == 8
    assert payload["cache_hit_rate"] == pytest.approx(expected["cache_hit_rate"])
    assert payload["avg_latency_ms"] == pytest.approx(expected["avg_latency_ms"])
    assert payload["saved_time_ms"] == pytest.approx(expected["saved_time_ms"])
    assert payload["recent_queries"] == expected["recent_queries"]
    assert "filters" not in payload


def test_cli_csv_matches_http_export(tmp_path, monkeypatch, capsys):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    with monkeypatch.context() as patch:
        patch.setattr(
            dashboard,
            "create_server",
            lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("create_server must not be called")
            ),
        )

        rc = dashboard.main(
            [
                "--csv",
                "--window",
                "7d",
                "--limit",
                "2",
                "--telemetry-path",
                str(db),
            ]
        )
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.err == ""

    with _running_server(db) as base:
        status, _, body = _get(base + "/api/export.csv?window=7d&limit=2")
    assert status == 200
    api_rows = _csv_rows(body.decode("utf-8"))
    cli_rows = _csv_rows(captured.out)
    assert cli_rows == api_rows
    assert cli_rows[0] == ["timestamp", "query", "latency_ms", "cache_hit"]
    assert len(cli_rows) == 3
    assert [row[1] for row in cli_rows[1:]] == [
        "alpha cache hit",
        'alpha cache miss, with "quotes"',
    ]


@pytest.mark.parametrize(
    "args",
    [
        ["--window", "1y"],
        ["--hit", "maybe"],
        ["--limit", "0"],
        ["--limit", "999"],
        ["--limit", "abc"],
        ["--q", ""],
        ["--q", "bad\nquery"],
        ["--json", "--csv"],
        ["--json", "--csv", "--window", "24h"],
    ],
)
@pytest.mark.parametrize("mode", ["snapshot", "serve"])
def test_cli_invalid_filter_arguments_return_rc2_before_any_bind(
    tmp_path, monkeypatch, capsys, args, mode
):
    db = tmp_path / "telemetry.db"
    _write_telemetry_db(db)
    calls = []

    def forbidden(*call_args, **kwargs):
        calls.append((call_args, kwargs))
        raise AssertionError("create_server must not be called")

    monkeypatch.setattr(dashboard, "create_server", forbidden)

    prefix = ["--json"] if mode == "snapshot" and "--json" not in args else []
    if "--json" in args and mode == "serve":
        # Keep --json --csv combinations as given; they are mutually exclusive.
        prefix = []
    full_args = [*prefix, *args, "--telemetry-path", str(db)]
    rc = dashboard.main(full_args)
    captured = capsys.readouterr()

    assert rc == 2
    assert calls == []
    assert captured.out == ""
    assert captured.err.strip()
    assert "Traceback" not in captured.err


def test_cli_csv_unreadable_telemetry_returns_rc2_without_bind(
    tmp_path, monkeypatch, capsys
):
    bad_path = tmp_path / "telemetry.db"
    bad_path.write_text("not sqlite", encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError("create_server must not be called")

    monkeypatch.setattr(dashboard, "create_server", forbidden)

    rc = dashboard.main(["--csv", "--telemetry-path", str(bad_path)])
    captured = capsys.readouterr()

    assert rc == 2
    assert "[ERR]" in captured.err
    assert "Traceback" not in captured.err
    assert captured.out == ""
