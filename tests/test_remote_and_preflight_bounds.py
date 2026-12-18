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


def _clear_proxy_env(monkeypatch):
    for key in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY",
                "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")


@contextlib.contextmanager
def _http_server(handler_cls):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@contextlib.contextmanager
def _redirect_server(status: int, location: str):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.server.requests += 1
            self.server.authorizations.append(self.headers.get("Authorization"))
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length:
                self.rfile.read(length)
            self.send_response(status)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    with _http_server(Handler) as server:
        server.requests = 0
        server.authorizations = []
        host, port = server.server_address
        yield f"http://{host}:{port}/mcp", server


@contextlib.contextmanager
def _hit_counter_server():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.server.requests += 1
            self.server.headers_seen.append(dict(self.headers))
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length:
                self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            body = json.dumps(_ok_payload()).encode()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with _http_server(Handler) as server:
        server.requests = 0
        server.headers_seen = []
        host, port = server.server_address
        yield f"http://{host}:{port}/pwn", server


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


def test_endpoint_without_hostname_is_rejected_before_urlopen(monkeypatch):
    calls = []

    def fake_urlopen(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("urlopen must not be called for a hostname-less endpoint")

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError):
        remote.call("misakanet_search", {"query": "x"}, endpoint_url="https:///mcp")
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


# ── redirects are refused without following or replaying credentials ────────

@pytest.mark.parametrize("status", [300, 301, 302, 303, 304, 305, 306, 307, 308])
def test_3xx_redirect_is_refused_without_following(monkeypatch, status):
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
    with _redirect_server(status, "http://example.com/pwn") as (endpoint_url, server):
        with pytest.raises(remote.RemoteError) as info:
            remote.call(
                "misakanet_search", {"query": "x"},
                token="mcp_redirect_test_token", endpoint_url=endpoint_url,
            )
        assert server.requests == 1
        assert server.authorizations == ["Bearer mcp_redirect_test_token"]

    message = str(info.value)
    assert f"HTTP {status}" in message
    assert endpoint_url in message
    assert "misakanet.org" not in message
    assert "mcp_redirect_test_token" not in message
    assert connect_hosts == ["127.0.0.1"]


def test_302_redirect_does_not_contact_location_target_or_forward_auth(monkeypatch):
    _clear_proxy_env(monkeypatch)
    with _hit_counter_server() as (target_url, target):
        with _redirect_server(302, target_url) as (endpoint_url, redirector):
            with pytest.raises(remote.RemoteError) as info:
                remote.call(
                    "misakanet_search", {"query": "x"},
                    token="mcp_redirect_test_token", endpoint_url=endpoint_url,
                )
            assert redirector.requests == 1
            assert target.requests == 0
            assert target.headers_seen == []
    message = str(info.value)
    assert "HTTP 302" in message
    assert endpoint_url in message
    assert "mcp_redirect_test_token" not in message


def test_302_redirect_to_ftp_is_refused_without_following(monkeypatch):
    _clear_proxy_env(monkeypatch)
    with _redirect_server(302, "ftp://127.0.0.1:1/pwn") as (endpoint_url, server):
        with pytest.raises(remote.RemoteError) as info:
            remote.call(
                "misakanet_search", {"query": "x"},
                token="mcp_redirect_test_token", endpoint_url=endpoint_url,
            )
        assert server.requests == 1
    assert "HTTP 302" in str(info.value)


def test_http_redirect_error_is_rejected_without_reading_body(monkeypatch):
    read_called = []
    closed = []

    class _ExplodingBody:
        def read(self, *args):
            read_called.append(args)
            raise AssertionError("redirect body must not be read")

        def close(self):
            closed.append(True)

    http_error = urllib.error.HTTPError(
        "https://alice:topsecret@custom.example/mcp", 307, "Temporary Redirect",
        {"Location": "http://example.com/pwn"}, _ExplodingBody(),
    )

    def fake_urlopen(request, timeout=None):
        raise http_error

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError) as info:
        remote.call(
            "misakanet_search", {"query": "x"},
            token="mcp_redirect_test_token",
            endpoint_url="https://alice:topsecret@custom.example/mcp",
        )
    message = str(info.value)
    assert "HTTP 307" in message
    assert "https://custom.example/mcp" in message
    assert "alice" not in message and "topsecret" not in message
    assert "misakanet.org" not in message
    assert read_called == []
    assert closed == [True]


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


def test_network_error_redacts_credentials_echoed_in_reason(monkeypatch):
    endpoint_url = "https://alice:topsecret@custom.example/mcp"

    def fake_urlopen(request, timeout=None):
        raise urllib.error.URLError(
            f"failed POST {endpoint_url} as alice:topsecret@ "
            f"(password topsecret, default https://misakanet.org/mcp)"
        )

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError) as info:
        remote.call("misakanet_search", {"query": "x"}, endpoint_url=endpoint_url)

    message = str(info.value)
    assert "https://custom.example/mcp" in message
    assert "topsecret" not in message
    assert "alice" not in message
    assert "misakanet.org" not in message


def test_http_error_body_redacts_credentials_and_default_endpoint(monkeypatch):
    endpoint_url = "https://alice:topsecret@custom.example/mcp"
    body = (
        f"bad request for {endpoint_url}; user alice:topsecret@ "
        f"password topsecret; upstream https://misakanet.org/mcp"
    ).encode()
    http_error = urllib.error.HTTPError(
        endpoint_url, 502, "Bad Gateway", None, io.BytesIO(body)
    )

    def fake_urlopen(request, timeout=None):
        raise http_error

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError) as info:
        remote.call("misakanet_search", {"query": "x"}, endpoint_url=endpoint_url)

    message = str(info.value)
    assert "HTTP 502" in message
    assert "https://custom.example/mcp" in message
    assert "topsecret" not in message
    assert "alice" not in message
    assert "misakanet.org" not in message


@pytest.mark.parametrize("body", [
    b"not json for https://alice:topsecret@custom.example/mcp alice:topsecret@ "
    b"https://misakanet.org/mcp",
    json.dumps({"jsonrpc": "2.0", "id": 1, "error": {
        "code": -32000,
        "message": "denied https://alice:topsecret@custom.example/mcp "
                   "alice:topsecret@ https://misakanet.org/mcp",
    }}).encode(),
])
def test_parse_failures_redact_credentials_and_default_endpoint(monkeypatch, body):
    endpoint_url = "https://alice:topsecret@custom.example/mcp"
    response = _StreamResponse(body)

    def fake_urlopen(request, timeout=None):
        return response

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(remote.RemoteError) as info:
        remote.call("misakanet_search", {"query": "x"}, endpoint_url=endpoint_url)

    message = str(info.value)
    assert "https://custom.example/mcp" in message
    assert "topsecret" not in message
    assert "alice" not in message
    assert "misakanet.org" not in message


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
