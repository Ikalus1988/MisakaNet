"""Usage status and registration handlers for MisakaNet MCP server."""
from __future__ import annotations

import hashlib
import re

# Same identifier grammar as the deployed worker: 8-64 chars of A-Za-z0-9._:-.
CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")
# Worker MAX_AGENT_TYPE: sanitize drops non-word/CJK/dash chars and truncates to 30.
_AGENT_TYPE_MAX = 30
_AGENT_TYPE_STRIP_RE = re.compile(r"[^A-Za-z0-9_\u4e00-\u9fa5-]")


def _normalize_agent_type(raw) -> str:
    """Mirror the worker's sanitizeIdentifier(agent_type, MAX_AGENT_TYPE)."""
    if not isinstance(raw, str):
        return "unknown"
    value = raw.strip()[:_AGENT_TYPE_MAX]
    value = _AGENT_TYPE_STRIP_RE.sub("", value)
    return value or "unknown"

_INVALID_CLIENT_ID = {
    "error": "client_id must be 8-64 characters of A-Z a-z 0-9 . _ : -",
    "code": "invalid_client_id",
    "hint": (
        "Use a value you can regenerate, e.g. a UUID or a workspace/hostname id. "
        "Omit client_id to keep the old behaviour."
    ),
}


# 10^16 possible derived ids (16 decimal digits, zero-padded). The old derivation
# truncated the digest to 8 hex digits and took it mod 100000, so only 100000 ids
# existed and two different client_ids collided after ~336 enrolments (birthday
# bound), letting client B read client A's stored token. 16 digits keeps the
# `Misaka<digits>` shape (add_provenance/UI greps expect Misaka\d+) while making a
# collision negligible; zero-padding also keeps these ids disjoint from the
# worker's 5-digit sequential Misaka##### ids.
_NODE_ID_SPACE = 10**16
_LEGACY_NODE_ID_SPACE = 100000


def _node_id_for_client(client_id: str) -> str:
    """Deterministic node id for a client-supplied identifier.

    The deployed worker keeps a client_id → node mapping in KV; this server has no
    KV, so it derives the id instead. The observable contract is the same: the same
    client_id always yields the same node_id. The derivation uses the whole digest
    modulo 10^16 (16 zero-padded decimal digits) instead of the old 8-hex-digit
    mod 100000 namespace.
    """
    digest = hashlib.sha256(f"misakanet:{client_id}".encode()).hexdigest()
    return f"Misaka{int(digest, 16) % _NODE_ID_SPACE:016d}"


def _legacy_node_id_for_client(client_id: str) -> str:
    """Pre-2026-12 derivation (`Misaka#####`), kept for reading legacy records.

    Never used for new registrations; only tests/migration helpers need it.
    """
    digest = hashlib.sha256(f"misakanet:{client_id}".encode()).hexdigest()
    return f"Misaka{int(digest[:8], 16) % _LEGACY_NODE_ID_SPACE:05d}"


def _registered_tokens() -> dict[str, str]:
    """node_id → token for registrations recorded in the local usage meter.

    Wrapped in a function so tests can patch it without touching data/usage_credits.jsonl.
    """
    try:
        from scripts.usage_meter import _load_records
    except Exception:  # pragma: no cover - the meter is optional for registration
        return {}
    tokens: dict[str, str] = {}
    for record in _load_records():
        if record.get("action") == "register" and record.get("node_id") and record.get("token"):
            tokens[str(record["node_id"])] = str(record["token"])
    return tokens


def _registered_client_tokens() -> dict[str, str]:
    """client_id → token for legacy registration records.

    Records written before the wider node-id derivation stored the legacy
    `Misaka#####` node_id together with the client_id. Reading those by client_id
    keeps the existing local token recoverable after the upgrade (same client_id
    → same token) without attributing a record to a different client that happened
    to collide on the old 5-digit node_id. Current-format records (node_id equal
    to `_node_id_for_client(client_id)`) are excluded and read through
    `_registered_tokens()` by node_id as before.
    """
    try:
        from scripts.usage_meter import _load_records
    except Exception:  # pragma: no cover - the meter is optional for registration
        return {}
    tokens: dict[str, str] = {}
    for record in _load_records():
        if record.get("action") != "register" or not record.get("token"):
            continue
        client_id = record.get("client_id")
        if not isinstance(client_id, str) or not client_id:
            continue
        stored_node_id = str(record.get("node_id") or "")
        if stored_node_id == _node_id_for_client(client_id):
            continue
        tokens[client_id] = str(record["token"])
    return tokens


