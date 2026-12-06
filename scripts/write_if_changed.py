#!/usr/bin/env python3
"""Write a tracked text file only when its content really changed, in the checkout's own endings.

Why this exists (2026-12-05)
----------------------------
Three generators in this repository rewrote a tracked file on every run with no content change, and
the resulting dirt is invisible in review because `git diff` shows the whole file:

    $ python scripts/update_lessons_json.py && git diff --numstat data/lessons.json
    39203   39203   data/lessons.json        ← zero content difference

The cause is a pair of translations that cannot both be right:

* `Path.write_text(...)` with no `newline=` translates `\\n` to `os.linesep`. On Windows that means
  CRLF, so on a `core.autocrlf=false` checkout — where the index **and** the working tree are LF —
  the file comes back dirty with identical content.
* `newline="\\n"` fixes that and breaks the other setting: under `core.autocrlf=true` the working
  tree is CRLF, so writing LF leaves a file whose blob hash equals `HEAD:` while `git status`
  reports ` M`. That is #6216.

And `git clone` sets `core.autocrlf=true` on Windows **even when the source repository says false**
(measured: the test sandbox clones this repository and gets CRLF while the developer checkout is LF),
so a single repository can be regenerated under both settings depending on where it runs.

So there is no correct translation. There is only "do not write when nothing changed", which is what
this module provides: read the file as it is (`newline=""` keeps `\\r\\n` as two characters), match
the payload's endings to it, compare, and write nothing when equal.

Usage
-----
    from scripts.write_if_changed import write_if_changed
    write_if_changed(path, text)

`atomic_write` in `scripts/update_lessons_json.py` keeps its own copy of the comparison because it
also does the temp-file-and-rename dance; this module is for the plain writes, which are the ones
that dirtied the tree.
"""
from __future__ import annotations

from pathlib import Path


def _matches_checkout(payload: str, existing: str) -> str:
    """The payload re-expressed in the line endings `existing` uses.

    A file whose CRLF count is at least half its line count is a CRLF checkout. The ratio rather than
    a strict equality because a file can end with one unconverted final line; the point is to pick a
    side, not to be exact about a trailing byte.
    """
    normalised = payload.replace("\r\n", "\n")
    if existing.count("\r\n") > existing.count("\n") // 2:
        return normalised.replace("\n", "\r\n")
    return normalised


def _auto_crlf(path: Path) -> bool | None:
    """Whether this checkout translates line endings on checkout (`core.autocrlf`).

    This is the signal that separates the two states `git ls-files --eol` reports identically:

        i/lf    w/crlf   ← normal on an `autocrlf=true` checkout (CRLF is what git checked out)
        i/lf    w/crlf   ← wrong on an `autocrlf=false` checkout (the file was written CRLF)

    Both print `i/lf w/crlf`; only the config says which one is a defect. Without it, "force the
    index's endings" rewrites every CRLF file on every `autocrlf=true` checkout — measured
    2026-12-06 in a throwaway repo: a file that was already exactly what git checked out came back
    `write_if_changed(...) is True` and was left as LF in a CRLF checkout.

    `None` means git could not say (no git on PATH, not a repository), in which case the caller
    falls back to matching the working tree — the behaviour this module had before `_committed_endings`
    existed, which is the safe direction when nothing can be verified.

    `input` answers **False**: it converts on *commit*, not on checkout, so the working tree is what
    the platform would have written and a wrongly-CRLF file still has to be repaired.
    """
    try:
        import subprocess
        out = subprocess.run(
            ["git", "config", "--get", "core.autocrlf"],
            cwd=path.parent if path.parent.exists() else None,
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        ).stdout.strip().lower()
    except OSError:                                      # pragma: no cover - no git on PATH
        return None
    if out in ("true", "1", "yes", "on"):
        return True
    # `input` is **not** "this checkout translates": it converts CRLF → LF when committing, and
    # leaves the working tree alone. Treating it as translating killed the repair branch for every
    # checkout that sets it (a common setting on macOS and Linux): a file a previous run had written
    # CRLF would compare equal, nothing would be written, and `git diff` would stay silent while the
    # CRLF gate failed on the Linux legs — the #6216 shape, for the population most likely to hit it.
    if out in ("false", "input", "0", "no", "off"):
        return False
    return None                                          # unset (git's default is platform-dependent)


def _committed_endings(path: Path) -> str | None:
    """`"lf"` / `"crlf"` for what `HEAD:` holds, or None when git cannot say.

    The reason this exists: matching the *working tree* is only right when the working tree agrees
    with what is committed. Measured 2026-12-05 — `lessons/index.md` had been written as CRLF by an
    earlier run of the same generator, so a later run faithfully reproduced CRLF, and the CRLF gate
    failed on all three Linux legs. "Preserve what is there" cannot repair a file that is already
    wrong; only the index can say which side is wrong.
    """
    try:
        import subprocess
        out = subprocess.run(
            ["git", "ls-files", "--eol", "--", str(path)],
            cwd=path.parent if path.parent.exists() else None,
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        ).stdout.strip()
    except OSError:                                      # pragma: no cover - no git on PATH
        return None
    if not out:
        return None                                      # untracked: nothing to be faithful to
    first = out.split()[0] if out.split() else ""
    if first == "i/lf":
        return "lf"
    if first == "i/crlf":
        return "crlf"
    return None                                          # `i/-text` (binary) or unknown


def write_if_changed(path: Path | str, text: str, *, encoding: str = "utf-8") -> bool:
    """Write `text` to `path` unless the file already holds it. Returns True when it wrote.

    An unreadable or differently-encoded file is treated as "differs": refusing to write because a
    comparison could not be made would be the same class of defect in the other direction.
    """
    target = Path(path)
    existing: str | None = None
    try:
        with open(target, "r", encoding=encoding, newline="") as probe:
            existing = probe.read()
    except (OSError, UnicodeDecodeError):
        existing = None

    if existing is not None:
        # What the index holds wins over what the working tree happens to contain — **but only when
        # the checkout is not translating line endings**. Under `core.autocrlf=true` the working tree
        # is CRLF *because git put it there*, so forcing the index's LF would rewrite a file that was
        # already right, on every single run.
        committed = _committed_endings(target)
        translating = _auto_crlf(target)
        if committed == "lf" and translating is not True:
            text = text.replace("\r\n", "\n")
        elif committed == "crlf" and translating is not True:
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        else:
            text = _matches_checkout(text, existing)
        if existing == text:
            return False

    target.parent.mkdir(parents=True, exist_ok=True)
    # `newline=""` writes the string as given: the endings were already matched above, and asking
    # the platform to translate them again is what created the defect.
    with open(target, "w", encoding=encoding, newline="") as handle:
        handle.write(text)
    return True
