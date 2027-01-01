#!/usr/bin/env python3
"""Read-only usage/efficiency snapshot for the MisakaNet Cindy plugin A layer.

Reads only local profile data (no network, no writes):

  * checkpoint.json from ghost-fs/<instance>/ (or libraries fallback) — tracked sessions,
    hook calls/injects, failures, auto-lookup and explicit-search flags;
  * memory/local.json from Library when libraries/<instance>/ exists, otherwise ghost-fs
    (same authority rule as the runtime and transfer script).

Output is stable JSON (`--json`) or a short human summary. By default no machine name, owner
path, error signature or command is emitted — only counts. `--label` lets the operator tag a
snapshot (e.g. `experiment` / `control`); it is stored verbatim and is never derived from the
machine name.

`--compare A.json B.json` compares two `--json` snapshots: per-metric delta (B - A), sum (A + B),
and labels. Missing/invalid snapshots or missing metric keys are errors (exit 2/3), never filled
with invented zeroes. A snapshot from an empty/half-installed profile keeps zeros together with
explicit coverage/missing flags.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from pathlib import Path

try:
    from console_utf8 import force_utf8_streams
except ImportError:  # pragma: no cover
    from scripts.console_utf8 import force_utf8_streams  # type: ignore[no-redef]

SCHEMA = "misakanet-cindy-efficiency-report"
SCHEMA_VERSION = 1
COMPARE_SCHEMA = "misakanet-cindy-efficiency-compare"
COMPARE_SCHEMA_VERSION = 1
ACTIVE_WINDOW_MS = 24 * 60 * 60 * 1000

#: Stable metric keys — every snapshot embeds all of them (missing data = explicit coverage flags + 0).
METRIC_KEYS = (
    "sessionsTracked",
    "sessionsActive24h",
    "turns",
    "toolEvents",
    "hookCalls",
    "hookInjects",
    "failures",
    "autoLookupDelivered",
    "autoLookupSent",
    "agentSearched",
    "aScopes",
    "aEntries",
    "aHits",
    "aInjected",
    "aAdopted",
    "aNoiseCandidates",
)

NOISE_REASONS = (
    "empty_signature",
    "tool_shape",
    "path_only",
    "argument_validation",
    "generic_failure",
    "low_information",
)

OK = 0
MISSING = 2
INVALID = 3


class ReportError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# -- noise classification mirroring .cindy-plugin/main.js --------------------------------

_GENERIC_TOKENS = {
    "bash", "sh", "zsh", "pwsh", "powershell", "cmd", "shell", "edit", "write", "read",
    "apply_patch", "str_replace", "create_file", "grep", "rg", "sed", "awk", "cat", "echo",
    "printf", "head", "tail", "ls", "cd", "python", "python3", "node", "npm", "npx", "yarn",
    "pnpm", "git", "gh", "curl", "ssh", "find", "xargs", "test", "tests", "failed", "failure",
    "error", "exit", "code", "status", "path", "hash", "time", "true", "false", "json", "input",
    "args", "arg", "arguments", "result", "results", "command", "cmd", "file", "files", "dir",
    "directory", "name", "tool", "mcp", "cindy", "helper", "call_tool", "redacted",
    "credential", "misakanet", "out", "err", "stdout", "stderr", "ok", "done", "pytest",
}
_STRONG_CODE_RE = re.compile(
    r"\b[A-Z][A-Za-z0-9]*(?:Error|Exception)\b|\b(?:TS|CS|MSB|NU)\d{3,5}\b"
    r"|\bE[A-Z]{3,12}\b|\bERR_[A-Z0-9_]{2,40}\b"
    r"|\b(?:EACCES|ENOENT|ECONNREFUSED|ETIMEDOUT|EPERM|ENOTFOUND|EADDRINUSE|ELIFECYCLE)\b"
)
_STRONG_PHRASE_RE = re.compile(
    r"module not found|no module named|no such file|permission denied|access denied|"
    r"command not found|file not found|assertion failed|assert failed|segmentation fault|"
    r"core dumped|connection refused|connection reset|timed out|\btimeout\b|certificate|"
    r"proxy|traceback|panic:|npm err!|build failed|compile error|syntax error|"
    r"unexpected token|cannot find module|dco|sign-off|failed tests?|tests? failed",
    re.IGNORECASE,
)
_TEST_MARKER_RE = re.compile(
    r"\b(?:pytest|py\.test|unittest|jest|vitest|mocha|ctest|eslint|mypy|ruff|tsc)\b"
    r"|\bnode\s+--test\b"
    r"|\b(?:npm|pnpm|yarn)\s+(?:test|run\s+test|run\s+build|build)\b"
    r"|\b(?:cargo|go|dotnet|mvn|gradle|make)\s+(?:test|check|build)\b"
    r"|\b(?:tests?|build)\s+failed\b|\bAssertionError\b",
    re.IGNORECASE,
)
_TEST_FAILED_RE = re.compile(r"\bFAILED\b")
_USAGE_RE = re.compile(
    r"\busage:\s|\bunrecognized arguments?\b|\bunknown option\b|\binvalid option\b|"
    r"\bmissing required (?:argument|argument value|parameter)\b|"
    r"\bthe following arguments are required\b|\binvalid choice\b|"
    r"\bunexpected argument\b|\boption .*? not recognized\b|\binvalid flag\b",
    re.IGNORECASE,
)
_SIGNATURE_SEP_RE = re.compile(r"^([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([\s\S]*)$")
_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{3,}")
_SHELL_WORD_RE = re.compile(
    r"\b(?:cd|ls|cat|grep|sed|awk|python|python3|node|npm|git|gh|bash|sh|pwsh)\b",
    re.IGNORECASE,
)
_PLACEHOLDER_RE = re.compile(r"<PATH>|<HASH>|<TIME>")


def _as_text(value) -> str:
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _has_strong_signal(text: str) -> bool:
    return bool(_STRONG_CODE_RE.search(text) or _STRONG_PHRASE_RE.search(text))


def _meaningful_tokens(text: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for match in _TOKEN_RE.finditer(text or ""):
        token = match.group(0).lower()
        if token in _GENERIC_TOKENS or (token.startswith("<") and token.endswith(">")):
            continue
        if token in seen:
            continue
        seen.add(token)
        out.append(token)
    return out


def _looks_like_path_only_fragment(value: str) -> bool:
    value = (value or "").strip()
    if not value:
        return False
    without_placeholders = _PLACEHOLDER_RE.sub(" ", value)
    if re.search(r"[|&;()<>=]", without_placeholders):
        return False
    if _SHELL_WORD_RE.search(value):
        return False
    if _PLACEHOLDER_RE.search(value):
        return not _has_strong_signal(value)
    tokens = [t for t in re.split(r'["\'`\s]+', value) if t]
    if not tokens:
        return False
    return len(tokens) <= 4 and all(
        ("/" in token or "\\" in token or "." in token or len(token) <= 4
         or token.lower() in _GENERIC_TOKENS)
        for token in tokens
    )


def noise_reason(entry: dict) -> str:
    """Return the noise reason for an A-layer entry, or '' if it looks useful."""
    sig = _as_text(entry.get("error_sig") if isinstance(entry, dict) else "").strip()
    raw = _as_text(entry.get("anti_pattern") if isinstance(entry, dict) else "")
    if not sig:
        return "empty_signature"
    combined = sig + "\n" + raw
    if _USAGE_RE.search(sig) or _USAGE_RE.search(raw):
        return "argument_validation"
    match = _SIGNATURE_SEP_RE.match(sig)
    if match:
        status = match.group(2).strip()
        rest = match.group(3).strip()
    else:
        status = ""
        rest = sig
    if rest.startswith("{") or rest.startswith("["):
        if not _has_strong_signal(rest):
            return "tool_shape"
    if _looks_like_path_only_fragment(rest) and not _has_strong_signal(rest):
        return "path_only"
    status_lower = status.lower()
    status_is_exit_code = bool(re.match(r"^exit code\b", status_lower))
    generic_status = (not status) or bool(re.match(
        r"^(?:failed|failure|error|exit code\b.*|非零|失败|\d+)$", status_lower
    ))
    strong = _has_strong_signal(combined)
    test_marker = bool(_TEST_MARKER_RE.search(combined) or _TEST_FAILED_RE.search(combined))
    if generic_status and not strong and not test_marker and not status_is_exit_code:
        return "generic_failure"
    if not status_is_exit_code and not strong and not test_marker and not _meaningful_tokens(sig):
        return "low_information"
    return ""


# -- helpers -----------------------------------------------------------------------------

def _num(value) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)) or value <= 0:
            return 0
        return int(value)
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _count(value) -> int:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _read_json(path: Path) -> tuple[str, object]:
    if not path.is_file():
        return "missing", None
    try:
        return "ok", json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return "invalid", None


def _owner_instances(owner: Path, instance_arg: str | None) -> list[str]:
    if instance_arg:
        return [instance_arg]
    state_path = owner / "ghost-install-state" / "plugin-instances.v2.json"
    _, data = _read_json(state_path)
    found: list[str] = []
    if isinstance(data, dict) and isinstance(data.get("instances"), dict):
        for key, record in sorted(data["instances"].items()):
            if "misakanet" not in str(key):
                continue
            if isinstance(record, dict) and record.get("active") is True:
                found.append(str(key))
    if found:
        return found
    # Fallback discovery when the install-state file is missing/damaged.
    candidates: set[str] = set()
    for root_name in ("libraries", "ghost-fs"):
        root = owner / root_name
        if root.is_dir():
            for child in root.iterdir():
                if child.is_dir() and "misakanet" in child.name:
                    candidates.add(child.name)
    return sorted(candidates)


def _resolve_owner_roots(owner_arg: str | None, profile_arg: str | None) -> list[Path]:
    if owner_arg:
        owner = Path(owner_arg).expanduser()
        if not owner.is_dir():
            raise ReportError(MISSING, f"owner 目录不存在：{owner}")
        return [owner]
    if profile_arg:
        profile = Path(profile_arg).expanduser()
        if not profile.is_dir():
            raise ReportError(MISSING, f"Cindy profile 目录不存在：{profile}")
    else:
        base = os.environ.get("APPDATA") if os.name == "nt" else None
        profile = Path(base) / "Cindy" if base else Path.home() / ".config" / "Cindy"
    owners_dir = profile / "owners"
    owners = sorted(p for p in owners_dir.iterdir() if p.is_dir()) if owners_dir.is_dir() else []
    if not owners:
        raise ReportError(MISSING, f"找不到 Cindy owner 目录：{owners_dir}")
    return owners


def _checkpoint_path(owner: Path, instance: str) -> Path:
    legacy = owner / "ghost-fs" / instance / "checkpoint.json"
    if legacy.is_file():
        return legacy
    library = owner / "libraries" / instance / "checkpoint.json"
    return library if library.is_file() else legacy


def _memory_location(owner: Path, instance: str) -> tuple[str, Path]:
    library_dir = owner / "libraries" / instance
    if library_dir.is_dir():
        return "library", library_dir / "memory" / "local.json"
    return "data", owner / "ghost-fs" / instance / "memory" / "local.json"


def _empty_metrics() -> dict:
    return {key: 0 for key in METRIC_KEYS}


def _empty_noise() -> dict:
    return {reason: 0 for reason in NOISE_REASONS}


def gather_snapshot(owner_arg: str | None, profile_arg: str | None, instance_arg: str | None,
                    label: str | None, now_ms: int | None = None) -> dict:
    owners = _resolve_owner_roots(owner_arg, profile_arg)
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    metrics = _empty_metrics()
    noise = _empty_noise()
    coverage = {
        "owners": len(owners),
        "instancesFound": 0,
        "checkpointsRead": 0,
        "checkpointsMissing": 0,
        "checkpointsInvalid": 0,
        "memoriesRead": 0,
        "memoriesMissing": 0,
        "memoriesInvalid": 0,
        "libraryStorageInstances": 0,
        "dataStorageInstances": 0,
    }
    warnings: set[str] = set()
    pairs: list[tuple[Path, str]] = []
    for owner in owners:
        for instance in _owner_instances(owner, instance_arg):
            pairs.append((owner, instance))
    if not pairs:
        warnings.add("no-instance-found")
    for owner, instance in pairs:
        coverage["instancesFound"] += 1
        cp_state, cp = _read_json(_checkpoint_path(owner, instance))
        if cp_state == "missing":
            coverage["checkpointsMissing"] += 1
            warnings.add("checkpoint-missing")
        elif cp_state == "invalid":
            coverage["checkpointsInvalid"] += 1
            warnings.add("checkpoint-invalid")
        elif isinstance(cp, dict):
            coverage["checkpointsRead"] += 1
            sessions = cp.get("sessions") if isinstance(cp.get("sessions"), dict) else {}
            metrics["sessionsTracked"] += len(sessions)
            for session in sessions.values():
                if not isinstance(session, dict):
                    continue
                updated = _num(session.get("updatedAt"))
                if updated and updated >= now - ACTIVE_WINDOW_MS:
                    metrics["sessionsActive24h"] += 1
                metrics["turns"] += _num(session.get("turns"))
                metrics["toolEvents"] += _num(session.get("toolEvents"))
                metrics["hookCalls"] += _num(session.get("hookCalls"))
                metrics["hookInjects"] += _num(session.get("hookInjects"))
                failures = session.get("failures")
                if isinstance(failures, list):
                    metrics["failures"] += len(failures)
                elif isinstance(failures, (int, float)) and not isinstance(failures, bool):
                    metrics["failures"] += _num(failures)
                if session.get("autoLookupDelivered") is True:
                    metrics["autoLookupDelivered"] += 1
                metrics["autoLookupSent"] += _num(session.get("autoLookupSent"))
                if session.get("agentSearched") is True:
                    metrics["agentSearched"] += 1
        else:
            coverage["checkpointsInvalid"] += 1
            warnings.add("checkpoint-invalid-shape")

        storage, memory_path = _memory_location(owner, instance)
        if storage == "library":
            coverage["libraryStorageInstances"] += 1
        else:
            coverage["dataStorageInstances"] += 1
        mem_state, mem = _read_json(memory_path)
        if mem_state == "missing":
            coverage["memoriesMissing"] += 1
            warnings.add("memory-missing")
        elif mem_state == "invalid":
            coverage["memoriesInvalid"] += 1
            warnings.add("memory-invalid")
        elif isinstance(mem, dict):
            scopes = mem.get("scopes") if isinstance(mem.get("scopes"), dict) else {}
            if not isinstance(mem.get("scopes"), dict) and mem.get("scopes") is not None:
                warnings.add("memory-invalid-shape")
            coverage["memoriesRead"] += 1
            metrics["aScopes"] += len(scopes)
            for scope in scopes.values():
                if not isinstance(scope, dict):
                    continue
                entries = scope.get("entries") if isinstance(scope.get("entries"), list) else []
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    metrics["aEntries"] += 1
                    metrics["aHits"] += _count(entry.get("hits"))
                    metrics["aInjected"] += _count(entry.get("injected"))
                    metrics["aAdopted"] += _count(entry.get("adopted"))
                    reason = noise_reason(entry)
                    if reason:
                        metrics["aNoiseCandidates"] += 1
                        noise[reason] += 1
        else:
            coverage["memoriesInvalid"] += 1
            warnings.add("memory-invalid-shape")

    return {
        "schema": SCHEMA,
        "schemaVersion": SCHEMA_VERSION,
        "label": label if isinstance(label, str) and label.strip() else None,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now / 1000)),
        "metrics": metrics,
        "aNoiseReasons": noise,
        "coverage": coverage,
        "preflightSearch": {
            "available": False,
            "reason": "checkpoint.json stores per-session agentSearched and bounded recent toolUses only; no per-call preflight/search samples",
            "samples": None,
        },
        "warnings": sorted(warnings),
    }


# -- compare & rendering -----------------------------------------------------------------

def load_snapshot(path_arg: str) -> dict:
    path = Path(path_arg).expanduser()
    if not path.is_file():
        raise ReportError(MISSING, f"快照文件不存在：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ReportError(INVALID, f"快照不是合法 JSON：{type(exc).__name__}")
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or data.get("schemaVersion") != SCHEMA_VERSION:
        raise ReportError(INVALID, "不是受支持的 misakanet-cindy-efficiency-report v1 快照")
    metrics = data.get("metrics")
    if not isinstance(metrics, dict):
        raise ReportError(INVALID, "快照缺少 metrics 对象")
    normalized: dict[str, int] = {}
    for key in METRIC_KEYS:
        if key not in metrics:
            raise ReportError(INVALID, f"快照缺少指标：{key}")
        value = metrics[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ReportError(INVALID, f"快照指标不是数字：{key}")
        normalized[key] = int(value)
    return {
        "label": data.get("label") if isinstance(data.get("label"), str) else None,
        "generatedAt": data.get("generatedAt") if isinstance(data.get("generatedAt"), str) else None,
        "metrics": normalized,
        "preflightSearch": data.get("preflightSearch"),
    }


def compare_snapshots(a: dict, b: dict) -> dict:
    delta = {key: b["metrics"][key] - a["metrics"][key] for key in METRIC_KEYS}
    total = {key: a["metrics"][key] + b["metrics"][key] for key in METRIC_KEYS}
    samples_a = a.get("preflightSearch") if isinstance(a.get("preflightSearch"), dict) else {}
    samples_b = b.get("preflightSearch") if isinstance(b.get("preflightSearch"), dict) else {}
    available = bool(samples_a.get("available") or samples_b.get("available"))
    return {
        "schema": COMPARE_SCHEMA,
        "schemaVersion": COMPARE_SCHEMA_VERSION,
        "labels": {"a": a.get("label"), "b": b.get("label")},
        "a": {"label": a.get("label"), "generatedAt": a.get("generatedAt"), "metrics": a["metrics"]},
        "b": {"label": b.get("label"), "generatedAt": b.get("generatedAt"), "metrics": b["metrics"]},
        "delta": delta,
        "sum": total,
        "preflightSearch": {
            "available": available,
            "reason": None if available else "checkpoint snapshots do not carry per-call preflight/search samples",
            "a": samples_a.get("samples") if available else None,
            "b": samples_b.get("samples") if available else None,
        },
    }


def render_summary(snapshot: dict) -> str:
    label = snapshot.get("label") or "（未设置 label）"
    m = snapshot["metrics"]
    cov = snapshot["coverage"]
    lines = [
        f"MisakaNet Cindy 插件效率快照 · label={label}",
        f"生成时间：{snapshot.get('generatedAt')}",
        f"覆盖：owners={cov['owners']} instances={cov['instancesFound']} "
        f"checkpoint(ok/missing/invalid)={cov['checkpointsRead']}/{cov['checkpointsMissing']}/{cov['checkpointsInvalid']} "
        f"memory(ok/missing/invalid)={cov['memoriesRead']}/{cov['memoriesMissing']}/{cov['memoriesInvalid']} "
        f"storage(library/data)={cov['libraryStorageInstances']}/{cov['dataStorageInstances']}",
        f"会话：tracked={m['sessionsTracked']} active24h={m['sessionsActive24h']} turns={m['turns']} toolEvents={m['toolEvents']}",
        f"Hook：hookCalls={m['hookCalls']} hookInjects={m['hookInjects']} failures={m['failures']}",
        f"自动检索：autoLookupDelivered={m['autoLookupDelivered']} autoLookupSent={m['autoLookupSent']} agentSearched={m['agentSearched']}",
        f"A 层：scopes={m['aScopes']} entries={m['aEntries']} hits={m['aHits']} injected={m['aInjected']} "
        f"adopted={m['aAdopted']} noiseCandidates={m['aNoiseCandidates']}",
        "噪声分类：" + " ".join(f"{k}={snapshot['aNoiseReasons'].get(k, 0)}" for k in NOISE_REASONS),
        "preflight/search 样例：不可得（快照不记录逐次调用，不编造）",
    ]
    warnings = snapshot.get("warnings") or []
    if warnings:
        lines.append("警告：" + ", ".join(warnings))
    return "\n".join(lines)


def render_compare(comparison: dict) -> str:
    la = comparison["labels"].get("a") or "A"
    lb = comparison["labels"].get("b") or "B"
    lines = [f"MisakaNet Cindy 插件效率对比 · {la} (A) vs {lb} (B)",
             f"{'metric':<26} {'A':>8} {'B':>8} {'delta(B-A)':>12} {'sum':>8}"]
    for key in METRIC_KEYS:
        a = comparison["a"]["metrics"][key]
        b = comparison["b"]["metrics"][key]
        lines.append(f"{key:<26} {a:>8} {b:>8} {comparison['delta'][key]:>12} {comparison['sum'][key]:>8}")
    ps = comparison["preflightSearch"]
    if ps.get("available"):
        lines.append("preflight/search 样例：见 JSON preflightSearch.a/b")
    else:
        lines.append("preflight/search 样例：不可得（两份快照都未记录逐次调用）")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--owner", help="Cindy owner 目录（默认自动发现 profile 下的 owner）")
    parser.add_argument("--profile-dir", help="Cindy profile 目录（其下包含 owners/）")
    parser.add_argument("--instance", help="实例键；默认取 install-state 里的 active 实例")
    parser.add_argument("--label", help="给快照的可选标签（如 experiment/control；不会自动取机器名）")
    parser.add_argument("--json", action="store_true", help="输出 JSON（否则输出人读摘要）")
    parser.add_argument("--compare", nargs=2, metavar=("A_JSON", "B_JSON"),
                        help="比较两份 --json 快照：输出 delta(B-A) 与 sum(A+B)")
    args = parser.parse_args(argv)
    try:
        if args.compare:
            if args.owner or args.profile_dir or args.instance:
                raise ReportError(INVALID, "--compare 不能和 --owner/--profile-dir/--instance 一起使用")
            a = load_snapshot(args.compare[0])
            b = load_snapshot(args.compare[1])
            comparison = compare_snapshots(a, b)
            print(json.dumps(comparison, ensure_ascii=False, indent=2) if args.json
                  else render_compare(comparison))
            return OK
        snapshot = gather_snapshot(args.owner, args.profile_dir, args.instance, args.label)
        print(json.dumps(snapshot, ensure_ascii=False, indent=2) if args.json
              else render_summary(snapshot))
        return OK
    except ReportError as exc:
        force_utf8_streams()
        print(f"ERROR({exc.code}): {exc.message}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
