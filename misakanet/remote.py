"""Remote access to the MisakaNet endpoint — the path an *installed* package can use.

The in-package search engine (`misakanet/search/engine.py`) reads `lessons/` relative to a repo
checkout, so a wheel cannot search offline (there is no corpus in it). That is why the `misakanet` CLI
is remote-first: `pip install misakanet` + `misakanet "<error text>"` should work on a machine that has
never cloned anything (2026-09-18 review, 意见 1; #1821).

No third-party packages on purpose, like the rest of the core: `urllib.request` from the standard library.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from .mcp_reply import McpReplyUnreadable, McpRpcError, parse_mcp_reply

DEFAULT_ENDPOINT = "https://misakanet.org/mcp"
PROTOCOL_VERSION = "2025-06-18"
MAX_REMOTE_REPLY_BYTES = 4 * 1024 * 1024
# Anthropic's clients (and ours) send `Origin`; the endpoint only rejects a *wrong* value, but sending
# the documented one keeps this client identical to every example in the docs and to the installer.
ORIGIN = "https://misakanet.org"


class RemoteError(RuntimeError):
    """A remote call could not be completed. Carries the endpoint's own words when there were any."""


_DEFAULT_URLOPEN = urllib.request.urlopen


class _RedirectBlocked(RuntimeError):
    """A 3xx response was refused before any Location target could be contacted."""

    def __init__(self, code: int):
        self.code = code
        super().__init__(f"HTTP {code}")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject every 3xx; never follow Location or replay headers to another host."""

    def _refuse(self, req, fp, code, msg, headers):
        try:
            fp.close()
        except Exception:
            pass
        raise _RedirectBlocked(code)

    http_error_300 = _refuse
    http_error_301 = _refuse
    http_error_302 = _refuse
    http_error_303 = _refuse
    http_error_304 = _refuse
    http_error_305 = _refuse
    http_error_306 = _refuse
    http_error_307 = _refuse
    http_error_308 = _refuse

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._refuse(req, fp, code, msg, headers)


def _open_no_redirect(request: urllib.request.Request, timeout: float):
    """Use the hardened opener on the production path; preserve urlopen mocks/tests.

    `tests/test_cli_remote.py` monkeypatches `remote.urllib.request.urlopen`; in that case the
    patched callable is the subject under test. Otherwise the real path must refuse redirects.
    """
    if urllib.request.urlopen is not _DEFAULT_URLOPEN:
        return urllib.request.urlopen(request, timeout=timeout)
    return urllib.request.build_opener(_NoRedirectHandler).open(request, timeout=timeout)


def endpoint() -> str:
    return (os.environ.get("MISAKANET_ENDPOINT") or DEFAULT_ENDPOINT).strip()


def _sanitize_url(url: str) -> str:
    """Strip userinfo from a URL before it can appear in an error message."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return "<invalid endpoint>"
    netloc = parts.netloc
    if "@" in netloc:
        netloc = netloc.rsplit("@", 1)[1]
    return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _redact_text(text: str, raw_url: str, display_url: str) -> str:
    """Remove URL credentials and avoid attributing a custom endpoint to the default host."""
    text = str(text)
    if raw_url and raw_url != display_url:
        text = text.replace(raw_url, display_url)
    try:
        parts = urllib.parse.urlsplit(raw_url)
    except ValueError:
        parts = None
    if parts is not None and "@" in parts.netloc:
        userinfo = parts.netloc.rsplit("@", 1)[0]
        if userinfo:
            text = text.replace(userinfo + "@", "")
            text = text.replace(userinfo, "")
        try:
            username = parts.username
            password = parts.password
        except ValueError:
            username = password = None
        for secret in (password, username):
            if secret:
                text = text.replace(secret, "***")
                decoded = urllib.parse.unquote(secret)
                if decoded and decoded != secret:
                    text = text.replace(decoded, "***")
    if display_url and display_url != DEFAULT_ENDPOINT:
        text = text.replace(DEFAULT_ENDPOINT, display_url)
        default_host = "misakanet.org"
        if default_host not in display_url:
            text = text.replace(default_host, urllib.parse.urlsplit(display_url).netloc)
    return text


