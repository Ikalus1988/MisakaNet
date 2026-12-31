"""A subprocess read that does not name its codec is a verdict that can vanish.

`subprocess.run(..., text=True)` decodes the child's bytes with the **locale** codec. On a Windows
host that is cp936; everywhere else it is UTF-8. So the same call behaves differently by platform,
and the way it misbehaves is not a clean exception:

    File "subprocess.py", line 1615, in _readerthread
      buffer.append(fh.read())
    UnicodeDecodeError: 'gbk' codec can't decode byte 0x85 in position 2

Measured 2026-11-30, in `tests/test_lesson_count_ssot.py`: the exception is raised inside the
**reader thread**, so it never reaches the caller. `result.stdout` came back `None`, `returncode`
still said `0`, and the assertion that failed was `AttributeError: 'NoneType' is not iterable` — a
message that points at the test, not at the encoding. A verdict that survives its own output being
lost is the exact failure shape this repository keeps finding (see
`lessons/contrib/同一次会话里踩到四次两种完全不同的症状同一根因-症状.md`, intake #5894).

So the rule here is mechanical and has no exceptions to remember: **if you ask subprocess for text,
say which text.** `encoding="utf-8", errors="replace"` is what the 52 swept files use; `errors="replace"`
matters as much as the encoding, because the alternative to replacement is that reader-thread
exception.

Scope: `scripts/`, `misakanet/` and `tests/` — everything that spawns a child. `tests/` joined on
2026-11-30, in the same round it was swept (204 call sites): once the scripts started writing UTF-8 on
purpose (#6003 and this sweep), a test that decoded their output with the locale codec was reading a
codec *it* chose, not one the script chose.

The check is `ast`-based, not a grep, so `text=True` inside a docstring or a fenced example in these
files does not count, and a wrapper function that takes `**kw` is not mistaken for a covered call.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

#: The trees the gate covers. Adding a tree means sweeping it first.
#: Every maintained tree that spawns a child. `archive/` is excluded — it is retired material kept
#: only for live citations (`pyproject.toml` excludes it from ruff for the same reason). `bench/` and
#: `integrations/` joined on 2026-11-30, when the same four sites were found there.
SCOPED = ("scripts", "misakanet", "tests", "bench", "integrations")

#: Calls that accept `text=`/`universal_newlines=`. `subprocess.run` is the common one; the rest are
#: listed so a `check_output(text=True)` cannot slip past the gate.
TEXT_KWARGS = ("text", "universal_newlines")
FUNCS = ("run", "call", "check_call", "check_output", "Popen")


def _offenders(path: Path) -> list[str]:
    """`file:line` for every `subprocess.*(text=True)` in this file that does not name a codec.

    Two spellings count: `subprocess.run(...)` and a bare `run(...)` when the module imported that
    name straight from `subprocess`. The second one matters — `test_agent_autostart.py` and several
    scripts do `from subprocess import run`.

    Not detectable, and deliberately not pretended: a module that aliases *another* module to the
    name `subprocess` (`import notsubprocess as subprocess`). The gate keys on that name because it
    is the codebase's convention; an alias that lies about it is a different bug.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:                       # pragma: no cover - a broken file is its own bug
        return [f"{path}: does not parse ({exc.msg})"]
    imported_directly = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "subprocess"
        for alias in node.names
        if alias.name in FUNCS
    }
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute):
            is_subprocess_call = (isinstance(func.value, ast.Name)
                                  and func.value.id == "subprocess"
                                  and func.attr in FUNCS)
            spelling = f"subprocess.{func.attr}"
        elif isinstance(func, ast.Name):
            is_subprocess_call = func.id in imported_directly
            spelling = func.id
        else:
            continue
        if not is_subprocess_call:
            continue
        keywords = {kw.arg: kw for kw in node.keywords if kw.arg}
        asks_for_text = [name for name in TEXT_KWARGS if name in keywords]
        if asks_for_text and "encoding" not in keywords:
            found.append(f"{path}:{node.lineno}: {spelling}({asks_for_text[0]}=True) "
                         "without encoding=")
    return found


def _sweep() -> list[str]:
    offenders: list[str] = []
    for root in SCOPED:
        for path in sorted((REPO / root).rglob("*.py")):
            offenders.extend(_offenders(path))
    return offenders


def test_no_scoped_subprocess_read_relies_on_the_locale_codec():
    offenders = _sweep()
    assert not offenders, (
        "these subprocess reads decode with the locale codec (cp936 on Windows), so a UTF-8 child's "
        "output dies in the reader thread and the caller gets `stdout is None` instead of an error:\n  "
        + "\n  ".join(offenders)
        + "\nAdd `encoding=\"utf-8\", errors=\"replace\"` to each call "
        "(see scripts/console_utf8.py for the sibling half, the *writing* side)."
    )


# ── the gate must be able to go red, or it is decoration ────────────────────────────────────────────
def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "sample.py"
    path.write_text(body, encoding="utf-8")
    return path


@pytest.mark.parametrize("body", [
    'subprocess.run(["git", "log"], capture_output=True, text=True)',
    'subprocess.run(cmd, text=True, check=True)',
    'subprocess.check_output(cmd, text=True)',
    'subprocess.run(cmd, universal_newlines=True)',
    'subprocess.Popen(cmd, text=True)',
])
def test_the_gate_names_a_call_that_relies_on_the_locale(tmp_path, body):
    offenders = _offenders(_write(tmp_path, "import subprocess\n" + body + "\n"))
    assert offenders and "without encoding=" in offenders[0], offenders


@pytest.mark.parametrize("body", [
    'subprocess.run(cmd, text=True, encoding="utf-8")',
    'subprocess.run(cmd, text=True, encoding="utf-8", errors="replace")',
    'subprocess.run(cmd)',
    'subprocess.run(cmd, capture_output=True, encoding="utf-8")',
])
def test_the_gate_accepts_a_call_that_names_its_codec(tmp_path, body):
    assert _offenders(_write(tmp_path, "import subprocess\n" + body + "\n")) == []


def test_the_gate_ignores_prose_and_other_objects(tmp_path):
    """`text=True` in a docstring, or on an object that is not subprocess, is not a decode."""
    body = (
        '"""Example: subprocess.run(cmd, text=True) — never do this."""\n'
        "import subprocess\n"
        "task.run(text=True)\n"
        "subprocess.run(cmd)  # text=True would be wrong here\n"
    )
    assert _offenders(_write(tmp_path, body)) == []


def test_the_gate_sees_a_directly_imported_run(tmp_path):
    body = (
        "from subprocess import run\n"
        'run(["git", "log"], text=True)\n'
    )
    offenders = _offenders(_write(tmp_path, body))
    assert offenders and "run(text=True)" in offenders[0], offenders
