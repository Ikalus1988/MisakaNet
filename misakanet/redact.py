"""Shared secret redaction for CLI/watcher drafts and logs.

Used by `misakanet/watcher.py` and `misakanet/cli/harvest.py`. Prefers the repository's
single redaction engine (`scripts.intake_redact`, loaded from `workers/lib/redact-patterns.json`)
and falls back to the built-in patterns when `scripts/` is absent — as it is in the wheel.

The fallback mirrors the shared engine's core secret families; it cannot load the JSON file
because `workers/` is not shipped in the wheel either.
"""
from __future__ import annotations

import re

_FALLBACK_PATTERNS: list[tuple[re.Pattern, str]] = [
    (
        re.compile(
            r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]*?"
            r"-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
            re.IGNORECASE,
        ),
        "[REDACTED:private_key]",
    ),
    (
        re.compile(r"(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9]{10,}"),
        "[REDACTED:github_token]",
    ),
    (
        re.compile(r"(?:AKIA|ABIA|ACCA|ASIA)[A-Z0-9]{16}"),
        "[REDACTED:aws_key]",
    ),
    (
        re.compile(r"(?:sk|pk|rk|ak)[_-][a-zA-Z0-9]{8,}"),
        "[REDACTED:api_key]",
    ),
    (
        re.compile(r"(?:Bearer|Authorization)\s+[a-zA-Z0-9\-._~+/]+=*", re.IGNORECASE),
        "[REDACTED:bearer_token]",
    ),
    (
        re.compile(r"://[^:@/\s]+:[^@/\s]+@"),
        "://[REDACTED:url_credential]@",
    ),
    (
        re.compile(
            r"\b(?:password|passwd|secret|token|api[_-]?key|apikey)\s*[:=]\s*\S+",
            re.IGNORECASE,
        ),
        "[REDACTED:credential]",
    ),
    (
        re.compile(r"(?<![A-Za-z0-9_:/~.\-])(?:file://)?/(?:(?:home|root|var|opt|etc|usr|tmp|mnt|srv|data|private|workspace|app|code|project|[Uu][Ss][Ee][Rr][Ss]|[Vv][Oo][Ll][Uu][Mm][Ee][Ss])(?:/[^\s/\\'\"<>,;:!?()\[\]{}]+)+|(?:[^\s/\\'\"<>,;:!?()\[\]{}]+/)*[^\s/\\'\"<>,;:!?()\[\]{}]*\.[A-Za-z][A-Za-z0-9_\-]*)"),
        "<PATH>",
    ),
    (
        re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/](?:[^\s/\\'\"<>,;:!?()\[\]{}]+[\\/])*[^\s/\\'\"<>,;:!?()\[\]{}]*"),
        "<PATH>",
    ),
    (
        re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]*)*\.[A-Za-z]{2,}"),
        "<REDACTED:email>",
    ),
]


def fallback_redact(text: str, max_length: int = 2000) -> str:
    """Built-in secret redaction used when the shared engine cannot be imported."""
    if not text:
        return ""
    result = str(text)
    scan_limit = max(int(max_length) * 4, 32768)
    result = result[:scan_limit]
    for pattern, replacement in _FALLBACK_PATTERNS:
        result = pattern.sub(replacement, result)
    return result[:max_length]


def redact_text(text: str, max_length: int = 2000) -> str:
    """Redact secrets via the shared engine, falling back to built-in rules."""
    if not text:
        return ""
    raw = str(text)
    try:
        from scripts.intake_redact import redact_text as _shared_redact_text
    except Exception:
        return fallback_redact(raw, max_length=max_length)
    try:
        return _shared_redact_text(raw, max_length=max_length)
    except Exception:
        return fallback_redact(raw, max_length=max_length)
