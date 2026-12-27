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


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse redirects instead of following them (scheme leaps, Authorization replay)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)


def endpoint() -> str:
    return (os.environ.get("MISAKANET_ENDPOINT") or DEFAULT_ENDPOINT).strip()


def _cli_version() -> str:
    """Version this CLI reports in `User-Agent` and `X-MisakaNet-Version`.

    Resolution order: the `MISAKANET_CLI_VERSION` override (for local builds and tests), the
    installed distribution's metadata (`importlib.metadata.version("misakanet")`, which is what a
    `pip install` exposes), then an optional `misakanet.__version__` attribute for source-run
    packages, and finally `"dev"` when none of those exists. The previous implementation read only
    the environment variable, which nothing set, so every pip-installed CLI identified itself as
    `misakanet-cli/dev` and the worker's client-version dimension was always empty.
    """
    override = os.environ.get("MISAKANET_CLI_VERSION", "").strip()
    if override:
        return override
    try:
        from importlib.metadata import version

        installed = version("misakanet")
        if installed:
            return installed
    except Exception:
        pass
    try:
        import misakanet

        package_version = getattr(misakanet, "__version__", "")
        if package_version:
            return str(package_version)
    except Exception:
        pass
    return "dev"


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
        if parts.password:
            text = text.replace(parts.password, "***")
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
    cli_version = _cli_version()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "MCP-Protocol-Version": PROTOCOL_VERSION,
        "Origin": ORIGIN,
        # Self-declared and optional: the endpoint records them as hints, never as proof of identity.
        # `X-MisakaNet-Agent` / `X-MisakaNet-Version` are the names the worker already parses into
        # `agent` / `client_version`; `User-Agent` stays versioned for callers that only inspect UA.
        "User-Agent": f"misakanet-cli/{cli_version}",
        "X-MisakaNet-Agent": "misakanet-cli",
        "X-MisakaNet-Version": cli_version,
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
        if urllib.request.urlopen is _DEFAULT_URLOPEN:
            response_context = urllib.request.build_opener(_NoRedirectHandler).open(
                request, timeout=timeout
            )
        else:
            response_context = urllib.request.urlopen(request, timeout=timeout)
        with response_context as response:
            raw = _read_bounded(response, display_url)
            status = getattr(response, "status", None)
    except urllib.error.HTTPError as exc:                       # 4xx/5xx with a body worth reading
        detail = ""
        try:
            body_bytes = _read_bounded(exc, display_url)
            detail = body_bytes.decode("utf-8", "replace")[:300]
        except RemoteError:
            raise
        except Exception:
            pass
        detail = _redact_text(detail, target_url, display_url)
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


def search(query: str, *, top: int = 5, domain: str | None = None,
           detail: str | None = None, kind: str | None = None,
           token: str = "", client_id: str = "", endpoint_url: str = "",
           timeout: float = 30.0) -> dict:
    """Search lessons by error text. Raises `RemoteError` — callers decide how to say so."""
    arguments: dict = {"query": query, "top": top}
    for key, value in (("domain", domain), ("detail", detail), ("kind", kind)):
        if value is not None and value != "":
            arguments[key] = value
    return call("misakanet_search", arguments,
                token=token, client_id=client_id, endpoint_url=endpoint_url, timeout=timeout)


def _looks_like_lesson_path(reference: str) -> bool:
    """The endpoint takes either `id` or `path`; classify a bare reference the same way twice."""
    return reference.startswith("lessons/") or "/" in reference or reference.endswith(".md")


def get_lesson(reference: str = "", *, id: str | None = None, path: str | None = None,
               token: str = "", client_id: str = "", endpoint_url: str = "",
               timeout: float = 30.0) -> dict:
    """Fetch one lesson's full body via `misakanet_get_lesson`.

    Pass an explicit `id=` or `path=` (not both), or a positional `reference` which is sent as
    `path` when it looks like a path (`lessons/…`, contains `/`, or ends in `.md`) and as `id`
    otherwise. Raises `RemoteError` for transport errors; structured payloads (including errors)
    come back untouched for the caller to read.
    """
    if id is not None and path is not None:
        raise ValueError("give either id or path, not both")
    if id is not None or path is not None:
        if reference:
            raise ValueError("give a reference or id=/path=, not both")
        arguments = {"id": id} if id is not None else {"path": path}
    else:
        if not reference:
            raise ValueError("a lesson id or path is required")
        key = "path" if _looks_like_lesson_path(reference) else "id"
        arguments = {key: reference}
    return call("misakanet_get_lesson", arguments,
                token=token, client_id=client_id, endpoint_url=endpoint_url, timeout=timeout)