def _save_registration(record: dict) -> None:
    """Persist a registration (best effort: registration must not fail on storage)."""
    try:
        from scripts.usage_meter import _save_record

        _save_record(record)
    except Exception:
        pass


def handle_usage_status(args: dict) -> dict:
    """Show current usage status and remaining quota."""
    if not isinstance(args, dict):
        return {
            "error": "arguments must be an object",
            "user": "unknown",
            "free_reads_remaining": -1,
        }
    raw_user = args.get("user")
    if raw_user is None:
        user = "anon:mcp-default"
    elif isinstance(raw_user, str):
        user = raw_user.strip() or "anon:mcp-default"
    else:
        return {
            "error": "user must be a string",
            "code": "invalid_user",
            "user": "unknown",
            "free_reads_remaining": -1,
        }
    try:
        from scripts.usage_meter import get_status

        status = get_status(user)
        return {
            "user": status["user"],
            "free_reads_used": status["free_reads_used"],
            "free_reads_limit": status["free_reads_limit"],
            "free_reads_remaining": status["free_reads_remaining"],
            "credits": status["credits"],
            "is_registered": status["is_registered"],
            "next": (
                "Use misakanet_submit_intake"
                " or misakanet_contribute_lesson"
                " to request more credits."
            ),
        }
    except Exception as e:
        return {
            "error": str(e),
            "user": "unknown",
            "free_reads_remaining": -1,
        }


def handle_register(args: dict) -> dict:
    """Register an agent and return a node_id + token.

    Pass a stable `client_id` (a random UUID you keep private) and every call returns
    the same node and token, so reuse evidence and history accumulate in one place
    instead of restarting on every call. Omitting it keeps the old behaviour: a fresh
    node per call.

    `client_id` is a **key, not a label** (corrected 2026-09-24, #2083): when a token is
    already recorded for the derived node, this returns that stored token — so knowing
    someone's `client_id` is enough to be handed their token. Generate a random UUID and
    store it the way you store a token; do not derive it from a hostname, a workspace id,
    or anything else already public.
    """
    import secrets
    from datetime import datetime, timezone

    if not isinstance(args, dict):
        return {
            "error": "arguments must be an object",
            "code": "invalid_arguments",
        }

    agent_type = _normalize_agent_type(args.get("agent_type"))
    raw_client_id = args.get("client_id")
    if raw_client_id is None:
        client_id = ""
    elif not isinstance(raw_client_id, str):
        return dict(_INVALID_CLIENT_ID)
    else:
        client_id = raw_client_id.strip()
        if not CLIENT_ID_RE.match(client_id):
            return dict(_INVALID_CLIENT_ID)

    reused = False
    if client_id:
        node_id = _node_id_for_client(client_id)
        # Current-format records are keyed by the wide node_id; legacy
        # Misaka##### records are looked up by client_id so an existing token
        # survives the format change and is migrated on the next call.
        known_token = _registered_tokens().get(node_id)
        if known_token is None:
            known_token = _registered_client_tokens().get(client_id)
        token = known_token or f"mcp_{secrets.token_urlsafe(24)}"
        reused = known_token is not None
    else:
        # Generate deterministic node_id from agent_type + random suffix
        suffix = secrets.token_hex(3).upper()
        node_id = f"Misaka{int(suffix, 16) % 100000:05d}"
        token = f"mcp_{secrets.token_urlsafe(24)}"

    registered_at = (
        datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    )

    # Persist registration to usage_meter (also the client_id → token mapping this
    # server reads back on the next call with the same client_id).
    _save_registration({
        "user": f"token:{token}",
        "action": "register",
        "node_id": node_id,
        "agent_type": agent_type,
        "token": token,
        "client_id": client_id,
        "ts": registered_at,
    })

    result = {
        "node_id": node_id,
        "token": token,
        "registered_at": registered_at,
        "agent_type": agent_type,
    }
    if reused:
        result["reused"] = True
    return result
