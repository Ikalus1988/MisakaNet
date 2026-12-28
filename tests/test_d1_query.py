#!/usr/bin/env python3
"""Fail-closed contract of scripts/d1_query.py: None (never a fabricated empty result) on failure."""
from __future__ import annotations

import json

import pytest

import scripts.d1_query as dq


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _set_token_env(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setenv("MISAKANET_D1_ID", "dbid")


def test_token_query_returns_rows(monkeypatch):
    _set_token_env(monkeypatch)
    monkeypatch.setattr(dq.urllib.request, "urlopen",
                        lambda req, timeout=60: _Resp({"success": True,
                                                       "result": [{"results": [{"id": "a"}]}]}))
    assert dq.d1_query("db", "SELECT id FROM lessons") == [{"id": "a"}]


def test_token_query_fails_closed_on_error_envelope_or_missing_result(monkeypatch):
    _set_token_env(monkeypatch)
    for payload in (
        {"success": False, "errors": [{"message": "boom"}]},
        {"success": True, "result": []},
    ):
        monkeypatch.setattr(dq.urllib.request, "urlopen",
                            lambda req, timeout=60, p=payload: _Resp(p))
        assert dq.d1_query("db", "SELECT 1") is None, payload


def test_token_query_returns_empty_list_for_a_genuinely_empty_table(monkeypatch):
    _set_token_env(monkeypatch)
    monkeypatch.setattr(dq.urllib.request, "urlopen",
                        lambda req, timeout=60: _Resp({"success": True, "result": [{"results": []}]}))
    assert dq.d1_query("db", "SELECT id FROM lessons") == []


def _mcporter_env(monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setenv("MISAKANET_D1_ID", "dbid")


class _Proc:
    def __init__(self, rc, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = rc, stdout, stderr


def test_mcporter_query_fails_closed(monkeypatch):
    _mcporter_env(monkeypatch)
    for proc in (
        _Proc(1, "", "auth failed"),
        _Proc(0, "", ""),
        _Proc(0, json.dumps({"not_rows": []})),
        _Proc(0, "not-json"),
    ):
        monkeypatch.setattr(dq.subprocess, "run", lambda *a, p=proc, **k: p)
        assert dq.d1_query("db", "SELECT id FROM lessons") is None, proc


def test_mcporter_query_accepts_list_or_rows_object(monkeypatch):
    _mcporter_env(monkeypatch)
    rows = [{"id": "a"}]
    for stdout in (json.dumps(rows), json.dumps({"rows": rows})):
        monkeypatch.setattr(dq.subprocess, "run", lambda *a, s=stdout, **k: _Proc(0, s))
        assert dq.d1_query("db", "SELECT id FROM lessons") == rows

# --- the opt-in wrangler backend (MISAKANET_D1_WRANGLER=1) ------------------------------------
#
# A maintainer machine with `wrangler login` but no D1 API token could otherwise not run the
# production verifiers at all (2026-12-28). The backend is env-gated so CI and the mcporter tests
# above keep exactly the behaviour they had; these tests pin that the gate works and that the
# wrangler path fails closed like the other two.

def _wrangler_env(monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.setenv("MISAKANET_D1_WRANGLER", "1")


def test_wrangler_backend_is_opt_in(monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.delenv("MISAKANET_D1_WRANGLER", raising=False)
    calls = []
    monkeypatch.setattr(dq, "_wrangler_query", lambda *a, **k: calls.append(1))
    # Without the gate the mcporter path is taken; wrangler must never be consulted.
    monkeypatch.setattr(dq.subprocess, "run", lambda *a, **k: _Proc(0, "", ""))
    assert dq.d1_query("db", "SELECT 1") is None
    assert calls == []


def test_wrangler_backend_returns_rows(monkeypatch):
    _wrangler_env(monkeypatch)
    monkeypatch.setattr(dq.shutil, "which", lambda name: "/usr/bin/npx")
    payload = json.dumps([{"results": [{"id": "a"}], "success": True}])
    monkeypatch.setattr(dq.subprocess, "run", lambda *a, **k: _Proc(0, payload, ""))
    assert dq.d1_query("db", "SELECT id FROM lessons") == [{"id": "a"}]


def test_wrangler_backend_tolerates_progress_lines_before_the_json(monkeypatch):
    _wrangler_env(monkeypatch)
    monkeypatch.setattr(dq.shutil, "which", lambda name: "/usr/bin/npx")
    payload = "├ Checking\n│ 🌀 Uploading\n" + json.dumps([{"results": [], "success": True}])
    monkeypatch.setattr(dq.subprocess, "run", lambda *a, **k: _Proc(0, payload, ""))
    assert dq.d1_query("db", "SELECT id FROM lessons") == []


def test_wrangler_backend_fails_closed(monkeypatch):
    _wrangler_env(monkeypatch)
    monkeypatch.setattr(dq.shutil, "which", lambda name: "/usr/bin/npx")
    for proc in (
        _Proc(1, "", "command line too long"),                       # nonzero exit
        _Proc(0, "not-json", ""),                                    # unparseable
        _Proc(0, json.dumps({"results": [{"id": "a"}]}), ""),        # not a list of result sets
        _Proc(0, json.dumps([{"success": False}]), ""),              # query did not succeed
        _Proc(0, json.dumps([{"success": True}]), ""),               # no results key
        _Proc(0, json.dumps([{"success": True, "results": "nope"}]), ""),  # results not a list
    ):
        monkeypatch.setattr(dq.subprocess, "run", lambda *a, p=proc, **k: p)
        assert dq.d1_query("db", "SELECT id FROM lessons") is None, proc


def test_wrangler_backend_needs_npx(monkeypatch):
    _wrangler_env(monkeypatch)
    monkeypatch.setattr(dq.shutil, "which", lambda name: None)
    assert dq.d1_query("db", "SELECT 1") is None
