"""Two scripts that reported "everything is fine" as exit code 1 — because printing ✅ killed them.

Measured 2026-11-30 on a Windows host, with a checkout that was perfectly healthy:

    scripts/doctor.py             UnicodeEncodeError: 'gbk' codec can't encode character '\\u2705'
    scripts/sync_lesson_count.py  UnicodeEncodeError: 'gbk' codec can't encode character '\\u2705'

Both scripts print their verdict with ✅/❌. A Windows console reports cp936 (GBK), where `print`
raises on the first of them — so the script died *printing its own conclusion*, and the exit code
was 1: the same code a failed check returns. The symptom read as "the deploy is broken" and
"the counts drifted"; the truth was "the script cannot write its report".

CI never saw it, because the runner is UTF-8. That is a property of the runner, not of the script.

So these tests do not check the *message*; they check the **verdict under a GBK console**:

- a healthy run exits 0, and says so in words the reader can act on;
- a failing run exits 1 — still 1, still the business answer — and says which check failed;
- neither of them dies with a traceback on the way out.

The child is started with `PYTHONIOENCODING=gbk` on purpose: that is the one knob that reproduces
the host's codec deterministically on Linux and macOS too, so the defect is pinned on every leg of
the CI matrix instead of only on the maintainer's Windows box.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"

#: The codec a stock Windows console reports. `PYTHONIOENCODING` is the portable way to ask for it.
GBK = "gbk"


def _run(script: str, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run a script the way a Windows user would: with a GBK stdout."""
    child = dict(os.environ)
    child["PYTHONIOENCODING"] = GBK
    child.pop("PYTHONUTF8", None)
    if env:
        child.update(env)
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(REPO), env=child, timeout=120, check=False,
    )


def _assert_no_crash(proc: subprocess.CompletedProcess, script: str) -> None:
    combined = (proc.stdout or "") + (proc.stderr or "")
    assert "UnicodeEncodeError" not in combined, (
        f"{script} died while printing its own output:\n{combined}"
    )
    assert "Traceback (most recent call last)" not in combined, (
        f"{script} crashed instead of reporting a verdict:\n{combined}"
    )


# ── doctor.py ───────────────────────────────────────────────────────────────────────────────────

def test_doctor_reports_a_healthy_check_on_a_gbk_console():
    proc = _run("doctor.py", "--kv-only")

    _assert_no_crash(proc, "doctor.py")
    assert proc.returncode == 0, f"expected a healthy verdict, got {proc.returncode}:\n{proc.stdout}"
    assert "checks passed" in proc.stdout


def test_doctor_reports_a_failing_check_on_a_gbk_console_as_exit_1():
    """The failing path must still mean "a check failed" — not "the script died"."""
    outside = Path(os.environ.get("TEMP", "/tmp")) / "misakanet-doctor-test-wrangler.toml"
    outside.write_text('name = "x"\ndatabase_id = "YOUR_DATABASE_ID"\n', encoding="utf-8")
    try:
        proc = _run("doctor.py", "--kv-only", str(outside))
    finally:
        outside.unlink(missing_ok=True)

    _assert_no_crash(proc, "doctor.py")
    assert proc.returncode == 1, (
        f"a failed check must still be exit 1, got {proc.returncode}:\n{proc.stdout}"
    )
    assert "placeholder" in proc.stdout
    assert "0/1 checks passed" in proc.stdout


def test_doctor_names_a_config_file_outside_the_repository_instead_of_crashing():
    """`relative_to` used to raise for a path outside the repo, so the report crashed on the report."""
    outside = Path(os.environ.get("TEMP", "/tmp")) / "misakanet-doctor-outside-wrangler.toml"
    outside.write_text('database_id = "YOUR_DATABASE_ID"\n', encoding="utf-8")
    try:
        proc = _run("doctor.py", "--kv-only", str(outside))
    finally:
        outside.unlink(missing_ok=True)

    _assert_no_crash(proc, "doctor.py")
    assert proc.returncode == 1
    assert outside.name in proc.stdout


# ── sync_lesson_count.py ─────────────────────────────────────────────────────────────────────────

def _mini_root(tmp_path: Path, *, lessons: int = 120) -> Path:
    """A checkout small enough to reason about, with every managed count surface present."""
    root = tmp_path / "mini"
    (root / "data").mkdir(parents=True)
    (root / "docs" / ".well-known").mkdir(parents=True)
    (root / "data" / "lessons.json").write_text(
        json.dumps([{"id": f"l{i}"} for i in range(lessons)]), encoding="utf-8")
    (root / "docs" / "index.html").write_text(
        "<meta name='description' content='{n} indexed failure-recovery lessons'>\n"
        "<meta property='og:description' content='{n} indexed failure-recovery lessons'>\n"
        "<script type='application/ld+json'>{{\"name\":\"{n} indexed failure-recovery lessons\"}}</script>\n".format(n=lessons),
        encoding="utf-8")
    (root / "docs" / "llms.txt").write_text(
        f"- {lessons} indexed failure lessons\n", encoding="utf-8")
    (root / "docs" / ".well-known" / "llms.txt").write_text(
        f"- {lessons} indexed failure lessons\n", encoding="utf-8")
    (root / "docs" / "_lessons_count.txt").write_text(f"{lessons}\n", encoding="utf-8")
    return root


def test_sync_lesson_count_reports_a_healthy_corpus_on_a_gbk_console(tmp_path):
    root = _mini_root(tmp_path)

    proc = _run("sync_lesson_count.py", "--check", "--metric", "lessons", "--root", str(root))

    _assert_no_crash(proc, "sync_lesson_count.py")
    assert proc.returncode == 0, f"expected a healthy verdict, got {proc.returncode}:\n{proc.stdout}"
    assert "every managed lesson count == 120" in proc.stdout


def test_sync_lesson_count_reports_drift_on_a_gbk_console_as_exit_1(tmp_path):
    root = _mini_root(tmp_path)
    (root / "docs" / "llms.txt").write_text("- 999 indexed failure lessons\n", encoding="utf-8")

    proc = _run("sync_lesson_count.py", "--check", "--metric", "lessons", "--root", str(root))

    _assert_no_crash(proc, "sync_lesson_count.py")
    assert proc.returncode == 1, (
        f"a drifted count must still be exit 1, got {proc.returncode}:\n{proc.stdout}"
    )
    assert "999" in proc.stderr


# ── the shared helper ────────────────────────────────────────────────────────────────────────────

def test_force_utf8_streams_reconfigures_the_streams_it_is_given():
    sys.path.insert(0, str(SCRIPTS))
    try:
        import console_utf8
    finally:
        sys.path.pop(0)

    calls: list[dict] = []

    class _Stream:
        def reconfigure(self, **kwargs):
            calls.append(kwargs)

    console_utf8.force_utf8_streams(streams=[_Stream(), _Stream()])

    assert calls == [{"encoding": "utf-8", "errors": "replace"}] * 2


def test_force_utf8_streams_ignores_a_stream_that_cannot_reconfigure():
    sys.path.insert(0, str(SCRIPTS))
    try:
        import console_utf8
    finally:
        sys.path.pop(0)

    class _Plain:
        pass

    console_utf8.force_utf8_streams(streams=[_Plain()])     # must not raise


def test_utf8_env_pins_the_child_output_codec():
    sys.path.insert(0, str(SCRIPTS))
    try:
        import console_utf8
    finally:
        sys.path.pop(0)

    env = console_utf8.utf8_env({"PATH": "/usr/bin"})
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert env["PATH"] == "/usr/bin"
