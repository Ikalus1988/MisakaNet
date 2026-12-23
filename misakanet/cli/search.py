"""`misakanet "<error text>"` / `misakanet get <id|path>` — the CLI an *installed* package runs.

`pyproject.toml` used to declare `misakanet = "search_knowledge:main"`, a module that is not in the
wheel, so the command exited with `ModuleNotFoundError` (2026-09-18 review, 意见 1; #1821). This module
lives in the package and talks to the **remote** endpoint, because the in-package engine needs a repo
checkout for its corpus — a wheel has no `lessons/`.

    misakanet "database is locked"          # search by the error text you actually see
    misakanet --top 3 --json "ECONNREFUSED"
    misakanet --domain python --detail summary --kind lessons "no such table"
    misakanet get some-lesson-id            # fetch the full lesson text from the endpoint
    misakanet get lessons/core/x.md --json
    misakanet heal error.log                # extract signatures from a log, search hosted lessons
    misakanet heal - --json < error.log     # same from stdin, pure JSON report
    MISAKANET_TOKEN=mcp_… misakanet "…"     # a token lifts the anonymous limits
    MISAKANET_CLIENT_ID=<random-uuid> …     # keeps one client's history together (a key: keep it private)

`get`, `tombstone`, and `heal` are reserved as subcommands: search for one of those literal words
with `misakanet -- get` (or a longer query).

Argparse rather than a hand-rolled `sys.argv` walk: 意见 4 of the same review asked for it, and a new
entry point is the cheap place to start.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

from misakanet.console import force_utf8_streams
from misakanet.remote import RemoteError, get_lesson, search

EXIT_OK = 0
EXIT_NO_MATCH = 1
EXIT_ERROR = 2

MAX_TOP = 40
MIN_TIMEOUT = 1.0
MAX_TIMEOUT = 120.0
MAX_REFERENCE_LENGTH = 1024


def _top_value(raw: str) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("must be an integer between 1 and 40") from None
    if not 1 <= value <= MAX_TOP:
        raise argparse.ArgumentTypeError(f"must be between 1 and {MAX_TOP}")
    return value


def _timeout_value(raw: str) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("must be a number between 1 and 120 seconds") from None
    if not math.isfinite(value) or not MIN_TIMEOUT <= value <= MAX_TIMEOUT:
        raise argparse.ArgumentTypeError(f"must be between {int(MIN_TIMEOUT)} and {int(MAX_TIMEOUT)} seconds")
    return value


def _has_control_chars(text: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in text)


def _domain_value(raw: str) -> str:
    if not raw or any(ch.isspace() for ch in raw) or _has_control_chars(raw):
        raise argparse.ArgumentTypeError("must be a non-empty single token (no whitespace/control characters)")
    return raw


def _common_connection_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--token", default=os.environ.get("MISAKANET_TOKEN", ""),
                        help="Bearer token (defaults to $MISAKANET_TOKEN)")
    parser.add_argument("--client-id", default=os.environ.get("MISAKANET_CLIENT_ID", ""),
                        help="stable pseudonym for this client (defaults to $MISAKANET_CLIENT_ID)")
    parser.add_argument("--endpoint", default=os.environ.get("MISAKANET_ENDPOINT", ""),
                        help="override the endpoint (defaults to $MISAKANET_ENDPOINT or misakanet.org/mcp)")
    parser.add_argument("--timeout", type=_timeout_value, default=30.0,
                        metavar="SECONDS", help="request timeout, 1-120 seconds (default 30)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="misakanet",
        description="Search MisakaNet failure lessons by the error text you are looking at.",
        epilog="Read a lesson's full text with `misakanet get <id|path>` (also accepts --id/--path).\n"
               "`get` is a reserved subcommand; search for that literal word as `misakanet -- get`.\n"
               "Reading needs no account. A token (env MISAKANET_TOKEN) lifts the anonymous limits and "
               "unlocks the write tools; MISAKANET_CLIENT_ID is the node's key — presenting it returns "
               "that node's token, so generate a random UUID and keep it private.\n"
               "Crash tombstones: `misakanet tombstone validate <file>` (no network, no checkout) and "
               "`misakanet tombstone draft <file>` (needs a checkout).\n"
               "Error-log diagnosis: `misakanet heal <log|-> [--json]` extracts signatures and searches "
               "hosted lessons (only signatures are sent; credential-shaped lines are skipped).",
    )
    parser.add_argument("query", help="the most distinctive fragment of the error text")
    parser.add_argument("--top", type=_top_value, default=5,
                        help=f"how many lessons to show, 1-{MAX_TOP} (default 5)")
    parser.add_argument("--domain", type=_domain_value, default=None, metavar="DOMAIN",
                        help="filter by lesson domain (e.g. python, devops)")
    parser.add_argument("--detail", choices=("compact", "summary", "full"), default=None,
                        help="detail level of each result (default: endpoint default, compact)")
    parser.add_argument("--kind", choices=("all", "lessons", "evidence", "related"), default=None,
                        help="filter results by kind")
    parser.add_argument("--json", action="store_true", help="print the endpoint's payload as JSON")
    _common_connection_args(parser)
    return parser


def build_get_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="misakanet get",
        description="Fetch one MisakaNet lesson's full text by id or path.",
        epilog="A positional reference starting with `lessons/`, containing `/`, or ending in `.md` is "
               "sent as `path`; anything else is sent as `id`. Use --id/--path to force the field.",
    )
    parser.add_argument("reference", nargs="?", default=None,
                        help="lesson id (e.g. async-python) or path (e.g. lessons/core/x.md)")
    parser.add_argument("--id", dest="lesson_id", default=None, help="lesson id to fetch")
    parser.add_argument("--path", dest="lesson_path", default=None, help="lesson path to fetch")
    parser.add_argument("--json", action="store_true", help="print the endpoint's payload as JSON")
    _common_connection_args(parser)
    return parser


def _parse(parser: argparse.ArgumentParser, argv: list[str]):
    """Return (namespace, None) or (None, exit_code) — argparse errors become rc2, not tracebacks."""
    try:
        return parser.parse_args(argv), None
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_ERROR
        return None, code


def _results(payload: dict) -> list:
    for key in ("results", "lessons", "matches"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    return []


def _print_human_result(index: int, item: dict, *, detail: str | None) -> None:
    title = item.get("title") or item.get("id") or "(untitled)"
    path = item.get("path") or item.get("id") or ""
    score = item.get("score")
    suffix = f"  [{score:.3f}]" if isinstance(score, (int, float)) else ""
    print(f"{index}. {title}{suffix}")
    if path:
        print(f"   {path}")
    if detail not in ("summary", "full"):
        return
    domain = item.get("domain")
    if isinstance(domain, str) and domain:
        print(f"   domain={domain}")
    tags = item.get("tags")
    if isinstance(tags, (list, tuple)) and tags:
        print(f"   tags={', '.join(str(tag) for tag in tags if str(tag))}")
    elif isinstance(tags, str) and tags:
        print(f"   tags={tags}")
    problem = item.get("problem")
    if isinstance(problem, str) and problem:
        print(f"   problem: {problem}")
    fix = item.get("fix")
    if isinstance(fix, str) and fix:
        print(f"   fix: {fix}")


def _search_main(argv: list[str]) -> int:
    args, early = _parse(build_parser(), argv)
    if args is None:
        return early
    try:
        payload = search(args.query, top=args.top, domain=args.domain, detail=args.detail,
                         kind=args.kind, token=args.token, client_id=args.client_id,
                         endpoint_url=args.endpoint, timeout=args.timeout)
    except RemoteError as exc:
        # An unreachable endpoint is not "no results": say which one it was, and keep the exit code
        # distinct so a script can tell the difference (same 0/1/2 discipline as the installer).
        print(f"misakanet: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    results = _results(payload)
    if not results:
        if payload.get("error"):
            code = payload.get("code")
            prefix = f"misakanet: {payload['error']}"
            if code:
                prefix += f" [{code}]"
            print(prefix, file=sys.stderr)
            return EXIT_ERROR
        kind = payload.get("no_match") or payload.get("kind") or "no_match"
        print(f"no matching lesson ({kind})", file=sys.stderr)
        if not args.json:
            print("→ if this is a gap worth recording, submit it: "
                  "misakanet_submit_intake(kind=\"missing_lesson\"|\"question\")", file=sys.stderr)
        return EXIT_NO_MATCH

    if not args.json:
        for index, item in enumerate(results, 1):
            if isinstance(item, dict):
                _print_human_result(index, item, detail=args.detail)
    return EXIT_OK


def _validate_reference(value: str, flag: str = "reference") -> str | None:
    if not value or not value.strip():
        return f"{flag} must not be empty"
    if len(value) > MAX_REFERENCE_LENGTH:
        return f"{flag} is too long (max {MAX_REFERENCE_LENGTH} characters)"
    if _has_control_chars(value):
        return f"{flag} must not contain NUL or control characters"
    return None


def _get_main(argv: list[str]) -> int:
    args, early = _parse(build_get_parser(), argv)
    if args is None:
        return early

    explicit = [name for name, value in (("--id", args.lesson_id), ("--path", args.lesson_path))
                if value is not None]
    if len(explicit) > 1:
        print("misakanet get: use only one of --id or --path", file=sys.stderr)
        return EXIT_ERROR
    if explicit and args.reference is not None:
        print("misakanet get: give either a positional reference or --id/--path, not both",
              file=sys.stderr)
        return EXIT_ERROR
    reference = args.reference if args.reference is not None else (
        args.lesson_id if args.lesson_id is not None else args.lesson_path
    )
    if reference is None:
        print("misakanet get: a lesson id or path is required "
              "(usage: misakanet get <id|path> [--json])", file=sys.stderr)
        return EXIT_ERROR
    label = explicit[0] if explicit else "reference"
    problem = _validate_reference(reference, label)
    if problem:
        print(f"misakanet get: {problem}", file=sys.stderr)
        return EXIT_ERROR

    try:
        if args.lesson_id is not None:
            payload = get_lesson(id=args.lesson_id, token=args.token, client_id=args.client_id,
                                 endpoint_url=args.endpoint, timeout=args.timeout)
        elif args.lesson_path is not None:
            payload = get_lesson(path=args.lesson_path, token=args.token, client_id=args.client_id,
                                 endpoint_url=args.endpoint, timeout=args.timeout)
        else:
            payload = get_lesson(reference, token=args.token, client_id=args.client_id,
                                 endpoint_url=args.endpoint, timeout=args.timeout)
    except RemoteError as exc:
        print(f"misakanet: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if not isinstance(payload, dict):
        print("misakanet get: unexpected response from the endpoint", file=sys.stderr)
        return EXIT_ERROR
    content = payload.get("content")
    error = payload.get("error")
    if error or not isinstance(content, str):
        code = payload.get("code") or ""
        message = error or "response did not include lesson content"
        if code == "lesson_not_found" or (
            isinstance(message, str) and message.lower().startswith("lesson not found")
        ):
            print(f"misakanet get: {message}" + (f" [{code}]" if code else ""), file=sys.stderr)
            print("→ search for it first: misakanet \"<error text>\"", file=sys.stderr)
            return EXIT_NO_MATCH
        print(f"misakanet get: {message}" + (f" [{code}]" if code else ""), file=sys.stderr)
        return EXIT_ERROR

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        path = payload.get("path")
        if isinstance(path, str) and path:
            print(path)
            print()
        print(content)

    if payload.get("truncated") is True:
        returned = payload.get("content_returned")
        total = payload.get("content_length")
        counts = ""
        if returned is not None and total is not None:
            counts = f" ({returned} of {total} characters shown)"
        elif total is not None:
            counts = f" ({total} characters total)"
        url = payload.get("full_content_url")
        notice = f"misakanet: lesson output truncated{counts}"
        if isinstance(url, str) and url:
            notice += f"; full content: {url}"
        print(notice, file=sys.stderr)
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    # `misakanet tombstone …` is the crash-pipeline half of this binary and `misakanet get …`
    # reads one lesson; everything else is a search. Dispatch before argparse sees the positional
    # so `misakanet "error text"` keeps working.
    force_utf8_streams()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "get":
        return _get_main(argv[1:])
    if argv and argv[0] == "tombstone":
        from misakanet.cli.tombstone import main as tombstone_main

        return tombstone_main(argv[1:])
    if argv and argv[0] == "heal":
        from misakanet.cli.heal import run_heal_cli

        return run_heal_cli(argv[1:])
    return _search_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
