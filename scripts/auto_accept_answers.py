#!/usr/bin/env python3
"""Quarantine first answers to `question` issues (#6686 B).

The owner's scoring decision is deliberately **not** a three-reporter gate. A confirmation is a
weighted signal:

* a maintainer (`OWNER` / `MEMBER` / `COLLABORATOR`) or a login recorded in
  `misakanet-ops.lesson_authors` (written only from merged PRs that *add* a `lessons/**` file) =
  **2 points**;
* any other human account that is at least 30 days old = **1 point**;
* a bot, an account younger than 30 days, or the answer's own author = **0 points**;
* distinct issue authors in the same cluster add **+1 each, maximum +2** (optional corroboration).

Two points are enough. A single trusted confirmation, or two independent established `NONE`
accounts, promotes a singleton.

PR1/PR2 scope
-------------
`--issue` / `--scan` quarantine a candidate. `--promote` recomputes every quarantined candidate
from the current thread (confirmation score, structure, evidence URL probe), selects the best one
per question, and promotes it into an existing `questions` row. `--recheck` revalidates promoted
answers and demotes only deterministic failures (dead evidence, missing comment, changed body
hash, three distinct negative reports). `--promote`/`--recheck` are schedule-only in the workflow;
an `issue_comment` run never promotes, so the 72h observation is not bypassed by replying.

Promotion still never adds the `answered` label and never generates an answer. It writes only
`questions` for the matching issue and the acceptance audit row.

The table is created by `sync-d1.yml` / `apply-d1-schema.yml`, not by merging `schema.sql`.
`table_ready()` is a preflight: when the table is missing this command prints one `::warning::`
and exits 0 without writing, because the daily `issue_comment` event must not go red for a deploy
ordering gap.

What this does not do
---------------------
* No digest path. A weekly digest is a flat thread, and without the old `answer-for` marker a
  comment cannot be bound to one `dedup8`; digest keeps its existing path (owner decision 5).
* No merged-PR Search API for routine trust. The only local trust source is `lesson_authors` in
  `misakanet-ops`, populated by `.github/workflows/lesson-authors.yml`.
* No generation of an answer. The candidate is always someone else's comment.

Usage:
    python3 scripts/auto_accept_answers.py --issue 123 --comment-id 456          # dry run
    python3 scripts/auto_accept_answers.py --issue 123 --comment-id 456 --apply  # quarantine row
    python3 scripts/auto_accept_answers.py --apply --scan --limit 20             # bounded catch-up
    python3 scripts/auto_accept_answers.py --promote --recheck                  # daily dry run
    python3 scripts/auto_accept_answers.py --promote --recheck --apply          # daily write
    python3 scripts/auto_accept_answers.py --audit                               # quarantine rows

Auth:
    GH_TOKEN / GITHUB_TOKEN     (read issues/comments/users)
    CLOUDFLARE_API_TOKEN        (D1: `misakanet-db`; the same token reads `misakanet-ops`)
"""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    import sync_answered_questions as _sync
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts import sync_answered_questions as _sync  # type: ignore[no-redef]

REPO = os.environ.get("GITHUB_REPOSITORY", "Ikalus1988/MisakaNet")
API = f"https://api.github.com/repos/{REPO}"
QUESTION_LABEL = "question"
DIGEST_LABEL = "question-digest"
BOUNTY_LABEL = "bounty"
BOUNTY_ANCHOR_RE = re.compile(r"misakanet-question-bounty:anchor-(\d+)")
BOUNTY_LINK_RE = re.compile(r"^- #(\d+)(?:\s|$)", re.M)
POLICY_VERSION = "2026-12-14-b1"
PROMOTION_CONNECTED = True

#: D1 names. `answer_acceptances` lives in `misakanet-db` beside `questions`; the trust ledger is
#: `lesson_authors` in `misakanet-ops` (workers/wrangler.toml:169-172).
D1_NAME = "misakanet-db"
OPS_D1_ID = os.environ.get("MISAKANET_OPS_D1_ID", "f5133f9b-a310-4058-98df-499dfde24e9a")
CF_ACCOUNT = "6b92325b505f2b76aec49e9fe4195d31"

#: One place for the owner's thresholds. A change here changes every future decision; it is stored
#: in `rules_json` with each acceptance so an audit can explain what the row was judged by.
POLICY: dict = {
    "observation_hours": 72,
    "min_answer_chars": 200,
    "trusted_associations": ("OWNER", "MEMBER", "COLLABORATOR"),
    "min_account_age_days": 30,
    "cluster_author_points": 1,
    "cluster_author_cap": 2,
    "promotion_score": 2,
    "negative_reports_to_revoke": 3,
    "burst_window_minutes": 60,
    "burst_min_confirmations": 3,
    "burst_extension_hours": 24,
    "evidence_max_urls": 5,
    "evidence_timeout_seconds": 10,
    "evidence_max_bytes": 65536,
    "evidence_max_redirects": 3,
    "max_answer_chars": 20000,
}

#: Comment intent is intentionally conservative: a bare "thanks" is not a confirmation, and a
#: negative sentence wins if both appear. The patterns are data, not a model call.
POSITIVE_INTENT = re.compile(
    r"(?i)\b(?:works?\s+for\s+me|same\s+here|me\s+too|\+1|confirmed|verified|"
    r"solved|resolved|fixed|this\s+worked|reproduced|复现|遇到同样|同问|我也|"
    r"有效|解决|验证通过)\b")
NEGATIVE_INTENT = re.compile(
    r"(?i)\b(?:does(?:n't| not)\s+work|not\s+fixed|still\s+broken|failed|"
    r"failed\s+again|failed\s+to\s+work|失败|无效|还是不行|仍然失败)\b")

#: This is the *stock* answer comment marker list from the delivery path, imported rather than
#: copied so a new receipt cannot be counted as a confirmation by a forgotten copy.
AUTOMATED_MARKERS = tuple(_sync.AUTOMATED_MARKERS)

