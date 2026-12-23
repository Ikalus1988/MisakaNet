"""MisakaNet — Lesson / Node / Search. Stdlib-only agent library.

Entry point for `python -m misakanet`.

What an *installed* package can run is deliberately separated from what only a git checkout can
run. A wheel has no `search_knowledge.py` and no `scripts/` directory, so pointing a new user at
those in the first help text they see sends them to files that do not exist:

    python -m misakanet --help                  This help (installed entries + source-tree entries)
    python -m misakanet --version               Package version from installed metadata
    python -m misakanet extract [args]          Extract failure lessons from logs
    python -m misakanet heal <log|-> [--json]   Diagnose an error log via hosted lesson search
    python -m misakanet.server                  stdio MCP server
    python -m misakanet.tools.dashboard         Local telemetry dashboard
    misakanet "<error text>"                    Remote search CLI (`misakanet.cli.search`)
    misakanet tombstone validate|draft <file>   Crash-tombstone tools

Source-tree only (git checkout, not in the wheel):

    python3 search_knowledge.py "query"         Search Lessons (BM25, stdlib-only)
    python3 scripts/new_lesson.py               Create a Lesson
    python3 scripts/contribute.py               Submit via GitHub API
    python3 scripts/setup.py --check            Environment check
    python3 scripts/score_lessons.py            Quality score
    python3 scripts/referral.py                 Referral code
"""
from __future__ import annotations

import importlib.metadata
import sys

from misakanet.console import force_utf8_streams

USAGE = """MisakaNet — Lesson / Node / Search

Installed package (no repository checkout needed):
    misakanet "<error text>" [--top N] [--json]   Remote search CLI
    misakanet tombstone validate|draft <file>     Crash tombstone tools
    misakanet heal <log|-> [--json]               Diagnose an error log via hosted lesson search
    python -m misakanet.server                    stdio MCP server (run via the package)
    python -m misakanet.tools.dashboard           Local telemetry dashboard
    python -m misakanet extract [args]            Extract failure lessons from logs
    python -m misakanet --help | --version        This help / package version

Source tree only (requires a repository checkout):
    python3 search_knowledge.py "query"           Search Lessons (BM25, stdlib-only)
    python3 scripts/new_lesson.py                 Create a Lesson
    python3 scripts/contribute.py                 Submit via GitHub API
    python3 scripts/setup.py --check              Environment check
    python3 scripts/score_lessons.py              Quality score
    python3 scripts/referral.py                   Referral code

Docs: https://github.com/Ikalus1988/MisakaNet
"""


def _package_version() -> str:
    """Installed distribution version, or "unknown" in an uninstalled source checkout."""
    try:
        return importlib.metadata.version("misakanet")
    except Exception:
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    args = list(sys.argv[1:] if argv is None else argv)

    if not args or args[0] in ("-h", "--help"):
        print(USAGE)
        return 0

    first = args[0]
    if first in ("--version", "-V"):
        print(f"misakanet {_package_version()}")
        return 0

    if first == "extract":
        from misakanet.watcher import run_extract

        run_extract(args[1:])
        return 0

    if first == "heal":
        from misakanet.cli.heal import run_heal_cli

        return run_heal_cli(args[1:])

    print(f"misakanet: unknown command '{first}'", file=sys.stderr)
    print("run `python -m misakanet --help` for the list of commands", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
