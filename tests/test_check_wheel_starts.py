"""`scripts/check_wheel_starts.py` is a gate, so something has to see it fail.

It was the repository's own recurring shape for a while: five scripts run by CI are named in no test,
and this is the one of those five that *is* a gate — it exists to prove that `pip install misakanet`
produces a package whose MCP server starts. Nothing could ask it "do you say no when the artifact is
broken?", because all three verdicts were inline in `main()`, behind a wheel build and a real
`pip install`.

The verdicts are now pure functions (`handshake_server_info`, `console_script_breakage`,
`entry_module_shipped`) and this file drives each one **both ways** with the bytes that would produce
it. That is the same two-directional rule the rest of this repository's monitors are held to: a check
that cannot be shown to fail is decoration.

The end-to-end half stays in CI (`pypi-wheel-smoke.yml`), because it needs a build; what is pinned
here is the part that decides, not the part that installs.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import check_wheel_starts as gate  # noqa: E402  (after sys.path, and deliberately the real module)

WORKFLOW = REPO / ".github" / "workflows" / "pypi-wheel-smoke.yml"


def _proc(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["x"], returncode=returncode, stdout=stdout, stderr=stderr)


# ── the handshake ─────────────────────────────────────────────────────────────────────────────────
def test_a_real_initialize_answer_passes_the_handshake_verdict():
    stdout = ('{"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-06-18", '
              '"capabilities": {"tools": {}}, "serverInfo": {"name": "misakanet", "version": "3.24.0"}}}\n')
    info = gate.handshake_server_info(stdout)
    assert info["name"] == "misakanet"


def test_an_installed_package_that_does_not_answer_at_all_fails_the_handshake_verdict():
    """The artifact this gate exists to catch: `pip install` succeeded, nothing listens."""
    assert gate.handshake_server_info("") == {}


def test_a_traceback_on_the_first_line_fails_the_handshake_verdict():
    stdout = "Traceback (most recent call last):\nModuleNotFoundError: No module named 'mcp'\n"
    assert gate.handshake_server_info(stdout) == {}


def test_a_json_rpc_error_fails_the_handshake_verdict():
    """A server that answers "error" is not a server a client can use."""
    stdout = '{"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "no such method"}}\n'
    assert gate.handshake_server_info(stdout) == {}


def test_a_json_body_that_is_not_an_object_fails_the_handshake_verdict():
    assert gate.handshake_server_info('["not", "an", "object"]\n') == {}


def test_a_result_without_server_info_fails_the_handshake_verdict():
    assert gate.handshake_server_info('{"jsonrpc": "2.0", "id": 1, "result": {}}\n') == {}


# ── the console scripts ──────────────────────────────────────────────────────────────────────────
def test_a_declared_script_whose_module_is_missing_is_named():
    """#1821 in one line: the wheel declares an entry point for a module it does not ship."""
    stderr = ("Traceback (most recent call last):\n"
              '  File "<frozen runpy>", line 189, in _run_module_as_main\n'
              "ModuleNotFoundError: No module named 'search_knowledge'\n")
    reason = gate.console_script_breakage(_proc(stderr=stderr, returncode=1))
    assert reason and "search_knowledge" in reason


def test_a_script_that_fails_for_its_own_reasons_stays_green():
    """`--help` on a tool that wants an argument is not this gate's business."""
    checked = _proc(stdout="usage: misakanet [-h] query\n", stderr="", returncode=2)
    assert gate.console_script_breakage(checked) is None


def test_a_resolving_script_stays_green():
    assert gate.console_script_breakage(_proc(stdout="usage: …\n")) is None


# ── the shipped entry module ─────────────────────────────────────────────────────────────────────
def test_a_wheel_that_ships_the_documented_entry_module_passes():
    assert gate.entry_module_shipped("True\n")


def test_a_wheel_that_dropped_the_documented_entry_module_fails():
    assert not gate.entry_module_shipped("False\n")


# ── the gate has a reader ────────────────────────────────────────────────────────────────────────
def test_the_workflow_still_runs_the_gate():
    """A verdict nobody calls is a verdict nobody has."""
    body = WORKFLOW.read_text(encoding="utf-8")
    assert "scripts/check_wheel_starts.py" in body, (
        "pypi-wheel-smoke.yml no longer runs the wheel gate — its verdicts are now tested, but "
        "nothing would run them")


def test_importing_the_gate_does_not_reconfigure_the_caller_streams():
    """The guard belongs inside `main()`: at import time it would break a caller's capture."""
    source = (REPO / "scripts" / "check_wheel_starts.py").read_text(encoding="utf-8")
    head, _, _ = source.partition("def main()")
    assert "force_utf8_streams(streams" not in head
    assert "reconfigure(" not in head.replace("force_utf8_streams()", ""), (
        "the module reconfigures streams at import time — that is exactly what breaks a caller's "
        "capture; call force_utf8_streams() inside main() instead")
