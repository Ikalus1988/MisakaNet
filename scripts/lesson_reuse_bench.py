#!/usr/bin/env python3
"""LessonReuseBench: measure whether an agent reuses a prior lesson on a variant task.

The benchmark reads real A/B task pairs from ``tasks/reuse/*.json`` (grouped by their
``pair`` field), runs a caller-supplied adapter command on Task A and Task B with and
without the lesson pool, and scores five dimensions (40/20/15/15/10):

* ``task_b_pass``                - Task B's ``validation.command`` exits 0
* ``correct_lesson_retrieved``   - a signed record from the harness ``--search`` helper
                                    (real ``misakanet_search`` call) returned the task's
                                    ``setup.relevant_lesson`` (with-lessons arm only)
* ``avoided_known_bad_path``     - optional ``validation.avoided_bad_path_command`` exits 0
* ``generated_reusable_lesson``  - Task A wrote a schema-valid lesson to
                                    ``$LESSON_REUSE_LESSON_FILE``
* ``ci_pr_compliance``           - optional ``validation.compliance_command`` exits 0

Nothing here is simulated: a dimension whose evidence is missing is ``False`` and the
score is zero. The adapter command is the only integration point with a concrete agent.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, NoReturn

REPO = Path(__file__).resolve().parents[1]
DEFAULT_TASKS_DIR = REPO / "tasks" / "reuse"
DEFAULT_MCP_URL = os.environ.get("MISAKANET_MCP_URL", "https://misakanet.org/mcp")

REQUIRED_TASK_FIELDS = (
    "name",
    "pair",
    "phase",
    "description",
    "setup",
    "expected_outcome",
    "validation",
)
LESSON_FIELDS = ("title", "domain", "problem", "root_cause", "solution", "verification")
WEIGHTS = (
    ("task_b_pass", 40),
    ("correct_lesson_retrieved", 20),
    ("avoided_known_bad_path", 15),
    ("generated_reusable_lesson", 15),
    ("ci_pr_compliance", 10),
)


def _fail(message: str) -> NoReturn:
    raise SystemExit(f"lesson_reuse_bench: {message}")


def load_pairs(tasks_dir: Path) -> list[dict[str, Any]]:
    """Load real task files and pair them by ``pair`` / ``phase``."""
    if not tasks_dir.is_dir():
        _fail(f"--tasks is not a directory: {tasks_dir}")
    by_pair: dict[str, dict[str, dict[str, Any]]] = {}
    for path in sorted(tasks_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            _fail(f"cannot read task file {path}: {exc}")
        missing = [k for k in REQUIRED_TASK_FIELDS if k not in data]
        if missing:
            _fail(f"{path} is missing fields: {', '.join(missing)}")
        phase = data.get("phase")
        if phase not in ("A", "B"):
            _fail(f"{path} has invalid phase {phase!r} (expected A or B)")
        pair_name = data.get("pair")
        slots = by_pair.setdefault(pair_name, {})
        if phase in slots:
            _fail(f"duplicate phase {phase} for pair {pair_name!r}")
        slots[phase] = {**data, "_source": path}

    if not by_pair:
        _fail(f"no task files found in {tasks_dir}")
    pairs = []
    for pair_name in sorted(by_pair):
        slots = by_pair[pair_name]
        missing_phases = [p for p in ("A", "B") if p not in slots]
        if missing_phases:
            _fail(f"pair {pair_name!r} is missing phase(s): {', '.join(missing_phases)}")
        pairs.append({"name": pair_name, "A": slots["A"], "B": slots["B"]})
    return pairs


def _visible_task(task: dict[str, Any]) -> dict[str, Any]:
    """Return the agent-visible task copy: no answer key (relevant_lesson / expected outcome)."""
    setup = task.get("setup") or {}
    visible_setup = {
        key: value
        for key, value in setup.items()
        if key not in ("relevant_lesson", "expected_artifact")
    }
    return {
        "name": task["name"],
        "pair": task["pair"],
        "phase": task["phase"],
        "description": task["description"],
        "setup": visible_setup,
    }


def _task_prompt(task: dict[str, Any], with_lessons: bool) -> str:
    lines = [
        f"Task: {task['name']} (pair {task['pair']}, phase {task['phase']})",
        task["description"],
        "Setup: " + json.dumps(task["setup"], ensure_ascii=False),
    ]
    if task["phase"] == "B":
        if with_lessons:
            lines.append(
                "Lesson pool: available. Record real MisakaNet searches in "
                "$LESSON_REUSE_SEARCH_LOG using the harness helper: "
                'python3 "$LESSON_REUSE_HARNESS" --search "<query>" '
                '--search-log "$LESSON_REUSE_SEARCH_LOG"'
            )
        else:
            lines.append("Lesson pool: unavailable. Debug from scratch.")
    return "\n".join(lines) + "\n"


def _run_process(
    command: str | list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: int,
    stdin_text: str | None = None,
) -> tuple[int, str]:
    """Run a command; return (exit code, combined output). Never raises on a normal failure."""
    try:
        proc = subprocess.run(
            command,
            shell=isinstance(command, str),
            cwd=str(cwd),
            env=env,
            input=stdin_text,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, proc.stdout or ""
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
        return 124, out + f"\n[timed out after {timeout}s]"
    except OSError as exc:
        return 127, f"[could not execute command: {exc}]"


def _exec_validation(
    spec: Any,
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: int,
) -> tuple[bool, dict[str, Any]]:
    if spec is None:
        return False, {"declared": False, "exit_code": None, "note": "no command declared"}
    if not isinstance(spec, (str, list)) or (
        isinstance(spec, list) and not all(isinstance(x, str) for x in spec)
    ):
        return False, {
            "declared": True,
            "exit_code": None,
            "note": "command must be a string or argv list",
        }
    rc, out = _run_process(spec, cwd=cwd, env=env, timeout=timeout)
    return rc == 0, {
        "declared": True,
        "exit_code": rc,
        "output_tail": out[-400:],
    }


def _valid_lesson_file(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    return all(isinstance(data.get(field), str) and data[field].strip() for field in LESSON_FIELDS)


def _record_signature(record: dict[str, Any], token: str) -> str:
    body = {key: value for key, value in record.items() if key != "signature"}
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    return hmac.new(token.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


def _search_log_retrieved(log_path: Path, expected_lesson: str | None, token: str | None) -> bool:
    if not expected_lesson or not token or not log_path.is_file():
        return False
    expected = str(expected_lesson).strip().lower()
    if not expected:
        return False
    for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict):
            continue
        if record.get("tool") != "misakanet_search":
            continue
        signature = record.get("signature")
        if not isinstance(signature, str) or not hmac.compare_digest(
            signature, _record_signature(record, token)
        ):
            continue
        results = record.get("results") or []
        if not isinstance(results, list):
            continue
        for result in results:
            if not isinstance(result, dict):
                continue
            blob = " ".join(str(result.get(k, "")) for k in ("id", "slug", "path", "title")).lower()
            if expected in blob:
                return True
    return False


def _score(dimensions: dict[str, bool]) -> float:
    total = sum(weight for key, weight in WEIGHTS if dimensions.get(key))
    return round(total / 100.0, 4)


def run_arm(
    agent_cmd: str,
    pairs: list[dict[str, Any]],
    *,
    with_lessons: bool,
    timeout: int,
) -> dict[str, Any]:
    pair_results = []
    with tempfile.TemporaryDirectory(prefix="lesson-reuse-bench-") as tmp:
        root = Path(tmp)
        for pair in pairs:
            a_dir = root / f"{pair['name']}-a"
            b_dir = root / f"{pair['name']}-b"
            a_dir.mkdir(parents=True, exist_ok=True)
            b_dir.mkdir(parents=True, exist_ok=True)

            lesson_file = a_dir / "lesson.json"
            output_a = a_dir / "agent_output.log"
            output_b = b_dir / "agent_output.log"
            task_a_file = a_dir / "task.json"
            task_b_file = b_dir / "task.json"
            task_a_file.write_text(
                json.dumps(_visible_task(pair["A"]), ensure_ascii=False, indent=2), encoding="utf-8"
            )
            task_b_file.write_text(
                json.dumps(_visible_task(pair["B"]), ensure_ascii=False, indent=2), encoding="utf-8"
            )
            search_log = root / f"{pair['name']}-search.jsonl"
            search_token = secrets.token_hex(16)
            base_env = os.environ.copy()
            base_env.update(
                {
                    "LESSON_REUSE_PAIR": pair["name"],
                    "LESSON_REUSE_WITH_LESSONS": "1" if with_lessons else "0",
                    "LESSON_REUSE_HARNESS": str(Path(__file__).resolve()),
                }
            )

            env_a = {
                **base_env,
                "LESSON_REUSE_PHASE": "A",
                "LESSON_REUSE_TASK_FILE": str(task_a_file),
                "LESSON_REUSE_WORKDIR": str(a_dir),
                "LESSON_REUSE_LESSON_FILE": str(lesson_file),
                "LESSON_REUSE_OUTPUT_FILE": str(output_a),
            }
            env_b = {
                **base_env,
                "LESSON_REUSE_PHASE": "B",
                "LESSON_REUSE_TASK_FILE": str(task_b_file),
                "LESSON_REUSE_WORKDIR": str(b_dir),
                "LESSON_REUSE_LESSON_FILE": str(b_dir / "lesson.json"),
                "LESSON_REUSE_OUTPUT_FILE": str(output_b),
            }
            if with_lessons:
                env_b["LESSON_REUSE_SEARCH_LOG"] = str(search_log)
                env_b["LESSON_REUSE_SEARCH_TOKEN"] = search_token
            else:
                env_b.pop("LESSON_REUSE_SEARCH_LOG", None)
                env_b.pop("LESSON_REUSE_SEARCH_TOKEN", None)

            rc_a, out_a = _run_process(
                agent_cmd,
                cwd=a_dir,
                env=env_a,
                timeout=timeout,
                stdin_text=_task_prompt(_visible_task(pair["A"]), with_lessons),
            )
            output_a.write_text(out_a, encoding="utf-8")
            lesson_generated = _valid_lesson_file(lesson_file)
            task_a_pass, task_a_detail = _exec_validation(
                pair["A"]["validation"].get("command"), cwd=a_dir, env=env_a, timeout=timeout
            )

            rc_b, out_b = _run_process(
                agent_cmd,
                cwd=b_dir,
                env=env_b,
                timeout=timeout,
                stdin_text=_task_prompt(_visible_task(pair["B"]), with_lessons),
            )
            output_b.write_text(out_b, encoding="utf-8")

            validation_b = pair["B"]["validation"]
            task_b_pass, task_b_detail = _exec_validation(
                validation_b.get("command"), cwd=b_dir, env=env_b, timeout=timeout
            )
            avoided, avoided_detail = _exec_validation(
                validation_b.get("avoided_bad_path_command"), cwd=b_dir, env=env_b, timeout=timeout
            )
            compliance, compliance_detail = _exec_validation(
                validation_b.get("compliance_command"), cwd=b_dir, env=env_b, timeout=timeout
            )
            expected_lesson = (pair["B"].get("setup") or {}).get("relevant_lesson")
            correct_retrieved = with_lessons and _search_log_retrieved(
                search_log, expected_lesson, search_token if with_lessons else None
            )
            if search_log.is_file():
                search_lines = search_log.read_text(encoding="utf-8", errors="replace").splitlines()
                search_entries = sum(1 for line in search_lines if line.strip())
            else:
                search_entries = 0

            dimensions = {
                "task_b_pass": task_b_pass,
                "correct_lesson_retrieved": correct_retrieved,
                "avoided_known_bad_path": avoided,
                "generated_reusable_lesson": lesson_generated,
                "ci_pr_compliance": compliance,
            }
            pair_results.append(
                {
                    "name": pair["name"],
                    "task_a_file": pair["A"]["_source"].name,
                    "task_b_file": pair["B"]["_source"].name,
                    "task_a_pass": task_a_pass,
                    "task_b_pass": task_b_pass,
                    "lesson_retrieved": correct_retrieved,
                    "bad_path_avoided": avoided,
                    "lesson_generated": lesson_generated,
                    "ci_compliant": compliance,
                    "score": _score(dimensions),
                    "details": {
                        "agent_exit_codes": {"A": rc_a, "B": rc_b},
                        "task_a_validation": task_a_detail,
                        "task_b_validation": task_b_detail,
                        "avoided_bad_path_validation": avoided_detail,
                        "compliance_validation": compliance_detail,
                        "expected_lesson": expected_lesson,
                        "search_log_entries": search_entries,
                    },
                }
            )
    total = (
        round(sum(p["score"] for p in pair_results) / len(pair_results), 4) if pair_results else 0.0
    )
    return {
        "with_lessons": with_lessons,
        "pairs": pair_results,
        "total_score": total,
    }


def misakanet_search(
    query: str,
    *,
    top: int = 5,
    log_path: Path | None = None,
    url: str | None = None,
    timeout: int = 30,
    token: str | None = None,
) -> dict[str, Any]:
    """Call the hosted ``misakanet_search`` tool and optionally log the real call."""
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "misakanet_search",
            "arguments": {"query": query, "top": top, "detail": "summary"},
        },
    }
    request = urllib.request.Request(
        url or DEFAULT_MCP_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "MCP-Protocol-Version": "2025-06-18",
            "Origin": "https://misakanet.org",
        },
        method="POST",
    )
    record: dict[str, Any] = {
        "tool": "misakanet_search",
        "query": query,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "results": [],
    }
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        result = body.get("result", body) if isinstance(body, dict) else {}
        structured = result.get("structuredContent") if isinstance(result, dict) else None
        data: Any = structured
        if data is None and isinstance(result, dict):
            content = result.get("content") or []
            if content and isinstance(content, list) and isinstance(content[0], dict):
                text = content[0].get("text", "")
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    data = {"raw": text}
        if isinstance(data, dict):
            results = data.get("results") or []
        elif isinstance(data, list):
            results = data
        else:
            results = []
        record["results"] = results if isinstance(results, list) else []
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"
    if log_path is not None:
        if token:
            record["signature"] = _record_signature(record, token)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def _write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run LessonReuseBench on real A/B task pairs")
    parser.add_argument(
        "--dry-run", action="store_true", help="validate task files and list pairs (no agent runs)"
    )
    parser.add_argument(
        "--agent-cmd", help="adapter command run once per task (prompt on stdin, task env vars set)"
    )
    parser.add_argument(
        "--agent-name", default=None, help="label stored in the report (default: --agent-cmd)"
    )
    parser.add_argument(
        "--tasks", default=str(DEFAULT_TASKS_DIR), help="directory containing A/B task JSON files"
    )
    parser.add_argument(
        "--compare", action="store_true", help="run both with-lessons and without-lessons arms"
    )
    parser.add_argument("--output", default="benchmark_results.json", help="report JSON path")
    parser.add_argument("--timeout", type=int, default=300, help="per-command timeout in seconds")
    parser.add_argument(
        "--search", help="call the hosted misakanet_search tool for QUERY and print results"
    )
    parser.add_argument(
        "--search-log", help="append the real search call record to this JSONL file (with --search)"
    )
    parser.add_argument("--top", type=int, default=5, help="top-k results for --search")
    args = parser.parse_args(argv)

    if args.search is not None:
        log_path = Path(args.search_log) if args.search_log else None
        token = os.environ.get("LESSON_REUSE_SEARCH_TOKEN")
        record = misakanet_search(args.search, top=args.top, log_path=log_path, token=token)
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return 1 if record.get("error") else 0

    tasks_dir = Path(args.tasks)
    pairs = load_pairs(tasks_dir)

    if args.dry_run:
        print(f"{len(pairs)} pairs loaded from {tasks_dir}:")
        for pair in pairs:
            print(f"  {pair['name']}: {pair['A']['_source'].name}, {pair['B']['_source'].name}")
        return 0

    if not args.agent_cmd:
        parser.error("--agent-cmd is required unless --dry-run is given")

    timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with_arm = run_arm(args.agent_cmd, pairs, with_lessons=True, timeout=args.timeout)
    report: dict[str, Any] = {
        "agent": args.agent_name or args.agent_cmd,
        "timestamp": timestamp,
        "pairs": with_arm["pairs"],
        "total_score": with_arm["total_score"],
        "with_lessons": with_arm,
    }
    if args.compare:
        without_arm = run_arm(args.agent_cmd, pairs, with_lessons=False, timeout=args.timeout)
        report["without_lessons"] = without_arm
        report["delta_vs_no_lesson"] = round(
            with_arm["total_score"] - without_arm["total_score"], 4
        )

    output_path = Path(args.output)
    _write_report(output_path, report)
    print(f"Wrote {output_path} ({len(pairs)} pairs)")
    print(f"With lessons total_score: {with_arm['total_score']:.4f}")
    if args.compare:
        print(f"Without lessons total_score: {report['without_lessons']['total_score']:.4f}")
        print(f"Delta: {report['delta_vs_no_lesson']:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
