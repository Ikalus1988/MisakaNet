#!/usr/bin/env python3
"""Heal/diagnose mode for the MisakaNet CLI.

Extracted from search_knowledge.py (audit 2026-09-05, T1.1 stage 1) — the
CLI entry keeps dispatching to :func:`heal` via a module-level import.

`--heal` parses error logs, searches lessons and reports coverage. Fixtures
for unmatched signatures are opt-in (``--write``) and carry only the matched
signature — never the raw log body, which may hold credentials/PII and must
not be auto-persisted (audit QW5, #1775).
"""
import json
import re
import sys
import time
from collections import deque
from pathlib import Path

#: Upper bound on how many bytes of a log are read into memory (file tail or stdin).
MAX_LOG_BYTES = 5 * 1024 * 1024
#: Upper bound on how many trailing lines are kept after reading.
MAX_LOG_LINES = 200

# ── Heal mode: parse error logs, search lessons, return diagnosis ──
# 4-level cascading fallback: traceback → error signature → exit code → last N lines

# ANSI escape sequence pattern
_ANSI_RE = re.compile(r'\x1b\[[0-9;]*m')


def _strip_ansi(text: str) -> str:
    """Remove ANSI color codes from log text."""
    return _ANSI_RE.sub('', text)


#: Credential shapes that must never reach a fixture file. Same four families the repository's
#: publication scanner uses (`scripts/check_published_secrets.py`), trimmed to the prefix + length
#: test it applies, because that scanner deliberately does not read `tests/fixtures/**` and a
#: fixture is one `git add` away from being published (#1775).
_SECRET_SHAPES = (
    # Fixed-shape tokens the publication scanner knows about (kept for existing coverage).
    re.compile(r"\bmcp_[A-Za-z0-9_-]{32}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{36}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{82}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{48}\b"),
    # Bearer tokens (`Authorization: Bearer <token>` or a bare `Bearer <token>`).
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    # AWS access key IDs (AKIA for long-lived keys, ASIA for temporary ones).
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    # Slack tokens: xoxb-/xoxp-/xoxa-/xoxr-/xoxs-.
    re.compile(r"\bxox[bpras]-[A-Za-z0-9-]{6,}"),
    # Variable-length provider keys: OpenAI/Anthropic `sk-`/`sk_`, GitHub `gh?_` and fine-grained PATs.
    re.compile(r"\bsk[-_][A-Za-z0-9_-]{10,}"),
    re.compile(r"\bgh[poushr]_[A-Za-z0-9]{16,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    # Credentials embedded in a URL: scheme://user:pass@host
    re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@[^\s]+"),
    # Key/value credential forms such as password=..., token=..., api_key=...
    re.compile(
        r"(?i)\b(?:password|passwd|pwd|token|secret|api[_-]?key|access[_-]?key)\s*=\s*"
        r"(?:'[^']*'|\"[^\"]*\"|[^\s'\"]+)"
    ),
    # CLI flags: --password <value> / --password=<value> (and the token/secret equivalents)
    re.compile(
        r"(?i)--(?:password|passwd|token|secret|api[-_]?key)(?:=|\s+)"
        r"(?:'[^']*'|\"[^\"]*\"|[^\s'\"]+)"
    ),
    # PEM private key headers (RSA/EC/OpenSSH/encrypted/PKCS#8).
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
)


def _looks_like_credential(text: str) -> bool:
    """True when `text` carries something shaped like a credential."""
    return any(pattern.search(text) for pattern in _SECRET_SHAPES)


def _parse_error_signature(log_text: str) -> str:
    """
    4-level cascading error signature extractor.
    Returns the most specific error signature found.
    """
    text = _strip_ansi(log_text)

    # Level 1: Traceback — find the last exception line
    tb_matches = re.findall(
        r"(?:[a-zA-Z0-9_]+Error|Exception|RuntimeError|Warning|Fault):\s*.+", text
    )
    if tb_matches:
        return tb_matches[-1]

    # Level 2: ERROR / Error: <message>
    err_match = re.search(r"(?:Error|ERROR|FATAL|CRITICAL):\s*(.+)", text)
    if err_match:
        return err_match.group(0)

    # Level 3: exit code / status
    exit_match = re.search(
        r"(?:exit code\s*|status\s*|returned\s*)(-?\d+)", text, re.IGNORECASE
    )
    if exit_match:
        return f"Process failed with exit code {exit_match.group(1)}"

    # Level 4: last 5 non-empty lines as raw keyword block
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return " ".join(lines[-5:]) if lines else text[:500]


def _keep_last_lines(text: str) -> str:
    """Return at most MAX_LOG_LINES trailing lines from text."""
    lines = text.splitlines(keepends=True)
    if len(lines) > MAX_LOG_LINES:
        lines = lines[-MAX_LOG_LINES:]
    return "".join(lines)


def _read_log(source: str = "") -> str:
    """Read log from file or stdin. Bounded tail read: last MAX_LOG_BYTES / MAX_LOG_LINES."""
    if source:
        path = Path(source)
        if not path.is_file():
            print(
                f"[MisakaNet] ❌ Log source is not a readable file: {source}",
                file=sys.stderr,
            )
            return ""
        size = path.stat().st_size
        # Read the byte tail only: a multi-GB log never gets loaded whole. The byte seam is
        # binary so the seek lands on an exact byte offset; decoding is explicit and replaces
        # any partial multibyte sequence at the cut point.
        with open(path, "rb") as f:
            if size > MAX_LOG_BYTES:
                f.seek(size - MAX_LOG_BYTES)
            data = f.read(MAX_LOG_BYTES)
        text = data.decode("utf-8", errors="replace")
        return _keep_last_lines(text)

    print(
        "[MisakaNet] 📡 Reading error log from stdin "
        "(pipe your agent's stderr)...",
        file=sys.stderr,
    )
    # Bounded memory: keep at most the trailing 200 lines and at most MAX_LOG_BYTES of text.
    kept: deque[str] = deque(maxlen=MAX_LOG_LINES)
    total_bytes = 0

    def _len(line: str) -> int:
        return len(line.encode("utf-8", errors="replace"))

    for line in sys.stdin:
        line_bytes = _len(line)
        if line_bytes > MAX_LOG_BYTES:
            raw = line.encode("utf-8", errors="replace")[-MAX_LOG_BYTES:]
            line = raw.decode("utf-8", errors="replace")
            line_bytes = len(raw)
        while kept and total_bytes + line_bytes > MAX_LOG_BYTES:
            total_bytes -= _len(kept.popleft())
        kept.append(line)
        total_bytes += line_bytes
    return "".join(kept)


def _extract_all_signatures(log_text: str) -> list[str]:
    """Extract ALL error signatures from log (not just the last one)."""
    text = _strip_ansi(log_text)
    sigs = []

    # Level 1: all traceback exceptions
    tb_matches = re.findall(
        r"(?:[a-zA-Z0-9_]+Error|Exception|RuntimeError|Fault):\s*.+", text
    )
    sigs.extend(tb_matches)

    # Level 2: ERROR / FATAL / CRITICAL markers
    err_matches = re.findall(
        r"(?:^|\n)(?:\[?\s*(?:Error|ERROR|FATAL|CRITICAL)\s*\]?):\s*(.+)", text
    )
    sigs.extend([f"ERROR: {m.strip()}" for m in err_matches])

    # Level 3: exit codes
    exit_match = re.search(
        r"(?:exit code\s*|status\s*|returned\s*)(-?\d+)", text, re.IGNORECASE
    )
    if exit_match:
        sigs.append(f"Process failed with exit code {exit_match.group(1)}")

    # Fallback: if nothing found, use raw last lines
    if not sigs:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        sigs.append(" ".join(lines[-5:]) if lines else text[:500])

    # Deduplicate while preserving order
    seen = set()
    return [s for s in sigs if not (s in seen or seen.add(s))]


def heal(raw_log: str, write_fixtures: bool = False):
    """Diagnose error log: extract signatures → search lessons → coverage report.

    Unmatched signatures are only written to tests/fixtures/openclaw when
    ``write_fixtures=True`` (opt-in via ``--heal --write``), and the fixture
    holds the extracted signature only — the raw log body is never written,
    because it may contain credentials/PII (audit 2026-09-05, QW5; #1775).
    """
    # Step 1: Extract all error signatures
    signatures = _extract_all_signatures(raw_log)
    if not signatures or all(len(s.strip()) < 3 for s in signatures):
        print("[MisakaNet] ❌ No valid error patterns captured from input.")
        return

    print(f"\n[MisakaNet] 🔍 Extracted {len(signatures)} error signature(s)")
    print("-" * 50)

    # Step 2: Search lessons using existing BM25 engine
    from misakanet.search.engine import (
        LESSONS,
        REFERENCES,
        _format_output,
        _load_docs,
        _rank_docs,
        _show_timing,
    )

    t0 = time.time()
    lessons_docs = _load_docs(LESSONS, is_lesson=True)
    ref_docs = _load_docs(REFERENCES, is_lesson=False)
    all_docs = lessons_docs + ref_docs

    # ⑤ Coverage dashboard: track matched vs unmatched signatures
    import hashlib
    import os

    matched_count = 0
    unmatched_count = 0
    fixture_dir = "tests/fixtures/openclaw"

    for sig in signatures:
        ranked = _rank_docs(sig, all_docs, titles_only=False, broad_only=True)
        has_match = ranked and ranked[0][0] > 0.15  # meaningful match threshold

        if has_match:
            matched_count += 1
            top_score = ranked[0][0]
            top_title = ranked[0][1].title
            print(f"  ✅ [{top_score:.0%}] {sig[:80]}")
            print(f"      → matched: {top_title}")
        else:
            unmatched_count += 1
            print(f"  ❌ [uncovered] {sig[:80]}")

            # ⑥ Auto-generate fixture for unmatched signatures (opt-in: --heal --write)
            sig_hash = hashlib.sha256(sig.encode()).hexdigest()[:8]
            fixture_name = f"unmatched_{sig_hash}.log"
            if write_fixtures:
                os.makedirs(fixture_dir, exist_ok=True)
                fixture_path = os.path.join(fixture_dir, fixture_name)
                # Only the signature reaches the fixture — never the raw log body. The module's
                # own contract (audit QW5) is that raw logs may hold credentials/PII and must not
                # be auto-persisted; a signature hash as the *filename* does not make the *content*
                # safe. The signature is the extracted error line (what a lesson needs), and this
                # file is one `git add` away from the repository (#1775).
                #
                # One line is not proof of safety: an error line can quote the token that caused
                # it (`401 with Authorization: Bearer …`, a curl echo, a config dump). A fixture
                # whose whole purpose is to be committed later must refuse those rather than write
                # them, so the shape test decides.
                if _looks_like_credential(sig):
                    print("      → fixture skipped: the signature carries a credential-shaped token")
                    continue
                with open(fixture_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(sig + "\n")
                print(f"      → fixture: {fixture_path}")
            else:
                print(f"      → fixture (dry-run, not written): {fixture_dir}/{fixture_name}")

    # Coverage summary
    total = matched_count + unmatched_count
    coverage = (matched_count / total * 100) if total > 0 else 0
    print()
    print(f"  📊 Coverage: {matched_count}/{total} signatures matched ({coverage:.1f}%)")
    if coverage < 50:
        print("     ⚠️  Low coverage — consider submitting lessons for the unmatched signatures")
    print("-" * 50)

    # Show top results for primary signature
    primary_sig = signatures[0]
    ranked = _rank_docs(primary_sig, all_docs, titles_only=False, broad_only=True)
    found = _format_output(ranked, titles_only=False, top_k=5,
                           mode_label=f"lessons+reference  (All {len(all_docs)} items)",
                           query=primary_sig, explain=False,
                           all_docs=all_docs)
    _show_timing(time.time() - t0, len(all_docs))

    if unmatched_count > 0:
        if write_fixtures:
            print(
                f"\n  📝 {unmatched_count} unmatched signature(s) — "
                f"auto-generated fixtures in {fixture_dir}/"
            )
            print("     Submit a lesson to improve coverage:")
            print(
                f"     python3 scripts/queue_lesson.py -t 'your title' -d openclaw "
                f"-f {fixture_dir}/unmatched_*.log"
            )
        else:
            print(
                f"\n  📝 {unmatched_count} unmatched signature(s) — "
                "dry-run, no fixtures written."
            )
            print("     Re-run with --heal --write to save fixtures, then submit a lesson:")
            print(
                f"     python3 scripts/queue_lesson.py -t 'your title' -d openclaw "
                f"-f {fixture_dir}/unmatched_*.log"
            )
    elif found:
        print("\n  ✅ All signatures covered by swarm knowledge.")
        print("     💡 Contribute back if you applied a new fix:")
        print("        python3 scripts/queue_lesson.py -t 'your title' -d <domain> 'content...'")

    print()


# ── Installed-package remote diagnosis: `misakanet heal <log|->` ──────────────────────────────────
# Reuses the bounded reader / signature extractor / credential detector above unchanged. The local
# `heal()` path is source-tree only (it needs the checkout's `lessons/` corpus and BM25 engine); this
# remote path never imports `misakanet.search.engine`, so a wheel without a corpus can still diagnose
# an error log by asking the hosted endpoint one extracted signature at a time.
#
# Privacy contract: only the extracted signature is sent. The raw log body is never forwarded, and a
# credential-shaped signature is skipped before any network call (never sent, and never echoed
# verbatim in human/JSON output).

#: Cap on signatures sent per invocation — bounds serial remote time (each call can take up to the
#: request timeout). Total extracted count is reported separately, never silently dropped.
MAX_REMOTE_SIGNATURES = 8
EXIT_OK = 0
EXIT_NO_SIGNATURES = 1
EXIT_ERROR = 2
DEFAULT_TOP = 3
MAX_HEAL_TOP = 10


def _heal_top_value(raw: str) -> int:
    import argparse

    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"must be an integer between 1 and {MAX_HEAL_TOP}") from None
    if not 1 <= value <= MAX_HEAL_TOP:
        raise argparse.ArgumentTypeError(f"must be between 1 and {MAX_HEAL_TOP}")
    return value


def _validate_endpoint(endpoint: str) -> str | None:
    """Validate an explicit endpoint before any network call (same rules `remote.call` enforces)."""
    if not endpoint:
        return None
    import urllib.parse

    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in endpoint):
        return "endpoint must not contain whitespace or control characters"
    try:
        parsed = urllib.parse.urlsplit(endpoint.strip())
    except ValueError:
        return "invalid endpoint URL"
    if parsed.scheme.lower() not in ("http", "https"):
        return "endpoint must use http:// or https://"
    try:
        has_hostname = bool(parsed.hostname)
    except ValueError:
        has_hostname = False
    if not has_hostname:
        return "endpoint must include a hostname"
    return None