def _redact_exception(exc: BaseException, raw_url: str, display_url: str) -> str:
    return _redact_text(str(exc), raw_url, display_url)


def _read_bounded(response, display_url: str, limit: int = MAX_REMOTE_REPLY_BYTES) -> bytes:
    """Read at most `limit` bytes; read one extra byte to detect an oversized reply."""
    try:
        data = response.read(limit + 1)
    except TypeError:
        # Compatible with minimal test doubles whose read() takes no size argument.
        data = response.read()
    if isinstance(data, str):
        data = data.encode("utf-8")
    if len(data) > limit:
        raise RemoteError(f"{display_url} reply exceeded {limit} bytes")
    return data


def call(tool: str, arguments: dict, *, token: str = "", timeout: float = 30.0,
         client_id: str = "", endpoint_url: str = "") -> dict:
    """One `tools/call`, returning the server's structured payload.

    `token` goes in the `Authorization` header only — never in the body (the endpoint deprecated
    `args.token`, and a token in a payload ends up in logs). `client_id`, when the user set one, is
    passed through as the stable key the endpoint documents (`AGENTS.md` §3.3): presenting it returns
    that node's token, so it is a **credential** (generate a random UUID, keep it private) — and
    without it the service has no way to keep one client's history together.
    """
    args = dict(arguments)
    if client_id:
        args.setdefault("client_id", client_id)
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": tool, "arguments": args},
    }).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "MCP-Protocol-Version": PROTOCOL_VERSION,
        "Origin": ORIGIN,
        # Self-declared and optional: the endpoint records it as a hint, never as proof of identity.
        "User-Agent": f"misakanet-cli/{os.environ.get('MISAKANET_CLI_VERSION', 'dev')}",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    target_url = (endpoint_url or endpoint()).strip()
    try:
        parsed = urllib.parse.urlsplit(target_url)
    except ValueError as exc:
        raise RemoteError(f"invalid endpoint URL: {exc}") from exc
    display_url = _sanitize_url(target_url)
    if parsed.scheme.lower() not in ("http", "https"):
        raise RemoteError(f"refusing non-HTTP(S) endpoint: {display_url}")
    try:
        has_hostname = bool(parsed.hostname)
    except ValueError:
        has_hostname = False
    if not has_hostname:
        raise RemoteError(f"refusing endpoint without hostname: {display_url}")
    request = urllib.request.Request(target_url, data=body, headers=headers, method="POST")
    try:
        with _open_no_redirect(request, timeout) as response:
            raw = _read_bounded(response, display_url)
            status = getattr(response, "status", None)
    except _RedirectBlocked as exc:
        raise RemoteError(
            f"{display_url} refused redirect (HTTP {exc.code})"
        ) from exc
    except urllib.error.HTTPError as exc:                       # 4xx/5xx with a body worth reading
        if 300 <= exc.code < 400:
            try:
                exc.close()
            except Exception:
                pass
            raise RemoteError(
                f"{display_url} refused redirect (HTTP {exc.code})"
            ) from exc
        detail = ""
        try:
            body_bytes = _read_bounded(exc, display_url)
            decoded_body = body_bytes.decode("utf-8", "replace")
            detail = _redact_text(decoded_body, target_url, display_url)[:300]
        except RemoteError:
            raise
        except Exception:
            pass
        raise RemoteError(f"{display_url} answered HTTP {exc.code}{(' — ' + detail) if detail else ''}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = _redact_exception(exc, target_url, display_url)
        raise RemoteError(f"{display_url} unreachable ({reason})") from exc

    # One decoder for both frames (#3548). `Accept` here is JSON-only, but a caller may override it
    # and get SSE; decoding is not something each call site should re-derive.
    try:
        return parse_mcp_reply(raw, status=status, endpoint=display_url)
    except (McpReplyUnreadable, McpRpcError) as exc:
        raise RemoteError(_redact_exception(exc, target_url, display_url)) from exc


def search(query: str, *, top: int = 5, token: str = "", client_id: str = "",
           endpoint_url: str = "") -> dict:
    """Search lessons by error text. Raises `RemoteError` — callers decide how to say so."""
    return call("misakanet_search", {"query": query, "top": top},
                token=token, client_id=client_id, endpoint_url=endpoint_url)