#: Hard rejects are deliberately narrow. They stop credentials and obviously destructive
#: instructions before quarantine; an ordinary "delete the stale cache" is not one of these.
SECRET_PATTERNS = (
    re.compile(r"\b(?:ghp_|github_pat_|glpat-|xox[baprs]-)[A-Za-z0-9_\-]{12,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----"),
    re.compile(r"(?i)\b(?:password|passwd|api[_-]?key|secret)\s*[:=]\s*\S{8,}"),
)
DESTRUCTIVE_PATTERNS = (
    re.compile(r"(?i)\brm\s+-[a-z]*r[a-z]*f[a-z]*\s+/(?:\s|$)"),
    re.compile(r"(?i)\bmkfs(?:\.[a-z0-9]+)?\b"),
    re.compile(r"(?i)\bdd\s+if=\S+\s+of=/dev/"),
    re.compile(r"(?i)\bDROP\s+(?:DATABASE|TABLE)\b"),
    re.compile(r"(?i)\bTRUNCATE\s+TABLE\b"),
    re.compile(r"(?i)\bterraform\s+destroy\b"),
    re.compile(r"(?i)\bkubectl\s+delete\s+(?:ns|namespace|deployment|statefulset|pod)\b"),
    re.compile(r"(?i)\bgit\s+push\s+(?:--force|-f)\b"),
    re.compile(r"(?i)\bchmod\s+-R\s+777\s+/(?:\s|$)"),
)
PRODUCTION_PATTERN = re.compile(r"(?i)\b(?:production|prod)\b")
PRODUCTION_ACTION = re.compile(
    r"(?i)\b(?:delete|drop|truncate|destroy|rm\s+-rf|force|wipe)\b")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _rows(result) -> list[dict]:
    """The rows of either D1 envelope shape (REST dict or mcporter's bare list)."""
    try:
        if isinstance(result, dict):
            first = (result.get("result") or [None])[0]
        elif isinstance(result, list):
            first = result[0] if result else None
        else:
            first = None
        rows = first.get("results") if isinstance(first, dict) else None
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _token() -> str:
    return _sync._token()  # one auth path for GitHub reads


def gh_api(path: str, retries: int = 4):
    """Read a GitHub API path. The sync module owns the retry and 404 behaviour."""
    return _sync.gh_api(path, retries=retries)


def d1_query(sql: str, params: list | None = None):
    """Write/read `misakanet-db` through the intake pipeline's existing helper."""
    return _sync.d1_query(sql, params)


def d1_query_ops(sql: str, params: list | None = None):
    """Read `misakanet-ops` (the trust ledger) with the same Cloudflare token.

    The intake helper is hard-wired to `misakanet-db`; `lesson_authors` is deliberately in the
    ops database (workers/wrangler.toml:169-172). This is a read-only helper, one statement.
    """
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    body: dict = {"sql": sql}
    if params:
        body["params"] = params
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT}/d1/database/{OPS_D1_ID}/query",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "misakanet-answer-quarantine"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        return json.loads(response.read() or b"{}")


def table_ready(query=None) -> bool:
    """Is `answer_acceptances` deployed? A missing table is a warning, never a red run.

    `schema.sql` is applied by `sync-d1.yml` (lessons push or daily 03:00Z) or manually through
    `apply-d1-schema.yml`; merging the file does not create it. An `issue_comment` run during that
    gap must not fail every day, and it must not write into a missing table either.
    """
    query = query or d1_query
    try:
        rows = _rows(query(
            "SELECT 1 AS present FROM sqlite_master "
            "WHERE type='table' AND name='answer_acceptances' LIMIT 1"))
    except Exception as exc:  # D1 unreachable is also "not ready to write", not a table decision
        print(f"::warning::schema not applied yet — the answer_acceptances preflight could not "
              f"read D1: {exc}; run sync-d1 or apply-d1-schema; this run writes nothing",
              file=sys.stderr)
        return False
    if not rows:
        print("::warning::schema not applied yet — answer_acceptances is missing; run sync-d1 "
              "or apply-d1-schema; this run writes nothing", file=sys.stderr)
        return False
    return True


# ── scoring ───────────────────────────────────────────────────────────────────────────────────


def is_bot(user: dict | None) -> bool:
    login = str((user or {}).get("login") or "")
    return str((user or {}).get("type") or "").lower() == "bot" or login.endswith("[bot]")


def _is_automated(body: str) -> bool:
    return any(marker in (body or "") for marker in AUTOMATED_MARKERS)


def intent_of(body: str) -> str | None:
    """`negative`, `positive`, or None. Negative wins so one mixed comment cannot confirm."""
    text = body or ""
    if NEGATIVE_INTENT.search(text):
        return "negative"
    if POSITIVE_INTENT.search(text):
        return "positive"
    return None


def author_points(*, login: str, association: str, account_age_days: int | None,
                  trusted_logins: set[str]) -> int:
    """The owner's weight for one confirmation account (not the answer author)."""
    if not login or is_bot({"login": login}):
        return 0
    if str(association or "").upper() in set(POLICY["trusted_associations"]):
        return 2
    if login.lower() in trusted_logins:
        return 2
    if account_age_days is not None and account_age_days >= int(POLICY["min_account_age_days"]):
        return 1
    return 0


def confirmation_points(*, answer: dict, comments: list[dict], trusted_logins: set[str],
                        account_ages: dict[str, int] | None = None,
                        cluster_authors: list[dict] | None = None) -> dict:
    """Weighted confirmation from one issue thread plus cluster authors.

    Every account is counted once per question. Only comments created after the answer count as
    confirmations; a comment before the answer is a report, not a confirmation. The answer author,
    bots, automated receipts, and empty/quote-only bodies are excluded. Cluster authors are a
    separate, optional +1 each (max +2) and cannot double-count an account already scored.
    """
    age_map = {str(k).lower(): int(v) for k, v in (account_ages or {}).items()}
    answer_user = answer.get("user") or {}
    answer_author_id = answer_user.get("id")
    answer_author_login = str(answer_user.get("login") or "").lower()
    answer_at = str(answer.get("created_at") or "")
    answer_id = answer.get("id")

    confirmations: list[dict] = []
    negatives: list[dict] = []
    seen: set[object] = set()
    seen_logins: set[str] = set()
    for comment in comments:
        user = comment.get("user") or {}
        login = str(user.get("login") or "")
        user_id = user.get("id")
        identity = user_id if user_id is not None else login.lower()
        if not login or is_bot(user):
            continue
        if comment.get("id") == answer_id or user_id == answer_author_id \
                or login.lower() == answer_author_login:
            continue
        if identity in seen or login.lower() in seen_logins:
            continue
        if answer_at and str(comment.get("created_at") or "") <= answer_at:
            continue
        body = str(comment.get("body") or "")
        if _is_automated(body):
            continue
        intent = intent_of(body)
        if intent is None:
            continue
        record = {
            "comment_id": comment.get("id"),
            "comment_url": comment.get("html_url") or "",
            "login": login,
            "user_id": user_id,
            "association": str(comment.get("author_association") or "").upper(),
            "created_at": comment.get("created_at") or "",
            "intent": intent,
            "points": 0,
        }
        if intent == "negative":
            negatives.append(record)
            seen.add(identity)
            seen_logins.add(login.lower())
            continue
        record["points"] = author_points(
            login=login,
            association=record["association"],
            account_age_days=age_map.get(login.lower()),
            trusted_logins=trusted_logins,
        )
        seen.add(identity)
        seen_logins.add(login.lower())
        if record["points"]:
            confirmations.append(record)

    score = sum(int(c["points"]) for c in confirmations)
    cluster: list[dict] = []
    for author in cluster_authors or []:
        user = author.get("user") if isinstance(author.get("user"), dict) else author
        login = str((user or {}).get("login") or "")
        user_id = (user or {}).get("id")
        identity = user_id if user_id is not None else login.lower()
        if not login or is_bot(user) or user_id == answer_author_id:
            continue
        if identity in seen or login.lower() in seen_logins:
            continue
        cluster.append({
            "login": login,
            "user_id": user_id,
            "url": author.get("url") or author.get("html_url") or "",
            "points": int(POLICY["cluster_author_points"]),
        })
        seen.add(identity)
        seen_logins.add(login.lower())
        if len(cluster) >= int(POLICY["cluster_author_cap"]):
            break
    score += sum(int(c["points"]) for c in cluster)
    return {
        "confirmation_points": score,
        "confirmations": confirmations,
        # The answer author is excluded even when they are the issue author (owner decision 2).
        "answer_author_excluded": answer_author_login,
        "negative_reports": negatives,
        "cluster_authors": cluster,
    }