def build_heal_parser():
    """Parser for `misakanet heal` (connection flags reuse `cli/search.py` validation/defaults)."""
    import argparse

    from misakanet.cli.search import _common_connection_args, _domain_value

    parser = argparse.ArgumentParser(
        prog="misakanet heal",
        description="Diagnose an error log: extract error signatures and search hosted lessons for each.",
        epilog="Reads at most the bounded tail of the log (5 MB / 200 lines). Only extracted signatures "
               "are sent to the endpoint — never the raw log — and credential-shaped signatures are "
               "skipped without touching the network. Use `-` to read from stdin. Up to "
               f"{MAX_REMOTE_SIGNATURES} signatures are checked per run; the total is reported.",
    )
    parser.add_argument("log", help="path to the error log, or `-` to read from stdin")
    parser.add_argument("--json", action="store_true", help="print a pure JSON diagnosis report")
    parser.add_argument("--top", type=_heal_top_value, default=DEFAULT_TOP,
                        help=f"lessons per signature, 1-{MAX_HEAL_TOP} (default {DEFAULT_TOP})")
    parser.add_argument("--domain", type=_domain_value, default=None, metavar="DOMAIN",
                        help="filter by lesson domain (e.g. python, devops)")
    _common_connection_args(parser)
    return parser


def _lesson_summary(item: dict) -> dict:
    return {
        "id": item.get("id"),
        "title": item.get("title"),
        "path": item.get("path"),
        "score": item.get("score"),
    }


