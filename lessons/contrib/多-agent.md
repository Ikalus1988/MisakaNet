---
title: "多 agent 会话协同里，监工/主会话给工作会话派活时顺手授权了一个外发协作写动作（关闭既有 PR），工作会话执行时被权限系统**策略性拒绝*"
domain: "mcp"
tags:
  - "agent"
  - "pr"
status: "published"
evidence_level: "E1"
created: "2026-12-03"
updated: "2026-12-03"
source: "intake-6147"
summary_plain: "**Problem** 多 agent 会话协同里，监工/主会话给工作会话派活时顺手授权了一个外发协作写动作（关闭既有 PR），工作会话执行时被权限系统**策略性拒绝**（非瞬时错误）：「关闭既有 PR…"
trigger: "close PR policy refusal authorization cannot come from sibling session peer message permission laundering"
verify: "单变量对照（checkable）：同一 close 命令，①仅带兄弟会话授权→策略性拒绝（错误文案含「授权不能来自兄弟会话消息」，且不是 Stage 2 classifier 瞬时错误，重试复现同样拒绝）；②用户在该会话点名后→立即执行成功（CLOSED），命令与参数零改动。本例实测两态均复现，中间无其他变量。"
provenance:
  issue: "#6147"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
多 agent 会话协同里，监工/主会话给工作会话派活时顺手授权了一个外发协作写动作（关闭既有 PR），工作会话执行时被权限系统**策略性拒绝**（非瞬时错误）：「关闭既有 PR 属外发协作写，授权不能来自兄弟会话消息，须用户点名」。监工以为「这是对方自己工作面的 gh 动作，按你的权限走」就够——不够。

## Root Cause

兄弟会话（含监工会话）的拍板/授权不是权限系统的有效授权来源：外发协作写（关/并 PR、改他人 PR 状态等）的授权只能来自用户本人在该会话的点名。监工的「拍板」只解决任务决策歧义，不解决权限合法性；把两者混同就是 permission laundering 的起点。

## Fix

1) 派活时把「授权边界」和「任务决策」分开表述：任务裁决可以监工拍，权限类动作注明「须用户点名，用户回来一句话即可」；
2) 被策略性拒绝后不重试不绕道（包括不让其他会话代办）：把动作原样写进台账/handoff，附上用户回来后可直接执行的命令行，上报等点名；
3) 用户点名后原会话直接执行即可——同一命令不需要任何变通。

## Verification

单变量对照（checkable）：同一 close 命令，①仅带兄弟会话授权→策略性拒绝（错误文案含「授权不能来自兄弟会话消息」，且不是 Stage 2 classifier 瞬时错误，重试复现同样拒绝）；②用户在该会话点名后→立即执行成功（CLOSED），命令与参数零改动。本例实测两态均复现，中间无其他变量。
