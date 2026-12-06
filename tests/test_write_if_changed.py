#!/usr/bin/env python3
"""`write_if_changed` is the reason a generator can run without dirtying a checkout (#6266).

Why this file exists
--------------------
`scripts/write_if_changed.py` shipped on 2026-12-05 as the fix for #6216's family — and by 2026-12-06
it was the single most load-bearing helper in `scripts/`: five tracked-file writes were routed
through it in one pass (BASELINE 21 → 16), and every future cleanup will route more. **It had no
test at all.** A helper whose whole job is "be a no-op" is exactly the kind whose failure is
invisible: if it writes when nothing changed, the checkout goes dirty, and the reviewer sees a
39,203-line `data/lessons.json` diff that looks like a real change.

What is asserted
----------------
The two failures that actually happen, one per checkout setting this project has:

* **identical content must not be written at all** — the file's bytes stay byte-identical and the
  return value says `False`, so a caller can tell "nothing happened" from "I rewrote it";
* **a real change must be written with the endings the checkout uses**, so `autocrlf=true` and
  `autocrlf=false` cannot disagree about the same payload.

The line-ending half is asserted on **bytes**, not on the decoded string: `Path.read_text()` folds
`\\r\\n` and would happily call a CRLF rewrite "unchanged", which is the exact blindness #6216 was.

Git is deliberately unavailable to these tests. `_committed_endings` returns `None` when
`git ls-files` says nothing — which is also the only path a caller has when git is not installed —
so the fallback ("match what is on disk") is what is exercised here. The committed-endings branch is
measured separately against a real repository at the bottom of this file.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts.write_if_changed import _matches_checkout, write_if_changed  # noqa: E402


# ── the no-op guarantee ─────────────────────────────────────────────────────────────────────────

def test_identical_content_is_not_written(tmp_path):
    """Return False and leave the mtime alone — the caller is told nothing happened."""
    target = tmp_path / "same.txt"
    target.write_bytes(b"alpha\nbeta\n")
    before = target.stat().st_mtime_ns

    assert write_if_changed(target, "alpha\nbeta\n") is False
    assert target.read_bytes() == b"alpha\nbeta\n"
    assert target.stat().st_mtime_ns == before, "the file was rewritten with identical content"


def test_a_real_change_is_written_and_reported(tmp_path):
    target = tmp_path / "changed.txt"
    target.write_bytes(b"old\n")

    assert write_if_changed(target, "new\n") is True
    assert target.read_bytes() == b"new\n"


# ── the line-ending guarantee, asserted on bytes ────────────────────────────────────────────────

def test_a_crlf_checkout_keeps_crlf(tmp_path):
    """`autocrlf=true`: the working tree is CRLF, so the payload must be written as CRLF."""
    target = tmp_path / "crlf.txt"
    target.write_bytes(b"one\r\ntwo\r\nthree\r\n")

    assert write_if_changed(target, "one\ntwo\nthree\n") is False, (
        "an LF payload against a CRLF file is the *same content* and must be a no-op, not a rewrite")
    assert target.read_bytes() == b"one\r\ntwo\r\nthree\r\n"


def test_a_lf_checkout_keeps_lf(tmp_path):
    """`autocrlf=false`: the same LF payload is already correct and must not be rewritten."""
    target = tmp_path / "lf.txt"
    target.write_bytes(b"one\ntwo\nthree\n")

    assert write_if_changed(target, "one\ntwo\nthree\n") is False
    assert target.read_bytes() == b"one\ntwo\nthree\n"


def test_a_new_line_does_not_flip_the_whole_file(tmp_path):
    """The change is one line; both endings of every other line must be untouched."""
    lf = tmp_path / "lf.txt"
    lf.write_bytes(b"a\nb\nc\n")
    assert write_if_changed(lf, "a\nb\nZ\n") is True
    assert lf.read_bytes() == b"a\nb\nZ\n", "an LF file gained CRLF"

    crlf = tmp_path / "crlf.txt"
    crlf.write_bytes(b"a\r\nb\r\nc\r\n")
    assert write_if_changed(crlf, "a\nb\nZ\n") is True
    assert crlf.read_bytes() == b"a\r\nb\r\nZ\r\n", "a CRLF file lost its endings"


def test_a_missing_file_is_created(tmp_path):
    target = tmp_path / "nested" / "new.txt"
    assert write_if_changed(target, "hello\n") is True
    assert target.read_bytes() == b"hello\n", "the parent directory was not created, or the bytes differ"


def test_an_unreadable_file_is_treated_as_different(tmp_path):
    """Refusing to write because the comparison cannot be made is the defect in the other direction."""
    target = tmp_path / "latin1.txt"
    target.write_bytes("caf\xe9\n".encode("latin-1"))     # not decodable as UTF-8

    assert write_if_changed(target, "café\n") is True
    assert target.read_bytes() == "café\n".encode("utf-8")


# ── the endings heuristic, directly ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("existing,expected", [
    ("a\r\nb\r\n", "x\r\ny\r\nz\r\nw\r\nv\r\n"),      # CRLF checkout
    ("a\nb\n", "x\ny\nz\nw\nv\n"),                        # LF checkout
    ("a\r\nb\nc\nd\ne\n", "x\ny\nz\nw\nv\n"),             # minority CRLF (one stray) → LF wins
])
def test_matches_checkout_picks_the_checkouts_side(existing, expected):
    """The whole payload is re-expressed, not just its first line."""
    assert _matches_checkout("x\ny\nz\nw\nv\n", existing) == expected


# ── the committed-endings branch, against a real repository ────────────────────────────────────

def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   text=True, encoding="utf-8", errors="replace")


def test_a_dirty_crlf_tree_is_repaired_to_what_the_index_holds(tmp_path):
    """The measured failure: `lessons/index.md` was written as CRLF, and preserving CRLF was wrong.

    "Match what is on disk" cannot repair a file that is already wrong. When `HEAD:` holds LF, an
    unconditional CRLF copy is a real diff — so the index has to win over the working tree.
    """
    if not _git_available():
        pytest.skip("git is not on PATH")
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-q", "-b", "main", cwd=repo)
    _git("config", "user.name", "t", cwd=repo)
    _git("config", "user.email", "t@example.invalid", cwd=repo)
    _git("config", "core.autocrlf", "false", cwd=repo)

    target = repo / "index.md"
    target.write_bytes(b"line one\nline two\n")           # indexed as LF
    _git("add", "index.md", cwd=repo)
    _git("commit", "-q", "-m", "add", cwd=repo)

    target.write_bytes(b"line one\r\nline two\r\n")       # a previous run dirtied it with CRLF
    assert write_if_changed(target, "line one\nline two\n") is True, (
        "the CRLF working tree already 'matched', so the repair never happened")
    assert target.read_bytes() == b"line one\nline two\n", (
        "the index holds LF; preserving the dirty CRLF tree leaves the file wrong")


def _git_available() -> bool:
    import shutil
    return shutil.which("git") is not None