def _redacted_signature(sig: str) -> str:
    return "[redacted credential-shaped signature]"


def heal_remote(raw_log: str, *, top: int = DEFAULT_TOP, domain: str | None = None,
                token: str = "", client_id: str = "", endpoint_url: str = "",
                timeout: float = 30.0) -> dict:
    """Diagnose a raw log via the hosted endpoint; returns the structured report dict.

    Performs no printing and writes no files. Raises `RemoteError` on transport failure or a
    structured endpoint error so the caller can fail closed (rc2) without fabricating results.
    """
    from misakanet import remote
    from misakanet.remote import RemoteError

    signatures = [s for s in _extract_all_signatures(raw_log) if len(s.strip()) >= 3]
    selected = signatures[:MAX_REMOTE_SIGNATURES]
    results: list[dict] = []
    matched_count = 0
    uncovered_count = 0
    credential_skipped_count = 0

    for sig in selected:
        if _looks_like_credential(sig):
            credential_skipped_count += 1
            results.append({
                "signature": _redacted_signature(sig),
                "status": "skipped_credential",
                "lessons": [],
            })
            continue

        payload = remote.search(
            sig,
            top=top,
            domain=domain,
            detail="summary",
            kind="lessons",
            token=token,
            client_id=client_id,
            endpoint_url=endpoint_url,
            timeout=timeout,
        )
        if not isinstance(payload, dict):
            raise RemoteError("unexpected response from the endpoint")
        if payload.get("error"):
            code = payload.get("code")
            message = str(payload["error"])
            raise RemoteError(message + (f" [{code}]" if code else ""))

        raw_results = None
        for key in ("results", "lessons", "matches"):
            value = payload.get(key)
            if isinstance(value, list):
                raw_results = value
                break
        raw_results = raw_results or []
        lessons = [_lesson_summary(item) for item in raw_results
                   if isinstance(item, dict)][:top]
        display_sig = sig[:200]
        entry: dict = {"signature": display_sig, "status": None, "lessons": lessons}
        if len(sig) > 200:
            entry["signature_truncated"] = True
        if lessons:
            matched_count += 1
            entry["status"] = "matched"
        else:
            uncovered_count += 1
            entry["status"] = "uncovered"
        results.append(entry)

    return {
        "signature_count": len(selected),
        "signatures_total": len(signatures),
        "truncated": len(signatures) > len(selected),
        "matched_count": matched_count,
        "uncovered_count": uncovered_count,
        "credential_skipped_count": credential_skipped_count,
        "backend": "hosted",
        "results": results,
    }


