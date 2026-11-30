#!/usr/bin/env python3
"""UTF-8 output that does not depend on the codec the console happens to advertise.

One helper, one job: make a script's own output survive a host console that is not UTF-8.

Why this exists (2026-11-30)
----------------------------
Nearly every report in this repository starts its lines with ✅ or ❌. A Windows console reports
cp936 (GBK), where `print` raises `UnicodeEncodeError` on the first of them. Measured on a Windows
host, on a checkout that was fine:

    scripts/doctor.py            UnicodeEncodeError: 'gbk' codec can't encode character '\\u2705'
    scripts/sync_lesson_count.py UnicodeEncodeError: 'gbk' codec can't encode character '\\u2705'

The symptom reads as "the repository is broken" — the exit code is 1, which is exactly what a
*failed check* returns — while the truth is that the script died printing its own verdict. CI never
saw it, because the runner is UTF-8. That is a property of the runner, not of the script, and the
whole point of this module is to stop depending on it.

``scripts/seo_probe.py`` and ``scripts/seo_watch.py`` were fixed the same way on the same day. This
module is where that copy-paste now lives, so the next script does not grow a fifth copy of it.

The other half of the same defect is *decoding* what a child process printed.
``subprocess.run(..., text=True)`` decodes with the locale codec, so a UTF-8 child's output dies in
the reader thread — and an exception in the reader thread does not reach the caller: ``returncode``
still comes back 0 and the output is gone. Measured 2026-11-30, that made a monitor print "all
pass" while the probe's findings had been thrown away. A verdict that survives its own output being
lost is the exact shape of failure this repository keeps finding, so ``utf8_env()`` is the
matching child-side half: it pins the child's own output codec to UTF-8 as well.
"""
from __future__ import annotations

import os
import sys

__all__ = ["force_utf8_streams", "utf8_env"]


def force_utf8_streams(streams: object = None) -> None:
    """Reconfigure ``stdout``/``stderr`` to UTF-8, whatever the locale says.

    ``streams`` defaults to this process's two standard streams; passing an explicit iterable is
    what the tests use to drive a stand-in. Reconfiguring is cheap and idempotent, and on Linux
    (already UTF-8) it changes nothing.
    """
    targets = (sys.stdout, sys.stderr) if streams is None else streams
    for stream in targets:
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):     # pragma: no cover - exotic stdout wrappers
            pass


def utf8_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """A child-process environment whose output codec is UTF-8.

    A child started with a piped stdout inherits the *locale* codec, not the parent's — so a
    parent that has reconfigured its own streams still gets a child that dies on its first ✅.
    ``PYTHONIOENCODING`` covers the child; ``encoding="utf-8", errors="replace"`` on the
    ``subprocess.run`` call covers the bytes coming back. Both halves are needed: the first stops
    the child from dying, the second stops this process from dying while reading the child.
    """
    env = dict(os.environ if base is None else base)
    env["PYTHONIOENCODING"] = "utf-8"
    return env
