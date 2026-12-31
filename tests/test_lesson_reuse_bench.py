#!/usr/bin/env python3
"""Behavioral tests for LessonReuseBench (#2221)."""

from __future__ import annotations

import contextlib
import http.server
import json
import subprocess
import sys
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "benchmarks" / "lesson_reuse_bench.py"
REAL_TASKS = REPO / "tasks" / "reuse"


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


@contextlib.contextmanager
def _search_server():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            payload = {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {"structuredContent": {"results": [{"id": "demo-lesson"}]}},
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/mcp"
    finally:
        server.shutdown()
        server.server_close()


def _noop_adapter(tmp_path: Path) -> str:
    adapter = tmp_path / "noop_adapter.py"
    adapter.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
    return f'"{sys.executable}" "{adapter}"'


def _write_pair(
    tasks_dir: Path, b_command: list[str], *, extra_validation: dict | None = None
) -> None:
    tasks_dir.mkdir(parents=True, exist_ok=True)
    base = {
        "description": "demo task",
        "setup": {"repo_state": "demo"},
        "expected_outcome": {"fix": "demo"},
    }
    a_task = {"name": "demo-a", "pair": "demo", "phase": "A", **base, "validation": {}}
    b_validation = {"command": b_command, **(extra_validation or {})}
    b_task = {"name": "demo-b", "pair": "demo", "phase": "B", **base, "validation": b_validation}
    (tasks_dir / "demo-a.json").write_text(json.dumps(a_task), encoding="utf-8")
    (tasks_dir / "demo-b.json").write_text(json.dumps(b_task), encoding="utf-8")


def test_dry_run_lists_real_pairs_and_sources(tmp_path):
    proc = _run(["--dry-run", "--tasks", str(REAL_TASKS)], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out = proc.stdout
    assert "5 pairs loaded" in out
    for name in ("anti-crawl", "db-lock", "dco", "fanuc-payload", "secret-scan"):
        assert name in out
    for filename in sorted(p.name for p in REAL_TASKS.glob("*.json")):
        assert filename in out


def test_noop_adapter_produces_an_all_zero_report(tmp_path):
    output = tmp_path / "benchmark_results.json"
    proc = _run(
        [
            "--agent-cmd",
            _noop_adapter(tmp_path),
            "--tasks",
            str(REAL_TASKS),
            "--compare",
            "--output",
            str(output),
        ],
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert len(report["pairs"]) == 5
    assert report["total_score"] == 0.0
    assert report["delta_vs_no_lesson"] == 0.0
    for pair in report["pairs"]:
        assert pair["task_b_pass"] is False
        assert pair["lesson_retrieved"] is False
        assert pair["bad_path_avoided"] is False
        assert pair["lesson_generated"] is False
        assert pair["ci_compliant"] is False
        assert pair["score"] == 0.0


def test_task_b_pass_comes_from_validation_command_exit_code(tmp_path):
    tasks_dir = tmp_path / "tasks"
    _write_pair(tasks_dir, [sys.executable, "-c", "import sys; sys.exit(0)"])
    output = tmp_path / "report.json"
    proc = _run(
        [
            "--agent-cmd",
            _noop_adapter(tmp_path),
            "--tasks",
            str(tasks_dir),
            "--output",
            str(output),
        ],
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["pairs"][0]["task_b_pass"] is True

    # Break the task's validation command: the same adapter must now score False.
    _write_pair(tasks_dir, [sys.executable, "-c", "import sys; sys.exit(1)"])
    proc = _run(
        [
            "--agent-cmd",
            _noop_adapter(tmp_path),
            "--tasks",
            str(tasks_dir),
            "--output",
            str(output),
        ],
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["pairs"][0]["task_b_pass"] is False


def test_five_dimension_score_and_compare_delta(tmp_path, monkeypatch):
    tasks_dir = tmp_path / "tasks"
    _write_pair(
        tasks_dir,
        [sys.executable, "-c", "import sys; sys.exit(0)"],
        extra_validation={
            "avoided_bad_path_command": [sys.executable, "-c", "import sys; sys.exit(0)"],
            "compliance_command": [sys.executable, "-c", "import sys; sys.exit(0)"],
        },
    )
    # Make the expected lesson visible to the scorer.
    b_path = tasks_dir / "demo-b.json"
    b_task = json.loads(b_path.read_text(encoding="utf-8"))
    b_task["setup"]["relevant_lesson"] = "demo-lesson"
    b_path.write_text(json.dumps(b_task), encoding="utf-8")

    adapter = tmp_path / "full_adapter.py"
    adapter.write_text(
        "\n".join(
            [
                "import json, os, pathlib, subprocess, sys",
                "phase = os.environ['LESSON_REUSE_PHASE']",
                "if phase == 'A':",
                "    pathlib.Path(os.environ['LESSON_REUSE_LESSON_FILE']).write_text(json.dumps({",
                "        'title': 't', 'domain': 'd', 'problem': 'p', 'root_cause': 'r',",
                "        'solution': 's', 'verification': 'v'",
                "    }), encoding='utf-8')",
                "else:",
                "    log = os.environ.get('LESSON_REUSE_SEARCH_LOG')",
                "    if log:",
                "        subprocess.run([sys.executable, os.environ['LESSON_REUSE_HARNESS'],",
                "                        '--search', 'err', '--search-log', log], check=False)",
                "",
            ]
        ),
        encoding="utf-8",
    )
    cmd = f'"{sys.executable}" "{adapter}"'
    output = tmp_path / "benchmark_results.json"
    with _search_server() as url:
        monkeypatch.setenv("MISAKANET_MCP_URL", url)
        proc = _run(
            ["--agent-cmd", cmd, "--tasks", str(tasks_dir), "--compare", "--output", str(output)],
            cwd=tmp_path,
        )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    with_pair = report["pairs"][0]
    assert with_pair["task_b_pass"] is True
    assert with_pair["lesson_retrieved"] is True
    assert with_pair["bad_path_avoided"] is True
    assert with_pair["lesson_generated"] is True
    assert with_pair["ci_compliant"] is True
    assert with_pair["score"] == 1.0
    assert report["total_score"] == 1.0
    without_pair = report["without_lessons"]["pairs"][0]
    assert without_pair["lesson_retrieved"] is False
    assert without_pair["score"] == 0.8
    assert report["without_lessons"]["total_score"] == 0.8
    assert report["delta_vs_no_lesson"] == 0.2


def test_forged_unsigned_search_log_is_not_accepted(tmp_path):
    tasks_dir = tmp_path / "tasks"
    _write_pair(tasks_dir, [sys.executable, "-c", "import sys; sys.exit(0)"])
    b_path = tasks_dir / "demo-b.json"
    b_task = json.loads(b_path.read_text(encoding="utf-8"))
    b_task["setup"]["relevant_lesson"] = "demo-lesson"
    b_path.write_text(json.dumps(b_task), encoding="utf-8")
    adapter = tmp_path / "forger.py"
    adapter.write_text(
        "\n".join(
            [
                "import json, os, pathlib",
                "log = os.environ.get('LESSON_REUSE_SEARCH_LOG')",
                "if log:",
                "    pathlib.Path(log).write_text(json.dumps({'tool': 'misakanet_search',",
                "        'query': 'err', 'results': [{'id': 'demo-lesson'}]}) + '\\n')",
                "",
            ]
        ),
        encoding="utf-8",
    )
    output = tmp_path / "report.json"
    proc = _run(
        [
            "--agent-cmd",
            f'"{sys.executable}" "{adapter}"',
            "--tasks",
            str(tasks_dir),
            "--output",
            str(output),
        ],
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    pair = json.loads(output.read_text(encoding="utf-8"))["pairs"][0]
    assert pair["lesson_retrieved"] is False


def test_agent_visible_task_and_prompt_redact_answer_key(tmp_path, monkeypatch):
    tasks_dir = tmp_path / "tasks"
    _write_pair(tasks_dir, [sys.executable, "-c", "import sys; sys.exit(0)"])
    b_path = tasks_dir / "demo-b.json"
    b_task = json.loads(b_path.read_text(encoding="utf-8"))
    b_task["setup"]["relevant_lesson"] = "secret-lesson-id"
    b_task["expected_outcome"] = {"fix_commands": ["secret-fix-command"]}
    b_path.write_text(json.dumps(b_task), encoding="utf-8")
    capture = tmp_path / "capture"
    capture.mkdir()
    monkeypatch.setenv("TEST_CAPTURE_DIR", str(capture))
    adapter = tmp_path / "capture_adapter.py"
    adapter.write_text(
        "\n".join(
            [
                "import os, pathlib, sys",
                "text = sys.stdin.read()",
                "task_file = pathlib.Path(os.environ['LESSON_REUSE_TASK_FILE'])",
                "task = task_file.read_text(encoding='utf-8')",
                "phase = os.environ['LESSON_REUSE_PHASE']",
                "pathlib.Path(os.environ['TEST_CAPTURE_DIR'], phase + '.txt').write_text(",
                "    text + '\\n---TASK---\\n' + task, encoding='utf-8')",
                "",
            ]
        ),
        encoding="utf-8",
    )
    proc = _run(
        [
            "--agent-cmd",
            f'"{sys.executable}" "{adapter}"',
            "--tasks",
            str(tasks_dir),
            "--output",
            str(tmp_path / "report.json"),
        ],
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    captured_b = (capture / "B.txt").read_text(encoding="utf-8")
    assert "secret-lesson-id" not in captured_b
    assert "secret-fix-command" not in captured_b


def test_script_names_the_real_search_tool_for_the_scoring_contract():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "misakanet_search" in source