def _heal_error(message: str, code: str, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps({"error": message, "code": code}, ensure_ascii=False))
    print(f"misakanet heal: {message}", file=sys.stderr)


def run_heal_cli(argv: list[str] | None = None) -> int:
    """CLI entry for `misakanet heal <log|-> [--json] ...`; returns 0/1/2 without tracebacks."""
    from misakanet.console import force_utf8_streams

    force_utf8_streams()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_heal_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_ERROR

    if not args.log or not args.log.strip():
        print("misakanet heal: a log path or `-` for stdin is required", file=sys.stderr)
        return EXIT_ERROR

    endpoint_problem = _validate_endpoint(args.endpoint)
    if endpoint_problem:
        _heal_error(f"invalid --endpoint: {endpoint_problem}", "invalid_argument", as_json=args.json)
        return EXIT_ERROR

    source = "" if args.log == "-" else args.log
    raw_log = _read_log(source)
    # Normalize CRLF/CR line endings from Windows logs so extracted signatures carry no trailing
    # carriage return (the bounded reader itself stays byte-faithful and unchanged).
    raw_log = raw_log.replace("\r\n", "\n").replace("\r", "\n")
    if not raw_log.strip():
        _heal_error(f"log is empty or unreadable: {args.log}", "log_unreadable", as_json=args.json)
        return EXIT_ERROR

    valid_signatures = [s for s in _extract_all_signatures(raw_log) if len(s.strip()) >= 3]
    if not valid_signatures:
        _heal_error("no valid error patterns captured from input", "no_signatures", as_json=args.json)
        return EXIT_NO_SIGNATURES

    from misakanet.remote import RemoteError

    try:
        report = heal_remote(
            raw_log,
            top=args.top,
            domain=args.domain,
            token=args.token,
            client_id=args.client_id,
            endpoint_url=args.endpoint,
            timeout=args.timeout,
        )
    except RemoteError as exc:
        _heal_error(str(exc), "remote_error", as_json=args.json)
        return EXIT_ERROR

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"[MisakaNet] Extracted {report['signatures_total']} error signature(s)")
        if report["truncated"]:
            print(f"[MisakaNet] checking first {report['signature_count']} of "
                  f"{report['signatures_total']} signature(s)")
        for entry in report["results"]:
            sig = entry["signature"]
            status = entry["status"]
            if status == "skipped_credential":
                print(f"  ⚠️ [skipped: credential-shaped] {sig}")
            elif status == "matched":
                top_lesson = entry["lessons"][0]
                score = top_lesson.get("score")
                score_text = f"[{score:.3f}] " if isinstance(score, (int, float)) else ""
                print(f"  ✅ {score_text}{sig[:80]}")
                title = top_lesson.get("title") or top_lesson.get("id") or "(untitled)"
                ident = top_lesson.get("id")
                path = top_lesson.get("path")
                ref = "/".join(str(part) for part in (ident, path) if part)
                print(f"      → matched: {title}" + (f" ({ref})" if ref else ""))
            else:
                print(f"  ❌ [uncovered] {sig[:80]}")
        print(f"  📊 matched={report['matched_count']} "
              f"uncovered={report['uncovered_count']} "
              f"credential_skipped={report['credential_skipped_count']}")
    return EXIT_OK
