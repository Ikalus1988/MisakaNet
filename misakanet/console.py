#!/usr/bin/env python3
"""Make a report printable no matter which codec the host console advertises.

The package-side twin of ``scripts/console_utf8.py``, and there are two files rather than one
import on purpose: this module ships **inside the wheel**, where ``scripts/`` does not exist, and
``scripts/console_utf8.py`` has to stay importable when a *script* is copied into a sandbox with no
package installed (three harnesses in this repository do exactly that, and one of them —
``gate_mutation_audit``'s secret-scan control — would otherwise credit a scanner that died on
import). Neither unit can import the other. ``tests/test_console_guards.py`` pins that the two agree
on what they do, so the pair cannot drift.

Why the package needs it at all: the installed ``misakanet`` command reports with ✅/❌/⚠️ and emoji,
and a Windows console reports cp936, where ``print`` raises ``UnicodeEncodeError`` on the first of
them. The exit code that falls out is 1 — the same code a *failed search* returns.

Call it at the top of an entry point (``main()`` or the ``__main__`` block), never at import time: a
module that reconfigures the host's streams merely by being imported breaks a caller's capture, and
most of these modules are imported by tests and by the MCP server.
"""
from __future__ import annotations

import os
import sys

__all__ = ["force_utf8_streams", "utf8_env"]


def force_utf8_streams(streams: object = None) -> None:
    """Pin ``stdout``/``stderr`` to UTF-8, whatever the locale says.

    ``streams`` defaults to this process's two standard streams; tests pass a stand-in. Cheap and
    idempotent, and a no-op on a platform that is already UTF-8.
    """
    targets = (sys.stdout, sys.stderr) if streams is None else streams
    for stream in targets:
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):        # pragma: no cover - exotic stdout wrappers
            pass


def utf8_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """A child-process environment whose output codec is UTF-8.

    The child half of the same decision: a Python child started with a piped stdout inherits the
    *locale* codec, not the parent's, so a parent that has fixed its own streams still gets a child
    that dies printing its first ✅. Pair with ``encoding="utf-8", errors="replace"`` on the
    ``subprocess`` call — the first stops the child dying, the second stops this process dying while
    reading it.
    """
    env = dict(os.environ if base is None else base)
    env["PYTHONIOENCODING"] = "utf-8"
    return env