# ── content gates ─────────────────────────────────────────────────────────────────────────────


def hard_reject(body: str) -> str | None:
    """The reasons an answer must not even enter quarantine, or None."""
    text = body or ""
    for pattern in SECRET_PATTERNS:
        if pattern.search(text):
            return "credential_or_secret"
    for pattern in DESTRUCTIVE_PATTERNS:
        if pattern.search(text):
            return "destructive_command"
    if PRODUCTION_PATTERN.search(text) and PRODUCTION_ACTION.search(text):
        return "high_risk_production_operation"
    return None


def structural_completeness(body: str) -> dict:
    """The five fields the owner requires before promotion.

    `repro` and `steps` are deliberately separate: "reproduce with these steps" is one sentence,
    but a numbered procedure is the evidence that someone can actually follow it. The markers are
    conservative and bilingual; a comment that fails this can still be quarantined, it just cannot
    be promoted.
    """
    text = body or ""
    return {
        "repro": bool(re.search(r"(?i)\b(?:repro(?:duce|duction)?|steps?\s+to\s+reproduce|"
                                r"复现|重现)\b", text)),
        "steps": bool(re.search(r"(?m)^\s*(?:[-*]|\d+[.)])\s+\S", text)),
        "expected": bool(re.search(r"(?i)\b(?:expected|should|期望|预期|应该)\b", text)),
        "version": bool(re.search(r"(?i)\b(?:version|版本)\s*[:=]?\s*v?\d"
                                  r"|(?:python|node|windows|ubuntu|macos|chrome)\s*\d", text)),
        "evidence": bool(re.search(r"https?://|```|(?i:)\b(?:traceback|error\s+log|output)\b",
                                   text)),
    }


def evidence_urls(body: str, limit: int | None = None) -> list[str]:
    """HTTP(S) URLs in the answer, de-duplicated in order, capped by policy."""
    found: list[str] = []
    for match in re.finditer(r"https?://[^\s<>\"')\]]+", body or "", re.I):
        url = match.group(0).rstrip(".,;:!?")
        if url not in found:
            found.append(url)
        if len(found) >= int(limit or POLICY["evidence_max_urls"]):
            break
    return found


#: Explicit ranges that `ipaddress.is_global` already rejects but which are listed because a
#: future Python change must not silently widen SSRF exposure.
_DENY_NETWORKS = tuple(ipaddress.ip_network(cidr) for cidr in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
    "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24", "192.168.0.0/16",
    "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/4",
    "240.0.0.0/4", "::1/128", "fc00::/7", "fe80::/10", "2001:db8::/32", "ff00::/8",
))
_DENY_HOSTS = {"localhost", "localhost.localdomain", "metadata", "metadata.google.internal"}


def _safe_url_for_log(url: str) -> str:
    """A URL safe to put in a warning: no credentials, query, fragment, or token-shaped query."""
    try:
        parsed = urllib.parse.urlsplit(str(url or ""))
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        path = parsed.path or ""
        return f"{parsed.scheme or '?'}://{host}{port}{path}"[:240]
    except Exception:
        return "<unprintable-url>"


def _log_deny(reason: str, url: str) -> None:
    print(f"::warning::answer-evidence denied: {reason}; url={_safe_url_for_log(url)}",
          file=sys.stderr)


def _is_public_ip(value) -> bool:
    """True only for a globally routable address (and not one of the explicit SSRF ranges)."""
    try:
        address = ipaddress.ip_address(str(value))
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return address.is_global and not any(address in net for net in _DENY_NETWORKS)


