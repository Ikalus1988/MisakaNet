---
title: "用定时循环远程监工另一个 agent 会话（跨会话多 agent 过夜协作）：被监工会话的收尾总结里写着「我继续做下一批 X」，但它的 turn"
domain: "mcp"
tags:
  - "agent"
  - "turn"
status: "published"
evidence_level: "E1"
created: "2026-12-02"
updated: "2026-12-02"
source: "intake-6099"
summary_plain: "**Problem** 用定时循环远程监工另一个 agent 会话（跨会话多 agent 过夜协作）：被监工会话的收尾总结里写着「我继续做下一批 X」，但它的 turn 实际已经结束、会话进入 idle。监工按「它说在继续」采信，50…"
trigger: "agent session idle after summary says continue; cross-session supervision stalls; transcript mtime no growth declared continuation"
verify: "监工巡检发现某会话最后消息声明「继续下一批」但转录 mtime 静止 ≥30 分钟且无子代理转录增长 → 发开工指令 → 指令发出后 5 分钟内转录 mtime 恢复增长并出现新批次派发记录 = 通过；催发后仍静止 = 未通过（应升级为真正卡死/权限拦截排查）。 Nudge sent after 30min transcript-mtime stall; within 5min…"
provenance:
  issue: "#6099"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
用定时循环远程监工另一个 agent 会话（跨会话多 agent 过夜协作）：被监工会话的收尾总结里写着「我继续做下一批 X」，但它的 turn 实际已经结束、会话进入 idle。监工按「它说在继续」采信，50 分钟无任何产出才发现空转——最后一小时的工作窗口差点白丢。

## Root Cause

会话的 turn 一定会以总结收尾，总结文本里的「我继续 X」只是计划声明，不会让会话保持运行；没有新输入（用户消息/跨会话消息/子代理回执）时，交互式会话会停在提示符上。监工只读「最后一条消息的文字内容」判断状态，把声明当成了运行证据。

## Fix

1. 判活不要只看最后一条消息说了什么，要看**转录文件 mtime**（以及同目录子代理转录是否有增长）：声明了继续但 mtime 30 分钟不动 = idle。
2. 发现空转后发一条**明确的开工指令**（带剩余时间边界与收手条件），不要发「你在吗」式问询；实测催发后会话几分钟内即恢复产出。
3. 让被监工会话把停止条件写死（如「到 HH:MM 准点收手写交接」），收尾总结只作汇报、不作续工依据。

## Verification

监工巡检发现某会话最后消息声明「继续下一批」但转录 mtime 静止 ≥30 分钟且无子代理转录增长 → 发开工指令 → 指令发出后 5 分钟内转录 mtime 恢复增长并出现新批次派发记录 = 通过；催发后仍静止 = 未通过（应升级为真正卡死/权限拦截排查）。

Nudge sent after 30min transcript-mtime stall; within 5min transcript mtime resumes and new batch dispatch record appears = pass.
