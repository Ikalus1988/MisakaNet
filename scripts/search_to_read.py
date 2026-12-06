#!/usr/bin/env python3
"""检索之后**有没有读**：把 `lesson_usage` 里的 search 与 get_lesson 配成一次会话。

为什么要这个数字
----------------
心跳面板里第一级是 `register` 823 → `search` 405 → `visit` 250 → `activate_24h` **0**。前三级都是
真的计数器，只有最后一级恒为 0——而 `register` 计的是 **node**：客户端不给 `client_id` 时每次调用都
新建一个，所以"823 个注册"既不是人也不是 agent（`docs/maintainer/heartbeat.md` 自己写了这句）。

结果就是：这个飞轮最要紧的一步——**检索了，然后有没有把课程取出来读**——没有任何数。本脚本补的
正是这一步，而它能补的上限由这张表的列决定，见下面「测不到什么」。

怎么配对（以及为什么只能这样配）
--------------------------------
`misakanet-db.lesson_usage` 同时记 `event='search'` / `'no_match'` / `'get_lesson'`，带
`ip`（脱敏到前两段）与 `user_agent`（自报）。它**没有 `client_hint`**——那个列只在遥测库的
`search_signals` 里，而 `search_signals` 只有搜索、没有取全文。所以跨库按客户端配对**做不到**；
本脚本退一步，在同一张表里用 **(ip, user_agent)** 当会话键，加一个时间窗：

    同一 (ip, user_agent) 的行按 created_at 排开；先出现 search/no_match，窗口内（默认 30 分钟）
    出现 get_lesson，算一次「搜了并读了」。

这是一个**代理**，不是身份。同一个出口 IP 后面可能有很多人；同一个 `user_agent` 字符串更是所有
同版本客户端共享。它的用途只有一个：给出一个能动的数，替代那个恒为 0 的 `activate_24h`。

用法::

    # 推荐：先导出成 jsonl（只读，维护者本地）
    npx wrangler d1 execute misakanet-db --remote --json --command \\
      "SELECT event, query, lesson_id, ip, user_agent, created_at FROM lesson_usage \\
       WHERE created_at >= datetime('now','-30 day')" > rows.json
    python3 scripts/search_to_read.py --jsonl rows.json
    python3 scripts/search_to_read.py --jsonl rows.json --json      # 机器可读
    python3 scripts/search_to_read.py --jsonl rows.json --window 10 # 会话窗口（分钟）

    # 在 CI/测试里直接喂行（不经 wrangler）：--jsonl 也接受 {"result":[{...}]} 的 wrangler 形状

退出码：**0** = 量到了（四个读数都有效）；**2** = 测不出（没有输入、窗口内没有行、或行里没有
可用的会话键）。测不出时**不打印任何百分比**——「0 次读取」和「读不出来」是两件事，混在一起就会
得到一个漂亮的 0%。
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

#: 我们自己的探针与基准：它们不是需求方，混进来会把读取率算错（心跳面板已被这个坑咬过一次——
#: 直到 2026-12-04 我们的 TTFB 探针还在榜上用一条固定 query 冒充需求）。
SELF_PREFIX = "misakanet-"

#: 会话窗口（分钟）。取全文通常紧跟检索；超过这个间隔就是另一次意图了。
DEFAULT_WINDOW_MIN = 30

#: 一条 query 在窗口内占比超过这个阈值就点名报出来。不是"过滤"，是让读者知道分母被谁撑大了：
#: 2026-12-06 实测 `wsl2 landlock 文件系统沙箱` 一周 2919 次，是第二名的 47 倍。
CONCENTRATION_SHARE = 0.25

#: 样本少时不要喊：三次检索里有一条占 33%，那不是"被撑大"，那是没数据。报警喊多了会被忽略——
#: 本仓库已经因为"一条永远在响的门禁"吃过一次教训。
CONCENTRATION_MIN_SEARCHES = 50

SEARCH_EVENTS = frozenset({"search", "no_match"})
READ_EVENT = "get_lesson"

CAVEATS = [
    "会话键是 (ip, user_agent)，这是**代理不是身份**：本表没有 client_hint（它只在遥测库的 "
    "search_signals 里），所以同一个出口 IP / 同一个 UA 后面的多个调用方会被合成一个会话。",
    "ip 已脱敏到前两段（/16），同一网段内不同的人会被算到一起；user_agent 是自报的，同版本客户端共享。",
    "「搜了并读了」不等于「读的正是这次检索的命中」：本表在 get_lesson 行上记 lesson_id，在 search "
    "行上记 query，但两者之间没有把某条检索结果绑定到某次取全文的列。",
    "读了不等于修好了：没有任何列记录调用方的问题是否消失。它能回答的是「有没有取全文」，"
    "不是「帮没帮上」。",
    "没有前置 search 的 get_lesson 是正常的（深链、agent 已知路径、本地 stdio），所以"
    "「读取中只有 x% 由检索触发」不是缺陷。",
    "网站检索页与本地 stdio 检索不经 worker 结算，不在本表里（同 docs/maintainer/search-metrics.md §7）。",
    "被限流/提前失败的请求不留行，所以分母只包含结算完成的调用。",
]


def session_key(row: dict) -> tuple[str, str] | None:
    """`(ip, user_agent)`；两者都没有的行无法归入任何会话，返回 None（并单独计数）。"""
    ip = str(row.get("ip") or "").strip()
    ua = str(row.get("user_agent") or "").strip()
    if not ip and not ua:
        return None
    # 两个都缺一不可吗：只要有一个就给一个键——缺的那半空着，会让不同会话更容易被合并
    # （更保守的方向是少合并，但那样会把有 ip 没 ua 的行整片丢掉，反而更失真）。
    return (ip or "-", ua or "-")


def is_probe(user_agent: str) -> bool:
    return str(user_agent or "").strip().lower().startswith(SELF_PREFIX)


def parse_time(value) -> datetime | None:
    """`YYYY-MM-DD HH:MM:SS`（D1 的 `datetime('now')`）或 ISO-8601；带不带 tz 都认。"""
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def load_rows(path: str | None) -> list[dict]:
    """Read rows from a `.json`/`.jsonl` file, or stdin when `path` is `-`.

    Accepts three shapes, because the export path produces more than one of them:
    a bare JSON array, one JSON object per line, or wrangler's `{"result": [...]}` envelope.
    """
    if path == "-" or path is None:
        raw = sys.stdin.read()
    else:
        with open(path, encoding="utf-8") as handle:
            raw = handle.read()
    text = raw.strip()
    if not text:
        return []
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        rows: list[dict] = []
        for line in text.splitlines():
            line = line.strip().rstrip(",")
            if not line or line in ("[", "]"):
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for key in ("result", "results", "rows", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
        # A single row can arrive as one bare object — `wrangler ... --json` does that when the
        # query returns exactly one row, and so does a one-line JSONL export. Treating it as
        # "no rows" would report "cannot judge" for a file that plainly contains a row.
        if "event" in payload:
            return [payload]
    return []


def _empty(reason: str) -> dict:
    return {"measured": False, "reason": reason, "sessions": 0, "search_sessions": 0,
            "read_after_search": 0, "rate": None, "rows": 0}


def analyse(rows, *, window_min: int = DEFAULT_WINDOW_MIN) -> dict:
    """Pair searches with reads inside one (ip, user_agent) session.

    Returns a dict whose `rate` is `None` whenever the answer cannot be computed — the caller must
    print "cannot judge", never 0%.
    """
    window = timedelta(minutes=max(1, int(window_min)))
    usable = []
    probes = 0
    unkeyed = 0
    for row in rows:
        if is_probe(row.get("user_agent")):
            probes += 1
            continue
        key = session_key(row)
        if key is None:
            unkeyed += 1
            continue
        when = parse_time(row.get("created_at"))
        if when is None:
            unkeyed += 1
            continue
        event = str(row.get("event") or "").strip()
        if event not in SEARCH_EVENTS and event != READ_EVENT:
            continue
        usable.append((key, when, event, row))

    if not usable:
        result = _empty("窗口内没有可用的行（全部被探针排除、缺会话键或缺时间）")
        result.update({"rows": len(rows), "probe_rows": probes, "unkeyed_rows": unkeyed})
        return result

    sessions: dict[tuple[str, str], list[tuple[datetime, str, dict]]] = defaultdict(list)
    for key, when, event, row in usable:
        sessions[key].append((when, event, row))

    search_sessions = 0
    read_after = 0
    latencies: list[float] = []
    reads_without_search = 0
    searches_total = 0
    queries: Counter[str] = Counter()

    for events in sessions.values():
        events.sort(key=lambda item: item[0])
        searches = [(t, r) for t, e, r in events if e in SEARCH_EVENTS]
        reads = [(t, r) for t, e, r in events if e == READ_EVENT]
        searches_total += len(searches)
        for _, row in searches:
            query = str(row.get("query") or "").strip()
            if query:
                queries[query] += 1
        if not searches:
            reads_without_search += len(reads)
            continue
        search_sessions += 1
        first_search = searches[0][0]
        # 读发生在**某次检索之后**且在这个窗口内，才算「搜了并读了」。
        paired = [t for t, _ in reads if any(s <= t <= s + window for s, _ in searches)]
        if paired:
            read_after += 1
            latencies.append((min(paired) - first_search).total_seconds() / 60.0)

    rate = (read_after / search_sessions) if search_sessions else None
    top_query, top_count = (queries.most_common(1)[0] if queries else ("", 0))
    share = (top_count / searches_total) if searches_total else 0.0

    returns = sorted(latencies)
    return {
        "measured": search_sessions > 0,
        "reason": "" if search_sessions else "窗口内有行，但没有任何会话包含检索",
        "rows": len(rows),
        "usable_rows": len(usable),
        "probe_rows": probes,
        "unkeyed_rows": unkeyed,
        "sessions": len(sessions),
        "search_sessions": search_sessions,
        "read_after_search": read_after,
        "rate": rate,
        "searches_total": searches_total,
        "reads_without_search": reads_without_search,
        "median_minutes_to_read": statistics.median(returns) if returns else None,
        "p90_minutes_to_read": returns[int(len(returns) * 0.9)] if returns else None,
        "top_query": top_query,
        "top_query_count": top_count,
        "top_query_share": share,
        "window_min": int(window_min),
    }


def format_text(result: dict) -> str:
    if not result.get("measured"):
        lines = [
            "search → read：**测不出**，不是 0%",
            f"原因            : {result.get('reason') or '没有可用的行'}",
            f"总行数          : {result.get('rows', 0)}",
            f"被排除的探针行  : {result.get('probe_rows', 0)}（user_agent 以 {SELF_PREFIX} 开头）",
            f"缺会话键的行    : {result.get('unkeyed_rows', 0)}（没有 ip / user_agent / created_at）",
            "",
            "怎么办：确认窗口内真的有检索行，并检查 ip/user_agent/created_at 是否被导出。",
        ]
        lines.append("")
        lines.append("测不到什么（务必连着一起读）:")
        lines.extend(f"  - {caveat}" for caveat in CAVEATS)
        return "\n".join(lines)

    rate = f"{result['rate'] * 100:.1f}%" if result["rate"] is not None else "n/a"
    median = result.get("median_minutes_to_read")
    p90 = result.get("p90_minutes_to_read")
    lines = [
        f"会话窗口        : 同一 (ip, user_agent) 内，检索后 {result['window_min']} 分钟内取全文",
        f"行              : {result['rows']}（可用 {result['usable_rows']}，"
        f"探针 {result['probe_rows']}，缺键 {result['unkeyed_rows']}）",
        f"会话            : {result['sessions']}",
        f"含检索的会话    : {result['search_sessions']}",
        f"其中读了课程    : {result['read_after_search']}",
        f"搜了并读了      : {rate}",
        f"检索次数        : {result['searches_total']}",
        f"无检索的读取    : {result['reads_without_search']}（深链/本地 stdio，正常）",
    ]
    if median is not None:
        lines.append(f"检索→取全文     : 中位 {median:.0f} 分钟"
                     + (f"，p90 {p90:.0f} 分钟" if p90 is not None else ""))
    if result.get("top_query"):
        share = result["top_query_share"] * 100
        lines.append(f"最高频 query    : {result['top_query']!r} ×{result['top_query_count']}"
                     f"（占检索 {share:.0f}%）")
        if (result["top_query_share"] >= CONCENTRATION_SHARE
                and result["searches_total"] >= CONCENTRATION_MIN_SEARCHES):
            lines.append(f"⚠️ 单条 query 占了 {share:.0f}% 的检索：这个分母先是被它撑大的，"
                         "结论要按剔除它之后重新算一遍再引用。")
    lines.append("")
    lines.append("这个数字是什么、不是什么：")
    lines.append("  - 是：**检索之后有没有把课程取全文**——飞轮里唯一一个以前没有数的环节。")
    lines.append("  - 不是：读的正是这次命中的那篇；也不是「帮上了」——没有任何列记录问题是否消失。")
    lines.append("")
    lines.append("测不到什么（务必连着一起读）:")
    lines.extend(f"  - {caveat}" for caveat in CAVEATS)
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="检索 → 取全文的配对读数（替换恒为 0 的 activate_24h）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--jsonl", default=None, metavar="PATH",
                        help="导出的 lesson_usage 行（JSON 数组 / JSONL / wrangler 的 result 信封）；"
                             "- 表示 stdin")
    parser.add_argument("--window", type=int, default=DEFAULT_WINDOW_MIN, metavar="MIN",
                        help=f"会话窗口的分钟数（默认 {DEFAULT_WINDOW_MIN}）")
    parser.add_argument("--json", action="store_true", help="输出 JSON（机器可读）")
    args = parser.parse_args(argv)

    if args.jsonl is None and sys.stdin.isatty():
        print("没有输入行，因此这次**测不出**（不是 0%）。", file=sys.stderr)
        print("先导出：", file=sys.stderr)
        print("  npx wrangler d1 execute misakanet-db --remote --json --command \\", file=sys.stderr)
        print('    "SELECT event, query, lesson_id, ip, user_agent, created_at FROM lesson_usage '
              'WHERE created_at >= datetime(\'now\',\'-30 day\')" > rows.json', file=sys.stderr)
        print("  python3 scripts/search_to_read.py --jsonl rows.json", file=sys.stderr)
        return 2

    try:
        rows = load_rows(args.jsonl)
    except OSError as exc:
        print(f"读取失败：{exc}", file=sys.stderr)
        print("没有拿到任何行，因此这次**测不出**（不是 0%）。", file=sys.stderr)
        return 2

    result = analyse(rows, window_min=args.window)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_text(result))
    return 0 if result.get("measured") else 2


if __name__ == "__main__":
    raise SystemExit(main())
