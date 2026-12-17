#!/usr/bin/env python3
"""Read-only question-bounty screening CLI (#6562).

Maintainers and night-watch agents need to answer one question about many open bounties without
reading every issue body and comment thread by hand:

    is this bounty still answerable, who has claimed/attempted it, and are the signals
    contradictory?

This script reads issue bodies and comments (GitHub REST API GET only, or an offline JSON
fixture via ``--input``), extracts Opire-style commands outside fenced/indented/HTML code, and
prints a stable Markdown table plus per-issue evidence. It never writes back to GitHub, never
posts comments, and never guesses between conflicting claimants — a conflict is labelled
``ambiguous`` with diagnostics.

Commands recognised (case-insensitive):

* ``/reward <amount>`` — adds funding to the issue; multiple rewards are summed.
* ``/try`` — someone says they are attempting the issue.
* ``/claim`` / ``/claim #<issue>`` — someone claims the issue (or names a different target).

Examples::

    python3 scripts/screen_bounties.py https://github.com/Ikalus1988/MisakaNet/issues/6562
    python3 scripts/screen_bounties.py 6562 6545 --repo Ikalus1988/MisakaNet --json
    python3 scripts/screen_bounties.py --label bounty --state open
    python3 scripts/screen_bounties.py --input fixtures/bounties.json

Exit codes: ``0`` completed a screening (including closed/unfunded/ambiguous issues); ``1`` bad
input or a read error. GITHUB_TOKEN / GH_TOKEN is optional (higher read rate limit only).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API = "https://api.github.com"
WEB = "https://github.com"
DEFAULT_REPO = "Ikalus1988/MisakaNet"
USER_AGENT = "MisakaNet-BountyScreening/1.0"

# Commands are matched only on visible Markdown text (see :func:`visible_text`). The leading
# negative lookbehind keeps URL paths such as ``/try-this`` or ``https://x/y/reward`` out.
REWARD_RE = re.compile(r"(?<![\w/])/reward\s+\$?([0-9][0-9,]*(?:\.\d+)?)\b", re.I)
TRY_RE = re.compile(r"(?<![\w/])/try\b", re.I)
CLAIM_RE = re.compile(r"(?<![\w/])/claim(?:\s*#(\d+))?\b", re.I)

_FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})(.*)$")
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_DETAILS = re.compile(r"<details\b.*?</details\s*>", re.I | re.S)
_CODE_BLOCK_TAGS = re.compile(
    r"<(?:code|pre|script|style)\b[^>]*>.*?</(?:code|pre|script|style)\s*>", re.I | re.S
)
_INLINE_CODE = re.compile(r"(`+)(?:.+?)\1", re.S)
_HTML_TAG = re.compile(r"<[^>]{1,200}>")
_LINK_NEXT = re.compile(r"<([^>]+)>\s*;\s*rel=\"next\"")
TARGET_RE = re.compile(r"^(?:([^/]+)/([^#\s]+))?#?(\d+)/?$")


class ScreenError(Exception):
    """A user-facing read/input error; main() turns it into a clean message, not a traceback."""


# ── reading commands from Markdown ───────────────────────────────────────────────────────────────


def visible_text(markdown: str) -> str:
    """The Markdown text a human reads as command-capable, with quotations removed.

    Four shapes must not count as a command:

    * HTML ``<details>`` blocks and ``<code>``/``<pre>`` tags — every issue carries Opire's banner
      with an example ``/reward``, ``/try`` and ``/claim``; counting it would make every issue look
      funded and claimed;
    * HTML comments — invisible on the rendered issue;
    * fenced code blocks (``` or ~~~), including ones a contributor pasted as a log or template;
    * indented code blocks (a tab or four spaces) and inline code spans.
    """
    text = (markdown or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _DETAILS.sub(" ", text)
    text = _COMMENT.sub(" ", text)
    text = _CODE_BLOCK_TAGS.sub(" ", text)

    kept: list[str] = []
    fence_char = ""
    fence_len = 0
    for line in text.splitlines():
        fence = _FENCE.match(line)
        if fence:
            marker = fence.group(1)
            if not fence_char:
                fence_char, fence_len = marker[0], len(marker)
                continue
            if marker[0] == fence_char and len(marker) >= fence_len and not fence.group(2).strip():
                fence_char, fence_len = "", 0
                continue
        if fence_char:
            continue
        if line.startswith("\t") or line.startswith("    "):
            continue
        kept.append(line)
    text = "\n".join(kept)
    text = _INLINE_CODE.sub(" ", text)
    return _HTML_TAG.sub(" ", text)


def _author_of(obj: dict[str, Any]) -> str:
    """Best-effort login from GitHub-API, fixture, or nested author shapes."""
    user = obj.get("user")
    if isinstance(user, dict) and user.get("login"):
        return str(user["login"])
    author = obj.get("author")
    if isinstance(author, dict):
        for key in ("login", "name"):
            if author.get(key):
                return str(author[key])
    elif isinstance(author, str) and author:
        return author
    for key in ("author_login", "login", "user_login"):
        if obj.get(key):
            return str(obj[key])
    return "<unknown>"


def _comment_ref(index: int, comment: dict[str, Any]) -> str:
    ref = f"comment #{index}"
    if comment.get("id") is not None:
        ref += f" (id={comment['id']})"
    return ref


def extract_evidence(markdown: str, *, author: str, ref: str, url: str | None = None,
                     comment_id: Any = None) -> list[dict[str, Any]]:
    """Extract reward/try/claim commands from one body/comment, with its provenance."""
    found: list[dict[str, Any]] = []
    for line in visible_text(markdown).splitlines():
        excerpt = line.strip()
        if not excerpt:
            continue
        for match in REWARD_RE.finditer(line):
            raw = match.group(1).replace(",", "")
            amount = float(raw)
            found.append({
                "kind": "reward",
                "author": author,
                "amount_usd": amount,
                "target_issue": None,
                "source": ref,
                "comment_id": comment_id,
                "url": url,
                "excerpt": excerpt[:240],
            })
        for _ in TRY_RE.finditer(line):
            found.append({
                "kind": "try",
                "author": author,
                "amount_usd": None,
                "target_issue": None,
                "source": ref,
                "comment_id": comment_id,
                "url": url,
                "excerpt": excerpt[:240],
            })
        for match in CLAIM_RE.finditer(line):
            target = int(match.group(1)) if match.group(1) else None
            found.append({
                "kind": "claim",
                "author": author,
                "amount_usd": None,
                "target_issue": target,
                "source": ref,
                "comment_id": comment_id,
                "url": url,
                "excerpt": excerpt[:240],
            })
    return found


# ── pure analysis ────────────────────────────────────────────────────────────────────────────────


def _parse_issue_number(obj: dict[str, Any]) -> int | None:
    for key in ("number", "issue_number"):
        if obj.get(key) is not None:
            try:
                return int(obj[key])
            except (TypeError, ValueError):
                pass
    for key in ("html_url", "url"):
        value = obj.get(key)
        if isinstance(value, str) and "/issues/" in value:
            parsed = parse_issue_url(value)
            if parsed:
                return parsed[2]
    return None


def _normalise_comments(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, dict) and "comments" in raw:
        raw = raw["comments"]
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw:
        if isinstance(entry, str):
            out.append({"body": entry})
        elif isinstance(entry, dict):
            out.append(entry)
    return out


def normalise_issue(raw: dict[str, Any], default_repo: str = DEFAULT_REPO) -> dict[str, Any]:
    """Turn either a GitHub issue object or an offline fixture entry into one canonical shape."""
    issue = dict(raw)
    if isinstance(issue.get("issue"), dict):          # {"issue": {...}, "comments": [...]}
        nested = dict(issue["issue"])
        if ("comments" in issue and "comments" in nested
                and not isinstance(nested["comments"], list)):
            nested["comments"] = issue["comments"]
        issue = nested

    repo = str(issue.get("repo") or default_repo)
    number = _parse_issue_number(issue)
    html_url = issue.get("html_url") or issue.get("url")
    if not isinstance(html_url, str) or "/issues/" not in html_url:
        html_url = f"{WEB}/{repo}/issues/{number}" if number is not None else ""
    if number is None and html_url:
        parsed = parse_issue_url(html_url)
        if parsed:
            repo = f"{parsed[0]}/{parsed[1]}"
            number = parsed[2]
    if number is None:
        raise ScreenError("issue fixture has no issue number or GitHub issue URL")

    state = str(issue.get("state") or ("closed" if issue.get("closed") else "open")).lower()
    state_reason = str(issue.get("state_reason") or "").lower()
    closed = (
        bool(issue.get("closed"))
        or state in ("closed", "resolved")
        or state_reason in ("completed", "not_planned", "closed")
    )
    return {
        "number": number,
        "repo": repo,
        "url": html_url,
        "title": str(issue.get("title") or ""),
        "body": str(issue.get("body") or ""),
        "body_author": (
            _author_of(issue) if any(k in issue for k in ("user", "author")) else "<issue>"
        ),
        "state": "closed" if closed else "open",
        "state_reason": state_reason or None,
        "closed": closed,
        "comments": _normalise_comments(issue.get("comments")),
    }


def analyse_issue(raw: dict[str, Any], default_repo: str = DEFAULT_REPO) -> dict[str, Any]:
    """All judgement as a pure function over one normalised issue (no network, no disk)."""
    issue = normalise_issue(raw, default_repo)
    number = issue["number"]
    evidence: list[dict[str, Any]] = []
    evidence.extend(extract_evidence(
        issue["body"], author=issue["body_author"], ref="issue body", url=issue["url"],
    ))
    for index, comment in enumerate(issue["comments"], start=1):
        evidence.extend(extract_evidence(
            str(comment.get("body") or comment.get("body_text") or ""),
            author=_author_of(comment),
            ref=_comment_ref(index, comment),
            url=comment.get("html_url") or comment.get("url"),
            comment_id=comment.get("id"),
        ))

    rewards = [e for e in evidence if e["kind"] == "reward"]
    attempts = [e for e in evidence if e["kind"] == "try"]
    claims = [e for e in evidence if e["kind"] == "claim"]

    # A /claim with an explicit #N only claims this issue when N matches. A mismatch is a
    # contradictory signal, recorded rather than silently discarded.
    mismatched_claims = [c for c in claims if c["target_issue"] is not None
                         and c["target_issue"] != number]
    valid_claims = [c for c in claims if c["target_issue"] in (None, number)]

    def unique_authors(entries: list[dict[str, Any]]) -> list[str]:
        seen: list[str] = []
        for entry in entries:
            if entry["author"] not in seen:
                seen.append(entry["author"])
        return seen

    claimants = unique_authors(valid_claims)
    attempters = unique_authors(attempts)
    total_rewards = round(sum(float(r["amount_usd"] or 0) for r in rewards), 2)

    diagnostics: list[str] = []
    if mismatched_claims:
        targets = ", ".join(f"#{c['target_issue']}" for c in mismatched_claims)
        diagnostics.append(
            f"claim_target_mismatch: /claim names {targets}, not #{number} "
            f"({', '.join(c['source'] for c in mismatched_claims)})"
        )
    if len(claimants) > 1:
        diagnostics.append(
            f"multiple_claimants: {', '.join(claimants)} — conflicting claims, do not pick a side"
        )
    if len(attempters) > 1:
        diagnostics.append(
            f"multiple_attempts: {', '.join(attempters)} — more than one /try, "
            "competition needs review"
        )
    outsiders = [a for a in attempters if a not in claimants]
    if claimants and outsiders:
        diagnostics.append(
            f"claim_vs_attempt_conflict: claimed by {', '.join(claimants)} but attempted by "
            f"{', '.join(outsiders)}"
        )
    if any(c["target_issue"] is None for c in valid_claims):
        diagnostics.append("claim_without_target: /claim did not name an issue number")

    ambiguous = any(
        d.startswith(("claim_target_mismatch", "multiple_claimants", "multiple_attempts",
                      "claim_vs_attempt_conflict"))
        for d in diagnostics
    )
    if issue["closed"]:
        status = "closed"
    elif ambiguous:
        status = "ambiguous"
    elif claimants:
        status = "claimed"
    elif attempters:
        status = "attempted"
    else:
        status = "available"

    return {
        "issue": number,
        "repo": issue["repo"],
        "url": issue["url"],
        "title": issue["title"],
        "state": issue["state"],
        "state_reason": issue["state_reason"],
        "funding_status": "funded" if total_rewards > 0 else "unfunded",
        "rewards_usd": total_rewards,
        "claimants": claimants,
        "attempters": attempters,
        "rewards": rewards,
        "attempts": attempts,
        "claims": claims,
        "evidence": evidence,
        "ambiguous": ambiguous,
        "diagnostics": diagnostics,
        "status": status,
        "verdict": status.upper(),
    }


# ── read-only GitHub API client ──────────────────────────────────────────────────────────────────


def parse_issue_url(url: str) -> tuple[str, str, int] | None:
    match = re.match(
        r"^https?://github\.com/([^/\s]+)/([^/\s]+)/issues/(\d+)(?:[/?#].*)?$",
        url.strip(),
    )
    if not match:
        return None
    return match.group(1), match.group(2), int(match.group(3))


def parse_target(target: str, default_repo: str = DEFAULT_REPO) -> tuple[str, str, int]:
    target = target.strip()
    parsed = parse_issue_url(target)
    if parsed:
        return parsed
    match = TARGET_RE.match(target)
    if not match:
        raise ScreenError(f"not a GitHub issue URL or number: {target!r}")
    repo = f"{match.group(1)}/{match.group(2)}" if match.group(1) else default_repo
    if "/" not in repo:
        raise ScreenError(f"invalid repository (expected OWNER/REPO): {repo!r}")
    owner, name = repo.split("/", 1)
    return owner, name, int(match.group(3))


def _get_json(url: str, timeout: float) -> tuple[Any, dict[str, str]]:
    """The single network primitive: an explicit HTTP GET, never a write method."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
            response_headers = {k.lower(): v for k, v in response.headers.items()}
            return payload, response_headers
    except urllib.error.HTTPError as exc:
        raise ScreenError(f"GitHub GET {url} failed: HTTP {exc.code} {exc.reason}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ScreenError(f"GitHub GET {url} failed: {exc}") from None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ScreenError(f"GitHub GET {url} returned invalid JSON: {exc}") from None


def _get_list(url: str, timeout: float, limit: int | None = None) -> list[dict[str, Any]]:
    """Follow GitHub's Link rel=next pages; every request remains a GET."""
    items: list[dict[str, Any]] = []
    next_url: str | None = url
    seen: set[str] = set()
    while next_url and next_url not in seen:
        seen.add(next_url)
        page, headers = _get_json(next_url, timeout)
        if not isinstance(page, list):
            raise ScreenError(f"GitHub GET {next_url} did not return a list")
        items.extend(item for item in page if isinstance(item, dict))
        if limit is not None and len(items) >= limit:
            return items[:limit]
        match = _LINK_NEXT.search(headers.get("link", ""))
        next_url = urllib.parse.urljoin(next_url, match.group(1)) if match else None
    return items


def fetch_issue(owner: str, repo: str, number: int, timeout: float) -> dict[str, Any]:
    base = f"{API}/repos/{owner}/{repo}/issues/{number}"
    issue, _headers = _get_json(base, timeout)
    if not isinstance(issue, dict):
        raise ScreenError(f"GitHub GET {base} did not return an issue object")
    comments = _get_list(f"{base}/comments?per_page=100", timeout)
    merged = dict(issue)
    merged["comments"] = comments
    merged.setdefault("repo", f"{owner}/{repo}")
    return merged


def fetch_labelled_issues(owner: str, repo: str, label: str, state: str, timeout: float,
                          limit: int) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode({"labels": label, "state": state, "per_page": 100})
    url = f"{API}/repos/{owner}/{repo}/issues?{query}"
    raw_issues = _get_list(url, timeout, limit=limit)
    out: list[dict[str, Any]] = []
    for issue in raw_issues:
        if issue.get("pull_request"):
            continue
        number = int(issue["number"])
        # The list endpoint omits comments; fetch the thread for the same issue object.
        issue = dict(issue)
        issue["repo"] = f"{owner}/{repo}"
        issue["comments"] = _get_list(
            f"{API}/repos/{owner}/{repo}/issues/{number}/comments?per_page=100", timeout
        )
        out.append(issue)
    return out


# ── input and rendering ──────────────────────────────────────────────────────────────────────────


def issues_from_fixture(path: Path, default_repo: str) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ScreenError(f"cannot read --input {path}: {exc}") from None
    except json.JSONDecodeError as exc:
        raise ScreenError(f"--input {path} is not valid JSON: {exc}") from None
    if isinstance(payload, list):
        raw_issues = payload
    elif isinstance(payload, dict) and isinstance(payload.get("issues"), list):
        raw_issues = payload["issues"]
    elif isinstance(payload, dict) and isinstance(payload.get("issue"), dict):
        merged = dict(payload["issue"])
        merged.setdefault("comments", payload.get("comments", []))
        raw_issues = [merged]
    elif isinstance(payload, dict):
        raw_issues = [payload]
    else:
        raise ScreenError("--input JSON must be an object or a list of issue fixtures")
    out = []
    for raw in raw_issues:
        if not isinstance(raw, dict):
            raise ScreenError("every issue fixture must be a JSON object")
        item = dict(raw)
        item.setdefault("repo", default_repo)
        out.append(item)
    return out


def _format_usd(amount: float) -> str:
    if float(amount).is_integer():
        return f"${int(amount)}"
    return f"${amount:.2f}"


def _escape_cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render_markdown(results: list[dict[str, Any]]) -> str:
    lines = [
        "# Question-bounty screening",
        "",
        f"Read-only summary of {len(results)} issue(s). Ambiguous = conflicting claims/attempts; "
        "do not pick a side without manual review.",
        "",
        "| Issue | Amount | Claimants | Status | Evidence |",
        "|---|---|---|---|---|",
    ]
    for result in results:
        claimants = ", ".join(result["claimants"]) or "—"
        evidence_summary = ", ".join(
            f"{e['kind']}:{e['author']}@{e['source']}" for e in result["evidence"]
        ) or "—"
        lines.append(
            f"| #{result['issue']} | {_format_usd(result['rewards_usd'])} | "
            f"{_escape_cell(claimants)} | {result['verdict']} | "
            f"{_escape_cell(evidence_summary)} |"
        )
    lines.append("")
    for result in results:
        lines.append(f"## #{result['issue']} — {result['title'] or '(untitled)'}")
        lines.append(f"- URL: {result['url']}")
        lines.append(f"- State: {result['state']}"
                     + (f" ({result['state_reason']})" if result.get("state_reason") else ""))
        lines.append(f"- Funding: {result['funding_status']} "
                     f"({_format_usd(result['rewards_usd'])} USD from "
                     f"{len(result['rewards'])} reward(s))")
        lines.append(f"- Claimants: {', '.join(result['claimants']) or '—'}")
        lines.append(f"- Attempters: {', '.join(result['attempters']) or '—'}")
        lines.append(f"- Status: **{result['status']}** (ambiguous: {result['ambiguous']})")
        if result["diagnostics"]:
            lines.append("- Diagnostics:")
            lines.extend(f"  - {item}" for item in result["diagnostics"])
        else:
            lines.append("- Diagnostics: none")
        if result["evidence"]:
            lines.append("- Evidence comments:")
            for entry in result["evidence"]:
                amount = f" {_format_usd(entry['amount_usd'])}" if entry["kind"] == "reward" else ""
                target = ""
                if entry["kind"] == "claim" and entry["target_issue"]:
                    target = f" -> #{entry['target_issue']}"
                link = f" ({entry['url']})" if entry.get("url") else ""
                lines.append(
                    f"  - {entry['kind']}{amount}{target}: {entry['author']} — "
                    f"{entry['source']}{link} — `{_escape_cell(entry['excerpt'])}`"
                )
        else:
            lines.append("- Evidence comments: none")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_json(results: list[dict[str, Any]]) -> str:
    payload = {
        "count": len(results),
        "ambiguous": sum(1 for r in results if r["ambiguous"]),
        "results": results,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def screen_from_input(path: Path, default_repo: str) -> list[dict[str, Any]]:
    return [analyse_issue(raw, default_repo) for raw in issues_from_fixture(path, default_repo)]


# ── CLI ──────────────────────────────────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only screening of question-bounty funding/claim state "
                    "(GitHub GET or --input).",
    )
    parser.add_argument("targets", nargs="*", help="GitHub issue URL(s) or issue number(s)")
    parser.add_argument("--input", type=Path, help="offline JSON fixture instead of GitHub API")
    parser.add_argument(
        "--repo", default=DEFAULT_REPO, help=f"OWNER/REPO (default: {DEFAULT_REPO})"
    )
    parser.add_argument("--label", help="screen issues carrying this label (online only)")
    parser.add_argument("--state", default="open", help="state for --label (default: open)")
    parser.add_argument(
        "--limit", type=int, default=50, help="maximum issues for --label (default: 50)"
    )
    parser.add_argument(
        "--timeout", type=float, default=20.0, help="HTTP timeout seconds (default: 20)"
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit structured JSON")
    return parser


def run(args: argparse.Namespace) -> list[dict[str, Any]]:
    if args.input is not None:
        if args.targets or args.label:
            raise ScreenError("--input cannot be combined with issue targets or --label")
        return screen_from_input(args.input, args.repo)

    if not re.match(r"^[^/\s]+/[^/\s]+$", args.repo):
        raise ScreenError(f"invalid --repo (expected OWNER/REPO): {args.repo!r}")

    raw_issues: list[dict[str, Any]] = []
    if args.targets:
        for target in args.targets:
            owner, repo, number = parse_target(target, args.repo)
            raw_issues.append(fetch_issue(owner, repo, number, args.timeout))
    elif args.label:
        if args.limit < 1:
            raise ScreenError("--limit must be >= 1")
        owner, repo = args.repo.split("/", 1)
        raw_issues = fetch_labelled_issues(
            owner, repo, args.label, args.state, args.timeout, args.limit
        )
    else:
        raise ScreenError("give at least one issue URL/number, --label, or --input FILE")

    return [analyse_issue(raw, args.repo) for raw in raw_issues]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        results = run(args)
    except ScreenError as exc:
        print(f"[Error] {exc}", file=sys.stderr)
        return 1
    output = render_json(results) if args.as_json else render_markdown(results)
    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