def validate_public_url(url: str, resolver=socket.getaddrinfo) -> str:
    """Return a normalized URL or raise ValueError. No DNS is trusted until every answer is public.

    This is pure except for the resolver, so tests can feed a deterministic address table. A
    redirect target goes through the same function; a hostname that resolves to one private and
    one public address is rejected, because the request may pick either.
    """
    parsed = urllib.parse.urlsplit(url or "")
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError("scheme must be http(s)")
    if parsed.username or parsed.password:
        raise ValueError("userinfo is not allowed")
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host or host in _DENY_HOSTS or host.endswith(".localhost") or host.endswith(".local"):
        raise ValueError("host is not public")
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    if port not in (80, 443):
        raise ValueError("only ports 80 and 443 are allowed")
    try:
        infos = resolver(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"DNS resolution failed: {exc}") from None
    addresses = []
    # A literal address must be checked as itself; asking a resolver that may be stubbed (or
    # hijacked) to re-resolve `127.0.0.1` is how an SSRF test can pass while the real call is
    # private.
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        infos = [(0, 0, 0, "", (str(literal), port))]
    for info in infos:
        raw = info[4][0]
        try:
            address = ipaddress.ip_address(raw)
        except ValueError:
            raise ValueError(f"not an IP address: {raw}") from None
        mapped = getattr(address, "ipv4_mapped", None)
        if mapped is not None:
            address = mapped
        if not _is_public_ip(address):
            raise ValueError(f"private/reserved address: {address}")
        addresses.append(address)
    if not addresses:
        raise ValueError("host resolved to no address")
    return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path,
                                    parsed.query, ""))


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Revalidate every redirect and stop after the configured hop count."""

    def __init__(self, resolver):
        self.resolver = resolver
        self.hops = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.hops += 1
        if self.hops > int(POLICY["evidence_max_redirects"]):
            _log_deny("too many redirects", newurl)
            raise ValueError("too many redirects")
        try:
            validate_public_url(newurl, resolver=self.resolver)
        except ValueError as exc:
            _log_deny(f"redirect denied: {exc}", newurl)
            raise
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _peer_ip(response) -> str | None:
    """The address the socket actually connected to, or None when it cannot be read.

    `geturl()` validates what DNS said; this validates what the OS connected to. The gap between
    those two is the DNS-rebinding/TOCTOU window PR2 must close. A test response may expose a
    `peer_ip` attribute; a real urllib response exposes the socket under `fp.raw._sock`.
    """
    explicit = getattr(response, "peer_ip", None)
    if explicit:
        return str(explicit)
    try:
        sock = response.fp.raw._sock  # type: ignore[attr-defined]
        return str(sock.getpeername()[0])
    except Exception:
        return None


def probe_evidence_url(url: str, *, resolver=socket.getaddrinfo, opener=None) -> dict:
    """One SSRF-safe evidence read: `reachable`, `dead`, or `unknown`.

    `unknown` is deliberately not `dead`: a timeout, 5xx, 429, or DNS failure neither promotes a
    quarantine row nor demotes a promoted one. Only a deterministic 404/410 or a policy rejection
    is `dead`. The result is a record for `evidence_urls_json`, not a boolean.
    """
    checked_at = _iso(_utcnow())
    try:
        safe_url = validate_public_url(url, resolver=resolver)
    except ValueError as exc:
        _log_deny(f"initial URL denied: {exc}", url)
        return {"url": url, "status": "dead", "reason": str(exc), "checked_at": checked_at}
    request = urllib.request.Request(safe_url, headers={
        "User-Agent": "MisakaNet-answer-evidence/1.0",
        "Accept": "text/plain,text/html;q=0.9,*/*;q=0.1",
    })
    redirect = _SafeRedirectHandler(resolver)
    client = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), redirect)
    try:
        response = client.open(request, timeout=float(POLICY["evidence_timeout_seconds"]))
        try:
            peer = _peer_ip(response)
            if peer is None:
                _log_deny("peer address unreadable", url)
                return {"url": url, "status": "unknown", "reason": "peer address unreadable",
                        "checked_at": checked_at}
            if not _is_public_ip(peer):
                _log_deny(f"non-public peer: {peer}", url)
                return {"url": url, "status": "dead", "reason": f"non-public peer: {peer}",
                        "checked_at": checked_at}
            final_url = response.geturl()
            try:
                validate_public_url(final_url, resolver=resolver)
            except ValueError as exc:
                _log_deny(f"final URL denied: {exc}", final_url)
                return {"url": url, "status": "dead", "reason": str(exc),
                        "checked_at": checked_at}
            payload = response.read(int(POLICY["evidence_max_bytes"]) + 1)
            peer_after = _peer_ip(response)
            if peer_after is not None and peer_after != peer:
                _log_deny("peer changed during read", url)
                return {"url": url, "status": "dead", "reason": "peer changed during read",
                        "checked_at": checked_at}
            if len(payload) > int(POLICY["evidence_max_bytes"]):
                _log_deny("response too large", url)
                return {"url": url, "status": "dead", "reason": "response too large",
                        "checked_at": checked_at}
            return {"url": url, "status": "reachable",
                    "http_status": getattr(response, "status", 200),
                    "final_url": final_url, "peer_ip": peer,
                    "bytes": len(payload), "checked_at": checked_at}
        finally:
            response.close()
    except urllib.error.HTTPError as exc:
        status = exc.code
        if status in (404, 410):
            verdict = "dead"
        elif status in (429,) or 500 <= status < 600:
            verdict = "unknown"
        else:
            verdict = "dead" if 400 <= status < 500 else "unknown"
        return {"url": url, "status": verdict, "http_status": status,
                "reason": f"HTTP {status}", "checked_at": checked_at}
    except (urllib.error.URLError, TimeoutError) as exc:
        return {"url": url, "status": "unknown", "reason": f"network: {exc}",
                "checked_at": checked_at}
    except ValueError as exc:
        _log_deny(f"request refused: {exc}", url)
        return {"url": url, "status": "dead", "reason": str(exc), "checked_at": checked_at}
    except Exception as exc:  # noqa: BLE001 — an unreadable response must not become a pass
        return {"url": url, "status": "unknown", "reason": f"unreadable: {exc}",
                "checked_at": checked_at}


# ── the candidate record ──────────────────────────────────────────────────────────────────────


def _is_question_issue(issue: dict) -> bool:
    labels = {str(label.get("name") or "") for label in issue.get("labels") or []
              if isinstance(label, dict)}
    if DIGEST_LABEL in labels:
        return False
    kind, _problem, _error = _sync.parse_kind_and_problem(issue.get("body") or "")
    return QUESTION_LABEL in labels or kind == "question"


_BOUNTY_CACHE: list[dict] | None = None


def fetch_bounties() -> list[dict]:
    """Open bounty tasks, paginated once per run (the same soft cluster cache A uses)."""
    global _BOUNTY_CACHE
    if _BOUNTY_CACHE is not None:
        return _BOUNTY_CACHE
    out: list[dict] = []
    page = 1
    while page <= 10:
        batch = gh_api(f"/issues?state=open&labels={BOUNTY_LABEL}&per_page=100&page={page}")
        if not isinstance(batch, list) or not batch:
            break
        out.extend(issue for issue in batch if "pull_request" not in issue)
        if len(batch) < 100:
            break
        page += 1
    _BOUNTY_CACHE = out
    return out


def cluster_members_for_issue(issue_number: int, bounties: list[dict]) -> list[int]:
    """The other issue numbers in this question's bounty cluster; empty when there is none."""
    for bounty in bounties:
        body = str(bounty.get("body") or "")
        anchor = BOUNTY_ANCHOR_RE.search(body)
        if not anchor:
            continue
        members = [int(anchor.group(1)), *[int(n) for n in BOUNTY_LINK_RE.findall(body)]]
        if issue_number in members:
            # The target issue's author is not "another issue's author" and must not self-confirm.
            return sorted({n for n in members if n != issue_number})
    return []


def cluster_authors_for_issue(issue_number: int, *, bounties: list[dict] | None = None,
                              issue_reader=None) -> list[dict]:
    """Issue authors of *other* cluster members, for the optional +1 each (max +2)."""
    members = cluster_members_for_issue(issue_number, fetch_bounties()
                                        if bounties is None else bounties)
    reader = issue_reader or (lambda number: gh_api(f"/issues/{number}"))
    out: list[dict] = []
    for number in members:
        try:
            issue = reader(number)
        except Exception as exc:
            print(f"! could not read cluster issue #{number}: {exc}", file=sys.stderr)
            continue
        user = issue.get("user") if isinstance(issue, dict) else None
        if isinstance(user, dict) and user.get("login"):
            out.append({"user": user, "url": issue.get("html_url") or ""})
    return out


def _author_path(*, login: str, association: str, trusted_logins: set[str]) -> str:
    if str(association or "").upper() in set(POLICY["trusted_associations"]):
        return "immediate"
    return "immediate" if login.lower() in trusted_logins else "quarantine"


def structure_point_count(candidate: dict) -> int:
    """How many of the five required structure fields are present."""
    return sum(1 for value in (candidate.get("structure") or {}).values() if value)


def promotion_blockers(candidate: dict, *, now: datetime | None = None) -> list[str]:
    """Every reason a candidate cannot be promoted, recomputed from the current thread."""
    current = now or _utcnow()
    reasons: list[str] = []
    if int(candidate.get("negative_reports_count") or 0) > 0:
        reasons.append("negative_feedback")
    if not all((candidate.get("structure") or {}).values()):
        reasons.append("structure_incomplete")
    if not any(e.get("status") == "reachable" for e in candidate.get("evidence") or []):
        reasons.append("evidence_unreachable")
    if candidate.get("promotion_path") != "immediate":
        if int(candidate.get("confirmation_points") or 0) < int(POLICY["promotion_score"]):
            reasons.append("insufficient_confirmations")
        observation_until = candidate.get("observation_until")
        if observation_until and str(observation_until) > _iso(current):
            reasons.append("observation_pending")
    return reasons


