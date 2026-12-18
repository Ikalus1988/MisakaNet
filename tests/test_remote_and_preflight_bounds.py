#!/usr/bin/env python3
"""Offline bounds/security tests for `misakanet.remote` and CJK trigger tokenization.

Network is stubbed; these tests assert call ordering (reject before `urlopen`), bounded reads on
both success and HTTPError branches, credential redaction in error messages, and Chinese trigger
recall in `scripts/mcp_preflight.py`.
"""
from __future__ import annotations

import contextlib
import http.server
import io
import json
import socket
import sys
import threading
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from misakanet import remote  # noqa: E402
from scripts import mcp_preflight as pf  # noqa: E402


class _StreamResponse:
    status = 200

    def __init__(self, body: bytes):
        self._body = body
        self.read_sizes: list[int] = []

    def read(self, size: int = -1) -> bytes:
        self.read_sizes.append(size)
        if size is None or size < 0:
            return self._body
        return self._body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _ok_payload() -> dict:
    return {"result": {"structuredContent": {"results": []}}}


@contextlib.contextmanager
def _redirect_server(location: str):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.server.requests += 1
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length:
                self.rfile.read(length)
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.requests = 0
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}/mcp", server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _clear_proxy_env(monkeypatch):
    for key in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY",
                "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")


# ── URL scheme validation happens before any network call ────────────────────

@pytest.mark.parametrize("endpoint_url", [
    "file:///etc/passwd",
    "ftp://127.0.0.1/x",
    "gopher://127.0.0.1/x",
])
def test_non_http_scheme_is_rejected_before_urlopen(monkeypatch, endpoint_url):
    calls = []

    def fake_urlopen(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("urlopen must not be called for non-HTTP(S) URLs")

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError):
        remote.call("misakanet_search", {"query": "x"}, endpoint_url=endpoint_url)
    assert calls == []


def test_endpoint_without_hostname_is_rejected_before_urlopen(monkeypatch):
    calls = []

    def fake_urlopen(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("urlopen must not be called for a hostname-less endpoint")

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError):
        remote.call("misakanet_search", {"query": "x"}, endpoint_url="https:///mcp")
    assert calls == []


def test_non_http_scheme_from_environment_is_rejected_before_urlopen(monkeypatch):
    calls = []

    def fake_urlopen(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("urlopen must not be called for a non-HTTP(S) environment endpoint")

    monkeypatch.setenv("MISAKANET_ENDPOINT", "ftp://127.0.0.1/x")
    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError):
        remote.call("misakanet_search", {"query": "x"})
    assert calls == []


# ── replies are read with a hard upper bound on both branches ────────────────

def test_oversized_success_reply_is_bounded_and_rejected(monkeypatch):
    body = b"x" * (remote.MAX_REMOTE_REPLY_BYTES + 1)
    response = _StreamResponse(body)

    def fake_urlopen(request, timeout=None):
        return response

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError, match="exceeded"):
        remote.call("misakanet_search", {"query": "x"})
    assert response.read_sizes == [remote.MAX_REMOTE_REPLY_BYTES + 1]


def test_oversized_http_error_reply_is_bounded_and_rejected(monkeypatch):
    body = b"x" * (remote.MAX_REMOTE_REPLY_BYTES + 1)
    fp = io.BytesIO(body)
    http_error = urllib.error.HTTPError(
        "https://example.test/mcp", 502, "Bad Gateway", None, fp
    )

    def fake_urlopen(request, timeout=None):
        raise http_error

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError, match="exceeded"):
        remote.call("misakanet_search", {"query": "x"}, endpoint_url="https://example.test/mcp")
    assert fp.tell() == remote.MAX_REMOTE_REPLY_BYTES + 1


def test_small_reply_is_read_once_with_the_limit_plus_one(monkeypatch):
    body = json.dumps(_ok_payload()).encode()
    response = _StreamResponse(body)

    def fake_urlopen(request, timeout=None):
        return response

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    assert remote.call("misakanet_search", {"query": "x"}) == {"results": []}
    assert response.read_sizes == [remote.MAX_REMOTE_REPLY_BYTES + 1]


