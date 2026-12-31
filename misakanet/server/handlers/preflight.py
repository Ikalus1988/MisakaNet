"""Preflight check handler for MisakaNet MCP server."""
from __future__ import annotations

from pathlib import Path

from .. import _config


def _hosted_preflight_error(exc: BaseException) -> dict:
    return {
        "error": f"hosted_endpoint_unavailable: {exc}",
        "code": "hosted_endpoint_unavailable",
        "hint": (
            "Clone the repository for offline/local preflight, check MISAKANET_ENDPOINT, "
            "or set MISAKANET_SERVER_LOCAL_ONLY=1 to see the local-only error"
        ),
        "voice": "failure-warning",
    }


def _remote_preflight(intent: str, context: str) -> dict:
    from misakanet import remote as remote_client

    try:
        payload = remote_client.call(
            "misakanet_preflight",
            {"intent": intent, "context": context},
            timeout=_config.remote_timeout(),
        )
    except remote_client.RemoteError as exc:
        return _hosted_preflight_error(exc)
    if not isinstance(payload, dict):
        return _hosted_preflight_error(
            RuntimeError("hosted endpoint returned a non-object payload")
        )
    return payload


def handle_preflight(args: dict) -> dict:
    """Check risk level before executing high-risk operations."""
    if not isinstance(args, dict):
        return {
            "error": "arguments must be an object",
            "voice": "failure-warning",
        }

    raw_intent = args.get("intent", "")
    if raw_intent is None or (isinstance(raw_intent, str) and not raw_intent.strip()):
        return {"error": "intent is required", "voice": "failure-warning"}
    if not isinstance(raw_intent, str):
        return {"error": "intent must be a string", "voice": "failure-warning"}

    raw_context = args.get("context", "")
    context = "" if raw_context is None else raw_context
    if not isinstance(context, str):
        return {"error": "context must be a string", "voice": "failure-warning"}

    preflight_check = None
    try:
        from scripts.mcp_preflight import preflight_check as _preflight_check
        preflight_check = _preflight_check
    except ImportError:
        pass

    def _snapshot_index() -> Path | None:
        root = _config.local_corpus_root()
        repo_root = Path(_config.REPO_ROOT).expanduser().resolve()
        if root == repo_root:
            return None
        index = root / "lessons.json"
        return index if index.is_file() else None

    if _config.local_only():
        if preflight_check is not None:
            snapshot_index = _snapshot_index()
            if snapshot_index is not None:
                return preflight_check(raw_intent, context, data_lessons=snapshot_index)
            return preflight_check(raw_intent, context)
        return {
            "error": (
                "Local preflight check unavailable: scripts/mcp_preflight.py is not "
                "installed and MISAKANET_SERVER_LOCAL_ONLY is set"
            ),
            "code": "local_preflight_unavailable",
            "voice": "failure-warning",
        }

    if _config.has_local_corpus() and preflight_check is not None:
        root = _config.local_corpus_root()
        repo_root = Path(_config.REPO_ROOT).expanduser().resolve()
        if root == repo_root:
            return preflight_check(raw_intent, context)
        snapshot_index = _snapshot_index()
        if snapshot_index is not None:
            return preflight_check(raw_intent, context, data_lessons=snapshot_index)

    return _remote_preflight(raw_intent, context)
