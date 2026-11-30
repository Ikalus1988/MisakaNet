"""A script whose verdict cannot be printed has no verdict.

These scripts report with ✅/❌/⚠️/✓/emoji. A Windows console (or a redirected stdout) reports
cp936, where `print` raises `UnicodeEncodeError` on the first of those characters — and the exit code
that comes out is **1**, which is exactly what a *failed check* returns:

    scripts/check_published_secrets.py  line 165, in main
      print(f"  ✅ no credential-shaped strings in {len(files)} published prose files")
    UnicodeEncodeError: 'gbk' codec can't encode character '\u2705'

Measured 2026-11-30 on a healthy checkout, on three scripts (#6003); the rest were fixed here. CI
never sees it, because the runner is UTF-8 — that is a property of the runner, not of the script.

The fix is `scripts/console_utf8.py` (`force_utf8_streams()`), called at the top of `main()` or the
`__main__` block. **Not at import time**: a module that reconfigures the host's stdout merely by being
imported breaks pytest's capture, which is the thing most of these files are imported by.

So the rule this gate enforces is mechanical: *if a script prints text that cp936 cannot encode, it
must carry a console guard somewhere in the file*. The guard count is deliberately not "exactly one
call in main" — the repository already contains four spellings of the same idea
(`force_utf8_streams`, `_force_utf8_stdout`, `_ensure_utf8_stdout`, `configure_console_output`, and a
bare `reconfigure()` call). They are all accepted, because they all prevent the crash; the gate is
about the property, not the spelling.

`ast`-based, so `print("✅ …")` inside a docstring or a comment is not counted, and an f-string is
inspected part by part (its literal fragments are what reach the stream).

Scope: `scripts/`. `tests/` and `misakanet/` are not covered yet — `misakanet/` has its own console
entry point and is a separate sweep; tests do not ship. Saying so here rather than implying the
whole tree is clean.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"

GUARD_NAMES = frozenset({
    "force_utf8_streams", "_force_utf8_stdout", "_ensure_utf8_stdout", "configure_console_output",
})


def gbk_encodable(text: str) -> bool:
    """Is this literal printable on a stock Chinese Windows console?

    cp936 is the codec a Windows host reports; it covers the CJK ranges and ASCII, and not much else.
    Emoji, ✅/❌/⚠️, ✓, ↔ and the box-drawing characters are all outside it, which is exactly the
    set these scripts use to say "passed" or "failed".
    """
    try:
        text.encode("gbk")
    except UnicodeEncodeError:
        return False
    return True


def printed_literals(tree: ast.AST) -> list[tuple[int, str]]:
    """(line, literal) for every string fragment that reaches stdout/stderr from this file."""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_print = isinstance(func, ast.Name) and func.id == "print"
        is_write = (isinstance(func, ast.Attribute) and func.attr == "write"
                    and isinstance(func.value, ast.Attribute)
                    and func.value.attr in ("stdout", "stderr"))
        if not (is_print or is_write):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                found.append((sub.lineno, sub.value))
    return found


def has_console_guard(tree: ast.AST) -> bool:
    """Does this file install a UTF-8 (or at least crash-free) console at runtime?"""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in GUARD_NAMES:
            return True
        # Any `.reconfigure(...)` counts: the older files in this repository call it on a local
        # variable rather than on `sys.stdout`, and the effect is the same call.
        if isinstance(func, ast.Attribute) and func.attr == "reconfigure":
            return True
    return False


def offenders_in(path: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:                     # pragma: no cover - a broken file is its own bug
        return [f"{path}: does not parse ({exc.msg})"]
    risky = [(line, text) for line, text in printed_literals(tree) if not gbk_encodable(text)]
    if not risky or has_console_guard(tree):
        return []
    line, text = risky[0]
    # `relative_to` for the files the sweep walks, the plain path for a caller's tmp_path sample.
    where = path.relative_to(REPO) if REPO in path.parents else path
    return [f"{where}:{line}: prints {text.strip()[:30]!r} with no console guard"]


def sweep() -> list[str]:
    offenders: list[str] = []
    for path in sorted(SCRIPTS.rglob("*.py")):
        offenders.extend(offenders_in(path))
    return offenders


def test_every_script_that_prints_non_gbk_text_guards_its_console():
    offenders = sweep()
    assert not offenders, (
        "these scripts print characters a cp936 console cannot encode, and they have no console "
        "guard — so they die printing their own verdict and exit 1, which reads as a failed check:\n  "
        + "\n  ".join(offenders)
        + "\nCall `force_utf8_streams()` (scripts/console_utf8.py) at the top of main() or the "
        "__main__ block."
    )


# ── the gate has to be able to go red ──────────────────────────────────────────────────────────────
def _sample(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "sample.py"
    path.write_text(body, encoding="utf-8")
    return path


def test_the_rule_notices_a_script_that_prints_a_tick_and_has_no_guard(tmp_path):
    path = _sample(tmp_path, 'def main():\n    print("✅ all good")\n')
    found = offenders_in(path)
    assert found and "no console guard" in found[0], found


def test_the_rule_accepts_the_same_script_with_a_guard(tmp_path):
    path = _sample(
        tmp_path,
        "from console_utf8 import force_utf8_streams\n\n"
        "def main():\n    force_utf8_streams()\n    print(\"✅ all good\")\n",
    )
    assert offenders_in(path) == []


@pytest.mark.parametrize("guard", [
    "_force_utf8_stdout()",
    "_ensure_utf8_stdout()",
    "configure_console_output()",
    "sys.stdout.reconfigure(errors='replace')",
])
def test_the_rule_accepts_every_guard_spelling_already_in_the_repository(tmp_path, guard):
    """Four spellings exist today; the gate is about the property, not the name."""
    path = _sample(tmp_path, f"import sys\n\ndef main():\n    {guard}\n    print('❌ failed')\n")
    assert offenders_in(path) == []


def test_the_rule_ignores_a_tick_that_never_reaches_a_stream(tmp_path):
    """A docstring, a comment, or a string passed to something else is not output."""
    path = _sample(
        tmp_path,
        '"""Prints ✅ when it works."""\n'
        "# print('✅ in a comment')\n"
        "logger.info('✅ written somewhere else')\n",
    )
    assert offenders_in(path) == []


def test_the_rule_reads_the_literal_half_of_an_f_string(tmp_path):
    """The f-string's fragments are what reach the stream; the variable is not."""
    path = _sample(tmp_path, 'def main():\n    print(f"  \\u2705 {n} files")\n')
    assert offenders_in(path)