# ── redirects are refused without following or leaking credentials ──────────

@pytest.mark.parametrize("location", [
    "http://example.com/pwn",
    "ftp://127.0.0.1:1/pwn",
])
def test_302_redirect_is_refused_without_following(monkeypatch, location):
    _clear_proxy_env(monkeypatch)
    connect_hosts: list[str] = []
    real_create_connection = socket.create_connection

    def tracking_create_connection(address, *args, **kwargs):
        host = address[0]
        connect_hosts.append(host)
        if host not in ("127.0.0.1", "localhost"):
            raise AssertionError(f"unexpected external connection attempt: {address}")
        return real_create_connection(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", tracking_create_connection)
    with _redirect_server(location) as (endpoint_url, server):
        with pytest.raises(remote.RemoteError) as info:
            remote.call("misakanet_search", {"query": "x"}, endpoint_url=endpoint_url)
        assert server.requests == 1

    message = str(info.value)
    assert "HTTP 302" in message
    assert "misakanet.org" not in message
    assert connect_hosts == ["127.0.0.1"]


# ── errors report the actual endpoint, without credentials ──────────────────

def test_network_error_reports_sanitized_actual_endpoint(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append(request)
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    endpoint_url = "https://alice:topsecret@custom.example/mcp"
    with pytest.raises(remote.RemoteError) as info:
        remote.call("misakanet_search", {"query": "x"}, endpoint_url=endpoint_url)

    message = str(info.value)
    assert "custom.example" in message
    assert "https://custom.example/mcp" in message
    assert "topsecret" not in message
    assert "alice" not in message
    assert "misakanet.org" not in message
    assert len(calls) == 1


def test_network_error_redacts_credentials_in_exception_reason(monkeypatch):
    endpoint_url = "https://alice:topsecret@custom.example/mcp"

    def fake_urlopen(request, timeout=None):
        raise urllib.error.URLError(
            f"failed POST {endpoint_url} with password topsecret"
        )

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError) as info:
        remote.call("misakanet_search", {"query": "x"}, endpoint_url=endpoint_url)

    message = str(info.value)
    assert "https://custom.example/mcp" in message
    assert "topsecret" not in message
    assert "alice" not in message
    assert "misakanet.org" not in message


def test_http_error_body_redacts_credentials(monkeypatch):
    endpoint_url = "https://alice:topsecret@custom.example/mcp"
    body = f"bad request for {endpoint_url}".encode()
    http_error = urllib.error.HTTPError(
        endpoint_url, 500, "server error", None, io.BytesIO(body)
    )

    def fake_urlopen(request, timeout=None):
        raise http_error

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError) as info:
        remote.call("misakanet_search", {"query": "x"}, endpoint_url=endpoint_url)

    message = str(info.value)
    assert "https://custom.example/mcp" in message
    assert "topsecret" not in message
    assert "alice" not in message
    assert "misakanet.org" not in message


def test_parse_failure_redacts_credentials_in_body(monkeypatch):
    endpoint_url = "https://alice:topsecret@custom.example/mcp"
    response = _StreamResponse(f"not json: echoed {endpoint_url}".encode())
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append(request)
        return response

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError) as info:
        remote.call("misakanet_search", {"query": "x"}, endpoint_url=endpoint_url)

    message = str(info.value)
    assert "https://custom.example/mcp" in message
    assert "topsecret" not in message
    assert "alice" not in message
    assert "misakanet.org" not in message
    assert len(calls) == 1


# ── Chinese trigger tokenization / matching ──────────────────────────────────

def test_chinese_intent_matches_chinese_trigger():
    result = pf.match_triggers(
        "强制推送覆盖主分支",
        triggers={"intents": ["强制推送"]},
    )
    assert result["score"] > 0
    assert "intents:强制推送" in result["matched"]


def test_chinese_tokenize_adds_bigrams_and_keeps_single_char():
    assert pf.tokenize("强制推送") == {"强制", "制推", "推送"}
    assert pf.tokenize("锁") == {"锁"}


def test_english_tokenize_is_unchanged():
    assert pf.tokenize("pip install --no-cache") == {"pip", "install", "--no-cache"}