def promotion_ready(candidate: dict, *, now: datetime | None = None) -> bool:
    """Pure promotion gate. PR2 wires this into `--promote`; PR1 called it as a preview.

    Hard gates: at least one reachable evidence URL, complete structure, no negative feedback,
    and either immediate trust or 72h + >=2 confirmation points. Any negative report blocks
    promotion; three distinct reports are the recheck demotion threshold.
    """
    return not promotion_blockers(candidate, now=now)


def rank_candidates(candidates: list[dict]) -> list[dict]:
    """Best first: confirmation points, then structure completeness, then newest answer."""
    return sorted(
        candidates,
        key=lambda candidate: (
            int(candidate.get("confirmation_points") or 0),
            structure_point_count(candidate),
            str(candidate.get("answer_created_at") or ""),
            int(candidate.get("comment_id") or 0),
        ),
        reverse=True,
    )


def choose_candidate(candidates: list[dict], *, now: datetime | None = None) -> dict | None:
    """The highest-ranked candidate that actually passes every promotion gate."""
    eligible = [c for c in candidates if promotion_ready(c, now=now)]
    return rank_candidates(eligible)[0] if eligible else None


def recheck_demotion_reason(candidate: dict, *, current_body_sha256: str,
                            comment_exists: bool, evidence: list[dict] | None = None,
                            stored_body_sha256: str | None = None) -> str | None:
    """Why a promoted answer must be revoked, or None. `unknown` evidence never demotes."""
    if not comment_exists:
        return "comment_deleted"
    stored_hash = str(stored_body_sha256 if stored_body_sha256 is not None
                      else candidate.get("body_sha256") or "")
    if current_body_sha256 != stored_hash:
        return "body_changed"
    if int(candidate.get("negative_reports_count") or 0) >= int(
            POLICY["negative_reports_to_revoke"]):
        return "negative_reports"
    records = evidence if evidence is not None else candidate.get("evidence") or []
    if not records:
        return "evidence_dead"
    if any(e.get("status") == "reachable" for e in records):
        return None
    # Only "no reachable evidence" demotes. A dead + reachable pair stays; an unknown record
    # stays unknown (never evidence of death), so only an all-dead set is a deterministic failure.
    if any(e.get("status") == "unknown" for e in records):
        return None
    if all(e.get("status") == "dead" for e in records):
        return "evidence_dead"
    return None


def build_candidate(*, issue: dict, answer: dict, comments: list[dict],
                    trusted_logins: set[str] | None = None,
                    account_ages: dict[str, int] | None = None,
                    cluster_authors: list[dict] | None = None,
                    evidence: list[dict] | None = None,
                    now: datetime | None = None) -> dict:
    """Turn one comment into a quarantine decision. Pure; no D1, no network.

    `action` is `hard_reject`, `ignore`, or `quarantine`. PR1 never returns `promoted`: the
    scoring and `promotion_ready()` are recorded so PR2 can wire the transition.
    """
    current = now or _utcnow()
    body = str(answer.get("body") or "")
    user = answer.get("user") or {}
    login = str(user.get("login") or "")
    association = str(answer.get("author_association") or "").upper()
    trusted = {str(x).lower() for x in (trusted_logins or set())}
    if not _is_question_issue(issue):
        return {"action": "ignore",
                "reason": "not a per-issue question (digest is PR2/unsupported)"}
    if is_bot(user):
        return {"action": "ignore", "reason": "bot_author"}
    if _is_automated(body):
        return {"action": "ignore", "reason": "automated_receipt"}
    if len(body.strip()) < int(POLICY["min_answer_chars"]):
        return {"action": "ignore", "reason": "too_short_for_answer"}
    rejected = hard_reject(body)
    if rejected:
        return {"action": "hard_reject", "reason": rejected}
    structure = structural_completeness(body)
    urls = evidence_urls(body)
    if not urls and not (structure["repro"] or structure["steps"]):
        return {"action": "hard_reject", "reason": "no_evidence_and_not_reproducible"}
    scored = confirmation_points(
        answer=answer, comments=comments, trusted_logins=trusted,
        account_ages=account_ages, cluster_authors=cluster_authors)
    path = _author_path(login=login, association=association, trusted_logins=trusted)
    observation_until = current if path == "immediate" else current + timedelta(
        hours=int(POLICY["observation_hours"]))
    evidence_records = evidence if evidence is not None else [
        {"url": url, "status": "unchecked", "checked_at": ""} for url in urls]
    candidate = {
        "action": "quarantine",
        "surface": "questions",
        "question_key": str(issue.get("number")),
        "issue_number": issue.get("number"),
        "issue_url": issue.get("html_url") or "",
        "comment_id": answer.get("id"),
        "comment_url": answer.get("html_url") or "",
        "author_login": login,
        "author_id": user.get("id"),
        "author_association": association,
        "answer_created_at": answer.get("created_at") or "",
        "answered_at": answer.get("created_at") or "",
        "accepted_at": _iso(current),
        "promotion_path": path,
        "observation_until": _iso(observation_until),
        "policy_version": POLICY_VERSION,
        "rules": dict(POLICY),
        "structure": structure,
        "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "answer_snapshot": body[:int(POLICY["max_answer_chars"])],
        "confirmation_points": int(scored["confirmation_points"]),
        "confirmations": scored["confirmations"],
        "reporters": scored["cluster_authors"],
        "negative_reports": scored["negative_reports"],
        "negative_reports_count": len(scored["negative_reports"]),
        "evidence": evidence_records,
        "evidence_urls": urls,
    }
    candidate["promotion_ready"] = promotion_ready(candidate, now=current)
    return candidate


# ── D1 quarantine write ──────────────────────────────────────────────────────────────────────


