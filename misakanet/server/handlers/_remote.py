"""Shared helpers for stdio handlers that proxy the hosted MCP endpoint.

The local stdio server is a thin protocol adapter: it validates argument types,
forwards to https://misakanet.org/mcp (via ``misakanet.remote``) and passes the
hosted payload back. It keeps no local corpus, queue, token store or usage
meter, and it never silently falls back to local data.
"""
from __future__ import annotations

import os

from misakanet import remote as remote_client

LOCAL_ONLY_ENV = "MISAKANET_SERVER_LOCAL_ONLY"
_TRUTHY = {"1", "true", "yes", "on"}


def local_only() -> bool:
    """True when the operator forced the hosted endpoint off."""
    return (os.environ.get(LOCAL_ONLY_ENV) or "").strip().lower() in _TRUTHY


def env_token() -> str:
    """Bearer token the caller keeps in the environment (never persisted locally)."""
    return (os.environ.get("MISAKANET_TOKEN") or "").strip()


def env_client_id() -> str:
    """Stable client_id the caller keeps in the environment, if any."""
    return (os.environ.get("MISAKANET_CLIENT_ID") or "").strip()


def local_only_response(tool: str) -> dict:
    return {
        "error": "hosted endpoint is disabled because MISAKANET_SERVER_LOCAL_ONLY is set",
        "code": "local_only",
        "tool": tool,
        "side_effect": "none",
        "hint": (
            "This stdio server has no local corpus or fallback. Unset "
            "MISAKANET_SERVER_LOCAL_ONLY to use https://misakanet.org/mcp."
        ),
    }


def invalid_arguments(message: str, *, tool: str) -> dict:
    return {
        "error": message,
        "code": "invalid_arguments",
        "tool": tool,
        "side_effect": "none",
    }


def hosted_unavailable(tool: str, exc: BaseException, *, side_effect: str = "none",
                       hint: str | None = None) -> dict:
    detail = str(exc) or type(exc).__name__
    return {
        "error": f"hosted endpoint unavailable: {detail}",
        "code": "hosted_endpoint_unavailable",
        "tool": tool,
        "detail": f"{type(exc).__name__}: {detail}",
        "side_effect": side_effect,
        "hint": hint or (
            "Retry when the network is available. No local fallback is performed."
        ),
    }


def unexpected_reply(tool: str, *, side_effect: str = "none") -> dict:
    return {
        "error": "hosted endpoint answered with something that is not a tool payload",
        "code": "unexpected_reply",
        "tool": tool,
        "side_effect": side_effect,
        "hint": "Retry when the network is available.",
    }


def call_hosted(tool: str, arguments: dict, *, timeout: float = 30.0,
                token: str | None = None, client_id: str | None = None) -> dict:
    """Call the hosted MCP tool; raises on transport/protocol failure."""
    kwargs: dict = {"timeout": timeout}
    tok = env_token() if token is None else token
    if tok:
        kwargs["token"] = tok
    if client_id is None:
        client_id = env_client_id()
    if client_id:
        kwargs["client_id"] = client_id
    return remote_client.call(tool, arguments, **kwargs)
