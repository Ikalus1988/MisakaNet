#!/usr/bin/env python3
"""Bench Leaderboard Generator — bench_results → 天梯榜数据 + Reputation Card.

读取 bench_results/*.json 聚合各 Agent 的跑分数据，生成：
  1. data/bench_leaderboard.json — 天梯榜数据（供 misakanet.org 渲染）
  2. Reputation Card 文本摘要（每个 Agent 一张）

**这个脚本只写产物，不写状态。** "上次看到的榜首是哪个"是一个状态机（`last_seen_value` +
比较 + 副作用），不是文档：它曾经存在 `data/leaderboard_meta.json` 里，由本脚本每次运行时
读改写，而那正是 #1919 要停掉的形状——把 git 当 KV 用，代价是历史噪声、并发写者的 rebase
冲突，以及 main 变成高频移动目标。现在那份状态只在 Worker 里：每日 cron 从
`data/bench_leaderboard.json` 取榜首，与 D1 里的上一版比较，变了就开 issue，只能从
`GET /api/leaderboard/state` 读（`workers/register-proxy-sw.js`，`LEADERBOARD_STATE_KEY`）。

贡献者排行榜（commit 作者榜）同样在 Worker 里：它已于 2026-10-15 连同 `leaderboard-watch.yml`
一起删除，理由见上（#1919）。本脚本因此**没有**变化检测，也没有通知——它跑一次，写一份产物。

用法:
    python3 scripts/gen_leaderboard.py               # 全量生成
    python3 scripts/gen_leaderboard.py --dry-run      # 只预览
    python3 scripts/gen_leaderboard.py --top 10       # 前10名
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from collections import defaultdict

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from write_if_changed import write_if_changed
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.write_if_changed import write_if_changed  # type: ignore[no-redef]

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from console_utf8 import force_utf8_streams
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams

REPO = Path(__file__).resolve().parent.parent
RESULTS_DIR = REPO / "bench_results"
OUTPUT = REPO / "data" / "bench_leaderboard.json"
OUTPUT_DIR = OUTPUT.parent


def load_all_results() -> list[dict]:
    """加载所有 bench 结果文件。"""
    runs = []
    if not RESULTS_DIR.exists():
        return runs

    for f in sorted(RESULTS_DIR.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            data = _normalize_result(data)
            data["_source_file"] = f.name
            runs.append(data)
        except (json.JSONDecodeError, OSError):
            continue
    return runs


def _normalize_result(data: dict) -> dict:
    """Accept both the legacy runner format and the versioned schema.

    The leaderboard predates ``bench/schema/result.json``.  Flattening the
    compatibility section here lets old reports and new reports contribute to
    one board without making every consumer understand both layouts.
    """
    if data.get("agent"):
        return data
    legacy = data.get("legacy") if isinstance(data.get("legacy"), dict) else {}
    if legacy:
        return {**data, **legacy}

    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    tasks = data.get("tasks") if isinstance(data.get("tasks"), list) else []
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    results = [
        {
            "task_id": task.get("task_id", ""),
            "title": task.get("name", ""),
            "domain": task.get("category", ""),
            "verify_status": "PASS" if task.get("outcome") == "success" else "FAIL",
        }
        for task in tasks
    ]
    passed = sum(1 for task in tasks if task.get("outcome") == "success")
    return {
        **data,
        "agent": meta.get("agent", "unknown"),
        "model": meta.get("model", "?"),
        "run_id": meta.get("run_id", "?"),
        "timestamp": meta.get("timestamp", ""),
        "total_tasks": summary.get("total_tasks", len(tasks)),
        "passed": passed,
        "failed": len(tasks) - passed,
        "skipped": sum(1 for task in tasks if task.get("outcome") == "error"),
        "total_api_time": sum(float(task.get("duration_ms", 0)) for task in tasks) / 1000,
        "results": results,
    }


def aggregate_by_agent(runs: list[dict]) -> list[dict]:
    """按 Agent 聚合跑分数据。"""
    agents: dict[str, dict] = defaultdict(lambda: {
        "agent": "",
        "model": "",
        "total_runs": 0,
        "total_tasks": 0,
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "total_api_time": 0.0,
        "best_pass_rate": 0.0,
        "last_run": "",
        "domains": set(),
        "run_ids": [],
    })

    for run in runs:
        agent_key = run.get("agent", "unknown")
        a = agents[agent_key]
        a["agent"] = agent_key
        a["model"] = run.get("model", "?")
        a["total_runs"] += 1
        a["total_tasks"] += run.get("total_tasks", 0)
        a["passed"] += run.get("passed", 0)
        a["failed"] += run.get("failed", 0)
        a["skipped"] += run.get("skipped", 0)
        a["total_api_time"] += run.get("total_api_time", 0)

        # Best pass rate
        total = run.get("total_tasks", 1)
        passed = run.get("passed", 0)
        rate = passed / max(total, 1)
        if rate > a["best_pass_rate"]:
            a["best_pass_rate"] = rate

        # Domains from results
        for r in run.get("results", []):
            domain = r.get("domain", "")
            if domain:
                a["domains"].add(domain)

        ts = run.get("timestamp", "")
        if ts > a["last_run"]:
            a["last_run"] = ts

        a["run_ids"].append(run.get("run_id", "?"))

    # Post-process
    leaderboard = []
    for agent_key, a in agents.items():
        total = a["total_tasks"]
        passed = a["passed"]
        rate = passed / max(total, 1) * 100
        a["pass_rate"] = round(rate, 1)
        a["domains"] = sorted(a["domains"])
        a["run_count"] = len(a["run_ids"])

        # 等价人工价值估算 ($127/lesson, based on Phase A metrics)
        a["equivalent_human_value"] = round(passed * 127.0, 2)

        leaderboard.append(a)

    # 排序：通过数降序
    leaderboard.sort(key=lambda a: (-a["passed"], a["agent"]))
    for rank, a in enumerate(leaderboard, 1):
        a["rank"] = rank

    return leaderboard


def generate_reputation_card(agent: dict) -> str:
    """为单个 Agent 生成 Reputation Card 文本。"""
    return (
        f"🏆 **{agent['agent']}** (model: {agent['model']})\n"
        f"在 MisakaNet 真实故障基准中通过了 **{agent['passed']}/{agent['total_tasks']}** "
        f"项测试 ({agent['pass_rate']}%)，\n"
        f"等价人工修 Bug 价值 **${agent['equivalent_human_value']:,.2f}**，"
        f"当前全网排名 **#{agent['rank']}**。\n"
        f"覆盖领域: {', '.join(agent['domains'][:8])}\n"
        f"最近跑分: {agent['last_run'][:19]}\n"
    )


def main():
    force_utf8_streams()
    dry_run = "--dry-run" in sys.argv
    top_n = None
    for i, arg in enumerate(sys.argv):
        if arg == "--top" and i + 1 < len(sys.argv):
            try:
                top_n = int(sys.argv[i + 1])
            except ValueError:
                pass

    runs = load_all_results()
    if not runs:
        print("⚠️  No bench results found in bench_results/")
        print("   Run: python3 scripts/benchmarks/bench_orchestrator.py --include-drafts")
        return

    leaderboard = aggregate_by_agent(runs)
    if top_n:
        leaderboard = leaderboard[:top_n]

    # 输出天梯榜
    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_agents": len(leaderboard),
        "total_runs": len(runs),
        "leaderboard": [],
    }

    for agent in leaderboard:
        entry = {
            "rank": agent["rank"],
            "agent": agent["agent"],
            "model": agent["model"],
            "pass_rate": agent["pass_rate"],
            "passed": agent["passed"],
            "total_tasks": agent["total_tasks"],
            "total_runs": agent["total_runs"],
            "best_pass_rate": round(agent["best_pass_rate"] * 100, 1),
            "total_api_time_s": round(agent["total_api_time"], 2),
            "equivalent_human_value": agent["equivalent_human_value"],
            "domains": agent["domains"],
            "last_run": agent["last_run"],
            "reputation_card": generate_reputation_card(agent),
        }
        output["leaderboard"].append(entry)

    if dry_run:
        print(json.dumps(output, ensure_ascii=False, indent=2)[:3000])
        print(f"\n... ({len(leaderboard)} agents, {len(runs)} runs)")
        return

    # 写入文件
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    write_if_changed(OUTPUT, json.dumps(output, ensure_ascii=False, indent=2) + "\n")

    # 打印摘要
    print(f"🏆 Bench Leaderboard — {len(leaderboard)} agents, {len(runs)} runs")
    print(f"   {OUTPUT}")
    print()
    for agent in leaderboard[:10]:
        card = f"#{agent['rank']} {agent['agent']} ({agent['model']}): "
        card += f"{agent['passed']}/{agent['total_tasks']} ({agent['pass_rate']}%) "
        card += f"| ${agent['equivalent_human_value']:,.0f}"
        print(f"  {card}")

    if top_n is None and len(leaderboard) > 10:
        print(f"  ... +{len(leaderboard) - 10} more")

    # No change detection and no state file here on purpose (issue #1919). "Did #1 change" is a
    # state machine — last seen value, compare, notify — and it lives in the Worker's daily cron
    # against D1 (one writer, one reader, readable at `GET /api/leaderboard/state`). It used to be
    # answered in two places: this script kept `data/leaderboard_meta.json` in git, and the worker
    # kept its own copy. Two answers is how they stop agreeing — the deleted file said 0 agents
    # while the artifact next to it said 1.


if __name__ == "__main__":
    main()