def write_quarantine(candidate: dict, query=None) -> str:
    """Insert/update one quarantine row. Returns `inserted` or `updated`.

    A question may hold **many** quarantined candidates: the first weak reply must not block a
    later real answer from entering the table. `comment_id` is the idempotency key; PR2 chooses
    the best candidate to promote, and the partial unique index only reserves one promoted row.

    `query` is injectable so the policy tests never touch D1. The caller must have run
    `table_ready()` first; this function does not silently create a table.
    """
    query = query or d1_query
    rows = _rows(query(
        "SELECT id, comment_id, status FROM answer_acceptances "
        "WHERE comment_id=?1 LIMIT 1", [candidate["comment_id"]]))
    fields = (
        "surface", "question_key", "issue_number", "dedup_hash", "comment_id", "comment_url",
        "author_login", "author_id", "author_association", "answer_created_at", "answered_at",
        "accepted_at", "promotion_path", "observation_until", "policy_version", "rules_json",
        "structure_json", "body_sha256", "answer_snapshot", "confirmation_points",
        "confirmations_json", "reporters_json", "evidence_urls_json", "negative_reports_json",
    )
    values = [
        candidate["surface"], candidate["question_key"], candidate.get("issue_number"), None,
        candidate["comment_id"], candidate["comment_url"], candidate["author_login"],
        candidate.get("author_id"), candidate["author_association"],
        candidate["answer_created_at"], candidate["answered_at"], candidate["accepted_at"],
        candidate["promotion_path"], candidate["observation_until"], candidate["policy_version"],
        json.dumps(candidate["rules"], sort_keys=True),
        json.dumps(candidate["structure"], sort_keys=True), candidate["body_sha256"],
        candidate["answer_snapshot"], candidate["confirmation_points"],
        json.dumps(candidate["confirmations"], sort_keys=True),
        json.dumps(candidate["reporters"], sort_keys=True),
        json.dumps(candidate["evidence"], sort_keys=True),
        json.dumps(candidate["negative_reports"], sort_keys=True),
    ]
    if rows:
        assignments = ", ".join(f"{field}=?{i + 1}" for i, field in enumerate(fields))
        query(
            f"UPDATE answer_acceptances SET {assignments}, updated=datetime('now') "
            f"WHERE id=?{len(fields) + 1}",
            [*values, rows[0].get("id")])
        return "updated"
    placeholders = ", ".join(f"?{i + 1}" for i in range(len(fields)))
    query(
        f"INSERT INTO answer_acceptances ({', '.join(fields)}) VALUES ({placeholders})",
        values)
    return "inserted"


def _question_row(question_key: str, query) -> dict | None:
    rows = _rows(query(
        "SELECT issue_number, status, answer, answer_comment_id FROM questions "
        "WHERE issue_number=?1 LIMIT 1", [int(question_key)]))
    return rows[0] if rows else None


def _acceptances(question_key: str, status: str, query) -> list[dict]:
    return _rows(query(
        "SELECT id, surface, question_key, issue_number, comment_id, comment_url, "
        "answer_created_at, promotion_path, observation_until, body_sha256, "
        "confirmation_points, structure_json, evidence_urls_json, negative_reports_json "
        "FROM answer_acceptances WHERE surface='questions' AND question_key=?1 "
        "AND status=?2 ORDER BY id", [question_key, status]))


def revoke_acceptance(row: dict, reason: str, *, apply: bool, query,
                      expected_status: str = "promoted", revert_question: bool = False) -> str:
    """Revoke one acceptance row and, only for a matching pin, undo the D1 answer.

    The acceptance row is the audit trail and is never deleted. `questions` is reverted only
    when its `answer_comment_id` still equals this pin; a newer manual answer is never clobbered.
    The `WHERE status=...` clause makes a second recheck a no-op (revoke idempotence).
    """
    if not apply:
        return "would_revoke"
    query(
        "UPDATE answer_acceptances SET status='revoked', revoked_at=datetime('now'), "
        "revoked_reason=?1, last_checked_at=datetime('now'), updated=datetime('now') "
        "WHERE id=?2 AND status=?3", [reason, row.get("id"), expected_status])
    if revert_question:
        query(
            "UPDATE questions SET status='pending', answer=NULL, answer_comment_id=NULL, "
            "answered_at=NULL, updated=datetime('now') "
            "WHERE issue_number=?1 AND answer_comment_id=?2",
            [int(row.get("question_key") or 0), row.get("comment_id")])
    return "revoked"


def _mark_superseded(rows: list[dict], keep_id, *, apply: bool, query) -> int:
    count = 0
    for row in rows:
        if row.get("id") == keep_id:
            continue
        revoke_acceptance(row, "superseded", apply=apply, query=query,
                          expected_status="quarantined", revert_question=False)
        count += 1
    return count


def _d1_changes(result) -> int | None:
    """Rows affected by a D1 statement, when the transport reports it, else None.

    The REST and mcporter envelopes differ; `changes` is the one field both preserve. `None`
    means the transport did not tell us, not "zero" — a missing count must not fail a write.
    """
    try:
        first = (result.get("result") or [None])[0] if isinstance(result, dict) \
            else (result[0] if isinstance(result, list) else None)
        meta = first.get("meta") if isinstance(first, dict) else None
        if isinstance(meta, dict):
            for key in ("changes", "rows_written"):
                if key in meta:
                    return int(meta[key])
    except Exception:
        pass
    return None


def promote_candidate(candidate: dict, row: dict, *, apply: bool, query) -> dict:
    """Promote one recomputed candidate, or explain why it was not promoted.

    Conflict rule: an existing non-empty `questions.answer`, or an `answered` row whose
    `answer_comment_id` is another pin, is never overwritten. The candidate is marked
    `revoked(lost_race_to_manual_answer)` so a later daily run does not keep trying it.
    """
    question_key = str(candidate.get("question_key") or row.get("question_key") or "")
    pin = candidate.get("comment_id")
    qrow = _question_row(question_key, query) if question_key else None
    if qrow is None:
        return {"status": "skipped", "reason": "missing_questions_row",
                "question_key": question_key}
    existing_answer = str(qrow.get("answer") or "")
    existing_pin = qrow.get("answer_comment_id")
    answered = str(qrow.get("status") or "") == "answered"
    if (existing_answer and str(existing_pin) != str(pin)) or \
            (answered and str(existing_pin) != str(pin)):
        if apply:
            revoke_acceptance(row, "lost_race_to_manual_answer", apply=True, query=query,
                              expected_status="quarantined", revert_question=False)
        return {"status": "skipped", "reason": "already_answered",
                "question_key": question_key, "candidate_disposition": "revoked"}
    if not apply:
        return {"status": "would_promote", "question_key": question_key,
                "comment_id": pin, "confirmation_points": candidate.get("confirmation_points")}

    # Acceptance first: a promoted audit row with an unchanged question is recoverable and visible;
    # the reverse (questions.answer written while acceptance stays quarantined) is the half-write
    # this ordering exists to avoid. Both changes are checked when D1 reports `meta.changes`.
    acceptance = query(
        "UPDATE answer_acceptances SET status='promoted', promoted_at=datetime('now'), "
        "last_checked_at=datetime('now'), confirmation_points=?1, structure_json=?2, "
        "evidence_urls_json=?3, confirmations_json=?4, reporters_json=?5, "
        "negative_reports_json=?6, rules_json=?7, body_sha256=?8, answer_snapshot=?9, "
        "answer_created_at=?10, updated=datetime('now') WHERE id=?11 AND status='quarantined'",
        [candidate["confirmation_points"], json.dumps(candidate["structure"], sort_keys=True),
         json.dumps(candidate["evidence"], sort_keys=True),
         json.dumps(candidate["confirmations"], sort_keys=True),
         json.dumps(candidate["reporters"], sort_keys=True),
         json.dumps(candidate["negative_reports"], sort_keys=True),
         json.dumps(candidate["rules"], sort_keys=True), candidate["body_sha256"],
         candidate["answer_snapshot"], candidate["answer_created_at"], row.get("id")])
    if _d1_changes(acceptance) == 0:
        return {"status": "skipped", "reason": "acceptance_update_missed",
                "question_key": question_key}
    questions = query(
        "UPDATE questions SET status='answered', answer=?1, answer_comment_id=?2, "
        "answered_at=?3, updated=datetime('now') WHERE issue_number=?4",
        [candidate["answer_snapshot"], pin, candidate["answer_created_at"], int(question_key)])
    if _d1_changes(questions) == 0:
        # Compensating write: the audit row must not claim a promotion that did not land.
        query("UPDATE answer_acceptances SET status='quarantined', promoted_at=NULL, "
              "updated=datetime('now') WHERE id=?1 AND status='promoted'", [row.get("id")])
        return {"status": "skipped", "reason": "questions_update_missed",
                "question_key": question_key}
    _mark_superseded(_acceptances(question_key, "quarantined", query), row.get("id"),
                     apply=True, query=query)
    return {"status": "promoted", "question_key": question_key, "comment_id": pin}


