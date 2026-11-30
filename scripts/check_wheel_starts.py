#!/usr/bin/env python3
"""Gate: the **installed wheel** can start its MCP server (2026-09-18 review, 意见 1/12).

`pip install misakanet` used to produce a package whose declared entry points could not run: the
console scripts pointed at `search_knowledge:main` and `scripts.misaka_harvest:main`, and neither
`search_knowledge.py` nor `scripts/` is inside the wheel, while `server.json` told every MCP client to
run `python3 scripts/mcp_server.py` — a file that does not exist after an install.

This gate answers the only question that matters for that channel: *build the wheel, install it into a
clean virtualenv, and ask the installed server for an `initialize` handshake.* It runs the same
question a client would, over stdio, and prints the response so a failure is readable.

Not a pytest test on purpose: it needs a build and a real install, which is a CI-shaped job rather
than a unit test (uv's `test-smoke.yml` splits the same way).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from console_utf8 import force_utf8_streams
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams

# Windows consoles are not UTF-8 by default: printing the checkmark below raised UnicodeEncodeError
# *after* the handshake had already succeeded, so both Windows legs failed for the decoration rather
# than for the check (the same class of bug this repo already fixed in the installer). The guard runs
# inside `main()`, not at import: this module is imported by tests now, and a module that
# reconfigures a caller's streams merely by being imported breaks that caller's capture.

REPO = Path(__file__).resolve().parent.parent
HANDSHAKE = json.dumps({
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
               "clientInfo": {"name": "wheel-smoke", "version": "1"}},
}) + "\n"


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print(f"$ {' '.join(cmd)}", flush=True)
    return subprocess.run(cmd, text=True, encoding="utf-8", errors="replace", capture_output=True, **kw)



# ── the three verdicts, as functions ──────────────────────────────────────────────────────────────
# Each of them used to be three lines inline in `main()`, which made the gate's own decisions
# untestable: a build + a real `pip install` is a CI-shaped job, so nothing could ask "does this gate
# say no when the artifact is broken?" — the shape this repository keeps finding ("a gate nobody has
# seen fail"). The verdicts are pure, so `tests/test_check_wheel_starts.py` drives each one red with
# the artifact that would produce it and green with the one that should pass.

def handshake_server_info(stdout: str) -> dict:
    """The `result.serverInfo` of the installed server's `initialize` answer, or `{}`.

    `{}` is the verdict for every way the answer can fail to be a handshake: an empty stdout, a
    traceback on the first line, a JSON body that is not JSON-RPC, a JSON-RPC error. They are one
    answer on purpose — the question is "did a client get a server?", not "which way did it break".
    """
    first = stdout.strip().splitlines()[0] if stdout.strip() else ""
    try:
        payload = json.loads(first) if first else {}
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    result = payload.get("result")
    if not isinstance(result, dict):
        return {}
    info = result.get("serverInfo")
    return info if isinstance(info, dict) else {}


def console_script_breakage(checked: subprocess.CompletedProcess) -> str | None:
    """Why a declared console script cannot run, or `None` when it resolves.

    Only the one failure this gate exists for counts: the wheel declares an entry point whose module
    is not inside it. A script that exits non-zero for its own reasons (`--help` on a tool that
    wants an argument) is not this gate's business, so it stays green — the gate must not become a
    second, sloppier test suite for every console script's argument parsing.
    """
    stderr = checked.stderr or ""
    if "ModuleNotFoundError" not in stderr and "No module named" not in stderr:
        return None
    lines = [line for line in stderr.strip().splitlines() if line.strip()]
    return lines[-1] if lines else "ModuleNotFoundError (no message)"


def entry_module_shipped(stdout: str) -> bool:
    """Does the installed wheel carry the module the docs tell clients to run?"""
    return "True" in stdout


def main() -> int:
    force_utf8_streams()
    with tempfile.TemporaryDirectory(prefix="misakanet-wheel-") as tmp:
        tmp_path = Path(tmp)
        wheels = tmp_path / "wheels"

        # 1. Build the wheel without installing anything (no dependency resolution here: that is the
        #    next step's job, and mixing them hides which one failed).
        built = run([sys.executable, "-m", "pip", "wheel", ".", "-w", str(wheels), "--no-deps"], cwd=REPO)
        if built.returncode != 0:
            print(built.stdout[-2000:]); print(built.stderr[-2000:], file=sys.stderr)
            print("::error::building the wheel failed", file=sys.stderr)
            return 1
        wheel = next(wheels.glob("misakanet-*.whl"), None)
        if wheel is None:
            print(f"::error::no wheel in {wheels}: {list(wheels.iterdir())}", file=sys.stderr)
            return 1
        print(f"built: {wheel.name}")

        # 2. A clean virtualenv — the point is what a *user* gets, not what this checkout has.
        env_dir = tmp_path / "venv"
        venv.EnvBuilder(with_pip=True, clear=True).create(env_dir)
        py = env_dir / ("Scripts" if sys.platform == "win32" else "bin") / "python"

        # 3. Install the wheel *with* its dependencies: a package that only works because the
        #    developer's machine happens to have `mcp` installed is the defect this gate exists for.
        installed = run([str(py), "-m", "pip", "install", "-q", str(wheel)])
        if installed.returncode != 0:
            print(installed.stdout[-2000:]); print(installed.stderr[-2000:], file=sys.stderr)
            print("::error::installing the built wheel failed (its declared dependencies must be "
                  "installable)", file=sys.stderr)
            return 1

        # 4. Ask the installed package for a handshake, from a directory that is *not* the checkout —
        #    so a stray `misakanet/` on the path cannot make this pass.
        probe = run([str(py), "-m", "misakanet.server"], cwd=tmp_path, input=HANDSHAKE, timeout=120)
        stdout = probe.stdout.strip()
        print("--- stdout ---"); print(stdout[:1200] or "(empty)")
        if probe.stderr.strip():
            print("--- stderr ---"); print(probe.stderr.strip()[-800:])
        info = handshake_server_info(stdout)
        if not info.get("name"):
            print("::error::`python -m misakanet.server` did not answer an MCP initialize handshake "
                  "after `pip install` — the wheel is not a working MCP server", file=sys.stderr)
            return 1
        print(f"OK: installed wheel answered: {info}")

        # 5. Whatever console scripts the wheel *declares* must resolve, and the wheel must contain
        #    the module this repo documents as its entry. Both halves are falsifiable: declaring a
        #    script whose module is not shipped fails here (that was #1821), and so does a wheel that
        #    stops shipping `misakanet/server/__main__.py` while the docs tell people to run it.
        scripts = sorted(p for p in (env_dir / ("Scripts" if sys.platform == "win32" else "bin")).glob("*")
                         if p.name in {"misakanet", "misakanet.exe", "misakanet.cmd",
                                       "misaka-harvest", "misaka-harvest.exe", "misaka-harvest.cmd"})
        for script in scripts:
            checked = run([str(script), "--help"], cwd=tmp_path, timeout=120)
            print(f"  {script.name} --help → exit {checked.returncode}")
            breakage = console_script_breakage(checked)
            if breakage is not None:
                print(f"::error::`{script.name}` is declared by the wheel but its module is not in "
                      f"it: {breakage}", file=sys.stderr)
                return 1
        print(f"console scripts declared and resolved: {len(scripts)}")

        shipped = run([str(py), "-c",
                       "import importlib.util as u;"
                       "print(bool(u.find_spec('misakanet.server.__main__') or "
                       "u.find_spec('misakanet.server')))"], cwd=tmp_path)
        if not entry_module_shipped(shipped.stdout):
            print("::error::the wheel does not ship `misakanet.server`, which the README and "
                  "server.json both tell clients to run", file=sys.stderr)
            return 1
        print("OK: the wheel ships the documented entry module")

    print("wheel smoke: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
