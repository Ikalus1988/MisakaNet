"""Bounds for the package entry point `python -m misakanet`.

What a new user gets from their first command after `pip install misakanet`:
  * `--help` / `-h` / no args -> rc0, installed-package entries + source-tree section (checkout)
  * `--version` / `-V` -> `misakanet <version>` from importlib.metadata, "unknown" on failure
  * unknown subcommand -> rc2, names the token on stderr, no full help on stdout
  * `extract` -> arguments passed straight through to `misakanet.watcher.run_extract`
"""
from __future__ import annotations

import importlib.metadata
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import misakanet.__main__ as entry  # noqa: E402


# ── help / no args ────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("argv", [[], ["--help"], ["-h"]])
def test_help_is_rc0_and_lists_installed_and_source_tree_entries(argv, capsys):
    rc = entry.main(argv)
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.err == ""
    out = captured.out
    assert "MisakaNet" in out
    # Installed-package entries (real, shipped in the wheel)
    assert 'misakanet "' in out
    assert "misakanet tombstone" in out
    assert "python -m misakanet.server" in out
    assert "python -m misakanet.tools.dashboard" in out
    assert "python -m misakanet extract" in out
    assert "python -m misakanet --help | --version" in out
    # Source-tree entries are present, but marked as requiring a checkout
    assert "search_knowledge.py" in out
    assert "scripts/new_lesson.py" in out
    assert "requires a repository checkout" in out
    assert "Traceback" not in out


def test_help_goes_to_stdout_not_stderr(capsys):
    assert entry.main(["--help"]) == 0
    captured = capsys.readouterr()
    assert captured.out.strip()
    assert captured.err == ""


def test_main_calls_console_guard_first(monkeypatch, capsys):
    called = []
    monkeypatch.setattr(entry, "force_utf8_streams", lambda: called.append(True))
    assert entry.main(["--version"]) == 0
    assert called == [True]


# ── version ───────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("argv", [["--version"], ["-V"]])
def test_version_uses_installed_metadata(argv, monkeypatch, capsys):
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "9.9.9")
    rc = entry.main(argv)
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out == "misakanet 9.9.9\n"
    assert captured.err == ""


def test_version_falls_back_to_unknown_when_metadata_missing(monkeypatch, capsys):
    def _missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", _missing)
    rc = entry.main(["--version"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out == "misakanet unknown\n"
    assert captured.err == ""
    assert "Traceback" not in captured.err


# ── unknown subcommands ───────────────────────────────────────────────────────────────────────────
def test_unknown_subcommand_is_rc2_named_on_stderr(capsys):
    rc = entry.main(["definitely-not-a-command"])
    captured = capsys.readouterr()
    assert rc == 2
    assert "definitely-not-a-command" in captured.err
    assert "--help" in captured.err
    assert "definitely-not-a-command" not in captured.out
    # The full help is not dumped on stdout for a wrong command
    assert "python -m misakanet.server" not in captured.out
    assert "Traceback" not in captured.err


def test_a_misspelled_flag_is_also_an_unknown_command(capsys):
    rc = entry.main(["--not-a-real-flag"])
    captured = capsys.readouterr()
    assert rc == 2
    assert "--not-a-real-flag" in captured.err
    assert captured.out == ""


# ── extract passthrough ───────────────────────────────────────────────────────────────────────────
def test_extract_forwards_arguments_verbatim(monkeypatch):
    import misakanet.watcher as watcher

    seen = []
    monkeypatch.setattr(watcher, "run_extract", lambda args: seen.append(list(args)))
    rc = entry.main(["extract", "--file", "x.log", "--min-length", "10"])
    assert rc == 0
    assert seen == [["--file", "x.log", "--min-length", "10"]]


def test_extract_does_not_swallow_run_extract_errors(monkeypatch):
    import misakanet.watcher as watcher

    def _boom(args):
        raise RuntimeError("extract failed")

    monkeypatch.setattr(watcher, "run_extract", _boom)
    with pytest.raises(RuntimeError, match="extract failed"):
        entry.main(["extract", "x.log"])


def test_extract_propagates_system_exit(monkeypatch):
    import misakanet.watcher as watcher

    def _exit(args):
        raise SystemExit(3)

    monkeypatch.setattr(watcher, "run_extract", _exit)
    with pytest.raises(SystemExit) as exc:
        entry.main(["extract", "x.log"])
    assert exc.value.code == 3


# ── real module invocation (stdout/stderr separation through `python -m`) ─────────────────────────
def _run_module(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "misakanet", *args],
        cwd=str(REPO), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60,
    )


def test_real_module_help_and_version_and_unknown():
    helped = _run_module("--help")
    assert helped.returncode == 0
    assert "python -m misakanet.server" in helped.stdout
    assert helped.stderr == ""

    versioned = _run_module("--version")
    assert versioned.returncode == 0
    assert versioned.stdout.strip().startswith("misakanet ")
    assert len(versioned.stdout.strip().splitlines()) == 1
    assert versioned.stderr == ""

    unknown = _run_module("bogus-subcommand")
    assert unknown.returncode == 2
    assert "bogus-subcommand" in unknown.stderr
    assert "bogus-subcommand" not in unknown.stdout
    assert "Traceback" not in unknown.stderr