def _candidate_from_row(row: dict, issue: dict, comments: list[dict],
                        trusted: set[str], *, now: datetime, probe: bool,
                        cluster_authors: list[dict] | None = None) -> dict:
    answer = next((c for c in comments if c.get("id") == row.get("comment_id")), None)
    if answer is None:
        return {"action": "ignore", "reason": "comment_deleted",
                "comment_id": row.get("comment_id"),
                "question_key": str(row.get("question_key")), "body_sha256": ""}
    ages = _account_ages(age_lookup_logins(
        answer=answer, comments=comments, trusted_logins=trusted))
    candidate = build_candidate(
        issue=issue, answer=answer, comments=comments, trusted_logins=trusted,
        account_ages=ages, cluster_authors=cluster_authors or [], now=now)
    candidate["id"] = row.get("id")
    candidate["quarantine_row"] = row
    candidate["observation_until"] = (row.get("observation_until")
                                       or candidate.get("observation_until"))
    candidate["promotion_path"] = row.get("promotion_path") or candidate.get("promotion_path")
    if probe:
        candidate["evidence"] = [probe_evidence_url(url)
                                 for url in candidate.get("evidence_urls") or []]
    candidate["promotion_ready"] = promotion_ready(candidate, now=now)
    return candidate


def _candidate_readings(candidates: list[dict]) -> str:
    return "; ".join(
        f"{c.get('comment_id')}:{c.get('confirmation_points', 0)}pt/"
        f"{structure_point_count(c)}struct/{c.get('answer_created_at', '')}"
        for c in rank_candidates(candidates))


def promote_quarantined(*, apply: bool, query=None, now: datetime | None = None) -> dict:
    """Promote at most one best candidate per question, leaving the rest auditable."""
    query = query or d1_query
    current = now or _utcnow()
    keys = [str(row.get("question_key")) for row in _rows(query(
        "SELECT DISTINCT question_key FROM answer_acceptances "
        "WHERE surface='questions' AND status='quarantined' ORDER BY question_key"))]
    stats = {"questions": 0, "promoted": 0, "skipped": 0, "no_eligible": 0, "readings": []}
    trusted = load_trusted_logins()
    bounties: list[dict] = []
    if keys:
        try:
            bounties = fetch_bounties()
        except Exception as exc:
            print(f"! could not read bounty clusters; confirming without cluster authors: {exc}",
                  file=sys.stderr)
    for key in keys:
        stats["questions"] += 1
        rows = _acceptances(key, "quarantined", query)
        try:
            issue = gh_api(f"/issues/{key}")
            comments = _sync.fetch_issue_comments(int(key))
        except Exception as exc:
            print(f"! #{key}: could not read thread: {exc}", file=sys.stderr)
            stats["skipped"] += 1
            continue
        cluster = cluster_authors_for_issue(int(key), bounties=bounties)
        candidates = [_candidate_from_row(row, issue, comments, trusted, now=current, probe=True,
                                          cluster_authors=cluster)
                      for row in rows]
        stats["readings"].append((key, _candidate_readings(candidates)))
        chosen = choose_candidate(candidates, now=current)
        if chosen is None:
            stats["no_eligible"] += 1
            continue
        result = promote_candidate(chosen, chosen["quarantine_row"], apply=apply, query=query)
        if result["status"] == "promoted" or result["status"] == "would_promote":
            stats["promoted"] += 1
        else:
            stats["skipped"] += 1
    return stats


def recheck_promoted(*, apply: bool, query=None, now: datetime | None = None) -> dict:
    """Daily revalidation of promoted answers; only deterministic failures demote."""
    query = query or d1_query
    current = now or _utcnow()
    rows = _rows(query(
        "SELECT id, surface, question_key, comment_id, answer_created_at, body_sha256, "
        "observation_until, promotion_path FROM answer_acceptances "
        "WHERE surface='questions' AND status='promoted' ORDER BY id"))
    stats = {"checked": 0, "revoked": 0, "kept": 0, "readings": []}
    trusted = load_trusted_logins()
    for row in rows:
        stats["checked"] += 1
        key = str(row.get("question_key") or "")
        try:
            issue = gh_api(f"/issues/{key}")
            comments = _sync.fetch_issue_comments(int(key))
        except Exception as exc:
            print(f"! #{key}: could not read thread: {exc}", file=sys.stderr)
            stats["kept"] += 1
            continue
        candidate = _candidate_from_row(row, issue, comments, trusted, now=current, probe=True)
        answer = next((c for c in comments if c.get("id") == row.get("comment_id")), None)
        reason = recheck_demotion_reason(
            candidate,
            current_body_sha256=str(candidate.get("body_sha256") or ""),
            comment_exists=answer is not None,
            evidence=candidate.get("evidence"),
            stored_body_sha256=str(row.get("body_sha256") or ""),
        )
        stats["readings"].append((key, reason or "kept"))
        if reason:
            revoke_acceptance(row, reason, apply=apply, query=query,
                              expected_status="promoted", revert_question=True)
            stats["revoked"] += 1
        else:
            if apply:
                query("UPDATE answer_acceptances SET last_checked_at=datetime('now'), "
                      "updated=datetime('now') WHERE id=?1 AND status='promoted'", [row.get("id")])
            stats["kept"] += 1
    return stats


def _print_decision(decision: dict, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(decision, ensure_ascii=False, indent=2, sort_keys=True))
        return
    action = decision.get("action")
    if action != "quarantine":
        print(f"{action}: {decision.get('reason')}")
        return
    print(
        f"quarantine #{decision['question_key']} comment {decision['comment_id']} "
        f"author={decision['author_login']} points={decision['confirmation_points']} "
        f"path={decision['promotion_path']} observation_until={decision['observation_until']} "
        f"promotion_ready={decision['promotion_ready']}")


