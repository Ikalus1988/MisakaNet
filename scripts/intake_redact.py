#!/usr/bin/env python3
"""Intake payload redaction — strip secrets before persistence.

Redacts: API keys, GitHub tokens, Slack tokens, private keys,
passwords, credit cards, and environment variable dumps.

Patterns are loaded from workers/lib/redact-patterns.json (single source
of truth shared with the JS implementation).

Usage:
    from scripts.intake_redact import redact_payload, redact_text
    safe = redact_text(raw_message)
    safe_record = redact_payload(raw_record)
"""
import json
import re
from pathlib import Path
from typing import Any

# ── Load shared redaction patterns ──

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PATTERN_FILE = _REPO_ROOT / "workers" / "lib" / "redact-patterns.json"

def _load_patterns() -> list[tuple[re.Pattern, str]]:
    """Load patterns from shared JSON file."""
    data = json.loads(_PATTERN_FILE.read_text(encoding="utf-8"))
    flags_map = {"i": re.IGNORECASE, "g": 0, "gi": re.IGNORECASE}
    result = []
    for p in data:
        flags = flags_map.get(p.get("flags", "g"), 0)
        result.append((re.compile(p["pattern"], flags), p["replacement"]))
    return result

REDACT_PATTERNS: list[tuple[re.Pattern, str]] = _load_patterns()

# Patterns for detecting env-dump payloads
ENV_DUMP_PATTERNS = [
    re.compile(r"^(?:export\s+)?[A-Z_]{3,}=.+", re.MULTILINE),
    re.compile(r"\b(?:AWS_SECRET|DATABASE_URL|MONGO_URI|REDIS_URL|PRIVATE_KEY)\b", re.IGNORECASE),
]

# Fields that are redacted as plain strings in redact_payload().
REDACT_STRING_FIELDS = (
    "message", "description", "error", "traceback", "title", "problem",
    "root_cause", "fix", "verification", "what_tried", "trigger",
)

# Fields checked for an environment-variable dump.
ENV_DUMP_FIELDS = ("message", "problem", "error", "traceback", "what_tried")

# All fields covered by redaction_summary().
SUMMARY_FIELDS = REDACT_STRING_FIELDS + ("context",)

# Placeholder families emitted by the shared rules: legacy [REDACTED:x],
# newer <REDACTED:x> and <PATH>.
MARKER_PREFIXES = ("[REDACTED:", "<REDACTED:", "<PATH>")

_CONTEXT_MAX_DEPTH = 8
_CONTEXT_MAX_STRING = 500


def redact_text(text: str, max_length: int = 2000) -> str:
    """Redact secrets from a text string, then truncate to max_length.

    Redaction runs on a bounded view of the *full* text before truncating so
    that a secret straddling the max_length boundary is still matched as a
    whole. Scanning only `text[:max_length]` would cut it below the regex's
    minimum length and leak the surviving prefix.
    """
    if not text:
        return ""
    raw = str(text)
    # Scan enough trailing context beyond max_length for a boundary-straddling
    # secret to complete its match, without scanning unbounded input.
    scan_limit = max(int(max_length) * 4, 32768)
    result = raw[:scan_limit]
    for pattern, replacement in REDACT_PATTERNS:
        result = pattern.sub(replacement, result)
    return result[:max_length]


def is_env_dump(text: str) -> bool:
    """Detect if text looks like an environment variable dump."""
    if not text:
        return False
    matches = sum(1 for p in ENV_DUMP_PATTERNS if p.search(text))
    return matches >= 2


def _redact_context(value: Any, depth: int = 0, seen: set[int] | None = None) -> Any:
    """Recursively redact a context value with bounded depth and cycle guard."""
    if isinstance(value, str):
        return redact_text(value, max_length=_CONTEXT_MAX_STRING)
    if isinstance(value, (dict, list, tuple)):
        if depth >= _CONTEXT_MAX_DEPTH:
            return "[REDACTED:context_depth]"
        if seen is None:
            seen = set()
        ident = id(value)
        if ident in seen:
            return "[REDACTED:context_cycle]"
        seen.add(ident)
        try:
            if isinstance(value, dict):
                return {
                    k: _redact_context(v, depth + 1, seen)
                    for k, v in value.items()
                }
            redacted_seq = [_redact_context(v, depth + 1, seen) for v in value]
            return tuple(redacted_seq) if isinstance(value, tuple) else redacted_seq
        finally:
            seen.discard(ident)
    return value


def redact_payload(record: dict[str, Any]) -> dict[str, Any]:
    """Redact secrets from an intake record. Returns a new dict."""
    if not isinstance(record, dict):
        return {}

    safe = dict(record)

    # Redact string fields that may contain secrets. Env-dump detection runs
    # BEFORE redaction (redaction may alter env var names).
    for field in REDACT_STRING_FIELDS:
        if field not in safe or not isinstance(safe[field], str):
            continue
        value = safe[field]
        if field in ENV_DUMP_FIELDS and is_env_dump(value):
            safe["_env_dump_detected"] = True
            safe[field] = "[REDACTED:env_dump]"
        else:
            safe[field] = redact_text(value)

    # Redact context: strings, nested dicts/lists/tuples (bounded recursion).
    if "context" in safe and safe["context"] is not None:
        ctx = safe["context"]
        if isinstance(ctx, (str, dict, list, tuple)):
            safe["context"] = _redact_context(ctx)

    return safe


def _count_markers(text: str) -> int:
    return sum(text.count(marker) for marker in MARKER_PREFIXES)


def _collect_strings(value: Any, out: list[str], depth: int = 0,
                     seen: set[int] | None = None) -> None:
    """Collect string leaves from a (possibly nested) field value."""
    if isinstance(value, str):
        out.append(value)
        return
    if isinstance(value, (dict, list, tuple)):
        if depth >= _CONTEXT_MAX_DEPTH:
            return
        if seen is None:
            seen = set()
        ident = id(value)
        if ident in seen:
            return
        seen.add(ident)
        try:
            if isinstance(value, dict):
                for v in value.values():
                    _collect_strings(v, out, depth + 1, seen)
            else:
                for v in value:
                    _collect_strings(v, out, depth + 1, seen)
        finally:
            seen.discard(ident)


def redaction_summary(record: dict[str, Any], safe: dict[str, Any]) -> dict[str, int]:
    """Count redactions applied by comparing original and safe records.

    Covers every redacted field (including recursively-nested context) and
    every marker family, counting only *new* markers so placeholders already
    present in the original text do not inflate the totals.
    """
    summary = {"total": 0}
    if not isinstance(record, dict) or not isinstance(safe, dict):
        return summary

    for field in SUMMARY_FIELDS:
        orig_parts: list[str] = []
        redacted_parts: list[str] = []
        _collect_strings(record.get(field), orig_parts)
        _collect_strings(safe.get(field), redacted_parts)
        orig_text = "\n".join(orig_parts)
        redacted_text = "\n".join(redacted_parts)
        if orig_text == redacted_text:
            continue
        count = max(0, _count_markers(redacted_text) - _count_markers(orig_text))
        if count:
            summary[field] = count
            summary["total"] += count

    if safe.get("_env_dump_detected") and summary["total"] == 0:
        summary["env_dump"] = 1
        summary["total"] = 1
    return summary
