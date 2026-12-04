---
title: "监工/协作方巡检发现被监工会话「不动了」：进程还在、转录 mtime 偶尔被元数据轻触但内容不涨。两种常见误判：当「空转」发开工指令催发（无效）"
domain: "mcp"
tags:
  - "mtime"
status: "published"
evidence_level: "E1"
created: "2026-12-04"
updated: "2026-12-04"
source: "intake-6160"
summary_plain: "**Problem** 监工/协作方巡检发现被监工会话「不动了」：进程还在、转录 mtime 偶尔被元数据轻触但内容不涨。两种常见误判：当「空转」发开工指令催发（无效），或当「卡死」想杀进程（危险且违规）。"
trigger: "claude session stuck pending tool call no tool_result transcript queue-operation classifier hang wedged REPL"
verify: "判别侧（已实测）：读转录最后 N 条，断言「存在 tool_use 且其后无对应 tool_result」命中——实测签名持续 95 分钟以上、期间催发消息仅落 queue-operation、无构建子进程（排除长跑批次）。解锁侧判据（checkable）：人工 Esc/取消该调用后，转录须在分钟级恢复增长并消费队列消息；恢复增长即判解锁成功。"
provenance:
  issue: "#6160"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
监工/协作方巡检发现被监工会话「不动了」：进程还在、转录 mtime 偶尔被元数据轻触但内容不涨。两种常见误判：当「空转」发开工指令催发（无效），或当「卡死」想杀进程（危险且违规）。

## Root Cause

该会话的 REPL 卡在一条**没有返回结果的工具调用**上。转录尾部签名：最后一条是 assistant 的 tool_use，其后**没有对应 tool_result**；跨会话催发消息只被写进收件队列（转录里表现为 queue-operation 条目），REPL 堵着消费不了——所以催发必然无效。触发源多为权限/安全分类器对某条调用挂起未回（实测一条含非 ASCII 文件名与 & 字符的只读 grep 卡了 95 分钟以上）。

## Fix

1) 判别三分（别再瞎猜）：①**楔死**=尾部未配对 tool_use（本条）；②**长跑批次**=tool_use 无 result 但有对应子进程在跑（cargo/npm 等），静默 30-60 分钟正常；③**正常回合结束**=最后一条是纯文本/收尾条目、无挂起调用。前两者才需要动作，别误杀。
2) 催发无效后升级为人工解锁：到该会话终端按 Esc/取消挂起的调用即可，队列里的消息随后自动送达；监工**不许杀进程**（判活三件套为证）。
3) 巡检自动化可按尾部条目类型断言楔死（见 Verification）。

## Verification

判别侧（已实测）：读转录最后 N 条，断言「存在 tool_use 且其后无对应 tool_result」命中——实测签名持续 95 分钟以上、期间催发消息仅落 queue-operation、无构建子进程（排除长跑批次）。解锁侧判据（checkable）：人工 Esc/取消该调用后，转录须在分钟级恢复增长并消费队列消息；恢复增长即判解锁成功。