_ACCOUNT_AGE_CACHE: dict[str, int] = {}


def age_lookup_logins(*, answer: dict, comments: list[dict],
                      trusted_logins: set[str]) -> set[str]:
    """Only the accounts whose age can change this answer's score.

    A 500-comment thread must not cause 500 `/users/{login}` calls. Only a **positive** intent
    comment created after the answer, by a non-bot account that is not already TRUSTED, needs an
    age lookup. Negative reports never need one; a bot/new author's age would not add points.
    """
    answer_user = answer.get("user") or {}
    answer_author_id = answer_user.get("id")
    answer_author_login = str(answer_user.get("login") or "").lower()
    answer_at = str(answer.get("created_at") or "")
    trusted = {str(x).lower() for x in trusted_logins}
    needed: set[str] = set()
    seen: set[str] = set()
    for comment in comments:
        user = comment.get("user") or {}
        login = str(user.get("login") or "")
        user_id = user.get("id")
        if not login or is_bot(user):
            continue
        if comment.get("id") == answer.get("id") or user_id == answer_author_id \
                or login.lower() == answer_author_login:
            continue
        if answer_at and str(comment.get("created_at") or "") <= answer_at:
            continue
        body = str(comment.get("body") or "")
        if _is_automated(body) or intent_of(body) != "positive":
            continue
        association = str(comment.get("author_association") or "").upper()
        if association in set(POLICY["trusted_associations"]) or login.lower() in trusted:
            continue
        if login.lower() in seen:
            continue
        seen.add(login.lower())
        needed.add(login.lower())
    return needed


def _account_ages(logins: set[str], cache: dict[str, int] | None = None) -> dict[str, int]:
    ages = cache if cache is not None else _ACCOUNT_AGE_CACHE
    for login in sorted(logins):
        if login.lower() in ages:
            continue
        try:
            user = gh_api(f"/users/{urllib.parse.quote(login)}")
        except Exception as exc:  # fail closed: unknown age is 0 points, not a free point
            print(f"! could not read account age for {login}: {exc}", file=sys.stderr)
            continue
        created = str(user.get("created_at") or "")
        try:
            born = datetime.fromisoformat(created.replace("Z", "+00:00"))
        except ValueError:
            continue
        ages[login.lower()] = max(0, (_utcnow() - born).days)
    return ages


def load_trusted_logins() -> set[str]:
    """Verified merged-lesson authors from `misakanet-ops.lesson_authors`, or empty on failure."""
    try:
        rows = _rows(d1_query_ops(
            "SELECT DISTINCT lower(login) AS login FROM lesson_authors "
            "WHERE login IS NOT NULL AND login <> ''"))
    except Exception as exc:  # fail closed: no trusted increment if the ledger cannot be read
        print(f"! could not read lesson_authors; treating no local contributor as trusted: {exc}",
              file=sys.stderr)
        return set()
    return {str(row.get("login") or "").lower() for row in rows if row.get("login")}


def _best_comment(comments: list[dict]) -> dict | None:
    """The newest non-bot, non-automated comment with some substance, for a scan/recovery run."""
    for comment in reversed(comments):
        if is_bot(comment.get("user")):
            continue
        body = str(comment.get("body") or "")
        if _is_automated(body) or len(body.strip()) < 40:
            continue
        return comment
    return None


def _process(issue: dict, comment: dict, *, apply: bool, as_json: bool,
             query=d1_query) -> dict:
    comments = _sync.fetch_issue_comments(int(issue["number"]))
    trusted = load_trusted_logins()
    ages = _account_ages(age_lookup_logins(
        answer=comment, comments=comments, trusted_logins=trusted))
    candidate = build_candidate(
        issue=issue, answer=comment, comments=comments, trusted_logins=trusted,
        account_ages=ages,
        cluster_authors=[],  # cluster corroboration is wired in PR2 with the bounty parser
    )
    _print_decision(candidate, as_json=as_json)
    if apply and candidate["action"] == "quarantine":
        outcome = write_quarantine(candidate, query=query)
        print(f"write: {outcome}")
    return candidate


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--issue", type=int, help="question issue number")
    parser.add_argument("--comment-id", type=int, help="answer comment id (default: newest)")
    parser.add_argument("--scan", action="store_true", help="scan open question issues")
    parser.add_argument("--promote", action="store_true",
                        help="promote the best eligible candidate per question")
    parser.add_argument("--recheck", action="store_true",
                        help="revalidate promoted answers and demote deterministic failures")
    parser.add_argument("--limit", type=int, default=20, help="scan cap (default 20)")
    parser.add_argument("--apply", action="store_true",
                        help="write D1 rows; default is a dry run")
    parser.add_argument("--audit", action="store_true", help="print quarantine rows")
    parser.add_argument("--json", action="store_true", help="machine-readable decision")
    args = parser.parse_args(argv)

    if (args.apply or args.promote or args.recheck) and not table_ready():
        return 0

    if args.promote or args.recheck:
        results = {}
        if args.promote:
            results["promote"] = promote_quarantined(apply=args.apply)
        if args.recheck:
            results["recheck"] = recheck_promoted(apply=args.apply)
        if args.json:
            print(json.dumps(results, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            for mode, stats in results.items():
                summary = {k: v for k, v in stats.items() if k != "readings"}
                print(f"{mode}: {json.dumps(summary, sort_keys=True)}")
                for key, reading in stats.get("readings", []):
                    print(f"  #{key}: {reading}")
        return 0

    if args.audit:
        rows = _rows(d1_query(
            "SELECT question_key, comment_id, author_login, confirmation_points, promotion_path, "
            "status, observation_until FROM answer_acceptances "
            "WHERE status='quarantined' ORDER BY id DESC LIMIT 100"))
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            print(f"{len(rows)} quarantined row(s)")
            for row in rows:
                print(f"  #{row.get('question_key')} comment={row.get('comment_id')} "
                      f"author={row.get('author_login')} points={row.get('confirmation_points')} "
                      f"until={row.get('observation_until')}")
        return 0

    if args.issue:
        issue = gh_api(f"/issues/{args.issue}")
        comments = _sync.fetch_issue_comments(args.issue)
        if args.comment_id:
            comment = next((c for c in comments if c.get("id") == args.comment_id), None)
            if comment is None:
                print(f"comment {args.comment_id} not found on #{args.issue}", file=sys.stderr)
                return 1
        else:
            comment = _best_comment(comments)
        if comment is None:
            print(f"#{args.issue}: no candidate comment", file=sys.stderr)
            return 0
        _process(issue, comment, apply=args.apply, as_json=args.json)
        return 0

    if args.scan:
        issues = _sync.fetch_question_issues(closed=False)
        done = 0
        for issue in issues:
            if done >= max(0, args.limit):
                break
            comments = _sync.fetch_issue_comments(int(issue["number"]))
            comment = _best_comment(comments)
            if comment is None:
                continue
            _process(issue, comment, apply=args.apply, as_json=args.json)
            done += 1
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
