#!/usr/bin/env python3
"""HTTP D1 write path + statement splitter for high-throughput auto-publish."""
from __future__ import annotations

import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import d1_query  # noqa: E402
from scripts import d1_revisions_remote as remote  # noqa: E402


class _Response:
    def __init__(self, payload: dict):
        self._data = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._data


def test_split_sql_statements_keeps_semicolons_inside_literals_and_skips_comments():
    sql = (
        "-- header; not a statement\n"
        "INSERT INTO t (v) VALUES ('a;b');\n"
        "INSERT INTO t (v) VALUES ('it''s; fine'); /* note; */\n"
        "DELETE FROM t WHERE v = \"x;y\";\n"
    )
    got = remote.split_sql_statements(sql)
    assert got == [
        "INSERT INTO t (v) VALUES ('a;b');",
        "INSERT INTO t (v) VALUES ('it''s; fine');",
        'DELETE FROM t WHERE v = "x;y";',
    ]


def test_production_execute_sql_uses_cloudflare_http_when_token_is_set(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("MISAKANET_D1_FORCE_WRANGLER", raising=False)
    monkeypatch.setattr(remote, "resolve_database_id", lambda *a, **k: "db-uuid")
    calls = []

    def fake_urlopen(req, timeout=60):
        calls.append((req.full_url, json.loads(req.data.decode("utf-8"))))
        return _Response({"success": True, "result": []})

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(remote.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not spawn wrangler")))
    remote.production_execute_sql("INSERT INTO t VALUES (1);\nUPDATE t SET v = 2;")
    assert len(calls) == 1
    assert calls[0][0].endswith("/d1/database/db-uuid/query")
    assert calls[0][1]["sql"] == "INSERT INTO t VALUES (1);\nUPDATE t SET v = 2;"


def test_production_execute_sql_falls_back_to_statements_only_on_multiple_statement_rejection(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("MISAKANET_D1_FORCE_WRANGLER", raising=False)
    monkeypatch.setattr(remote, "resolve_database_id", lambda *a, **k: "db-uuid")
    seen = []

    def fake_urlopen(req, timeout=60):
        sql = json.loads(req.data.decode("utf-8"))["sql"]
        seen.append(sql)
        if len(seen) == 1:
            body = json.dumps({"success": False, "errors": [
                {"message": "A query was executed with multiple statements."}]}).encode()
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(body))
        return _Response({"success": True, "result": []})

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    remote.production_execute_sql("INSERT INTO t VALUES ('a;b');\nUPDATE t SET v = 2;")
    assert seen[0] == "INSERT INTO t VALUES ('a;b');\nUPDATE t SET v = 2;"
    assert seen[1:] == ["INSERT INTO t VALUES ('a;b');", "UPDATE t SET v = 2;"]


def test_production_execute_sql_does_not_rerun_on_real_sql_error(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("MISAKANET_D1_FORCE_WRANGLER", raising=False)
    monkeypatch.setattr(remote, "resolve_database_id", lambda *a, **k: "db-uuid")
    seen = []

    def fake_urlopen(req, timeout=60):
        seen.append(req.full_url)
        body = json.dumps({"success": False, "errors": [
            {"message": "no such table: t"}]}).encode()
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(body))

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteD1Error, match="no such table"):
        remote.production_execute_sql("INSERT INTO t VALUES (1);")
    assert len(seen) == 1


def test_resolve_database_id_is_cached_per_db_name(monkeypatch):
    monkeypatch.delenv("MISAKANET_D1_ID", raising=False)
    d1_query._DB_ID_CACHE.clear()
    calls = []

    def fake_urlopen(req, timeout=60):
        calls.append(req.full_url)
        return _Response({"success": True, "result": [
            {"name": "misakanet-db", "uuid": "db-1"},
            {"name": "misakanet-ops", "uuid": "db-2"},
        ]})

    monkeypatch.setattr(d1_query.urllib.request, "urlopen", fake_urlopen)
    assert d1_query.resolve_database_id("tok", account="acct", db_name="misakanet-db") == "db-1"
    assert d1_query.resolve_database_id("tok", account="acct", db_name="misakanet-db") == "db-1"
    assert len(calls) == 1
    assert d1_query.resolve_database_id("tok", account="acct", db_name="misakanet-ops") == "db-2"
    assert len(calls) == 2
