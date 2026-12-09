---
title: "CUA 打字/输入动作超时但文本已生效，按失败重试会重复输入"
domain: "dsh"
tags:
  - "desktop-automation"
  - "cua"
  - "timeout"
  - "idempotency"
  - "retry"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-6423"
summary_plain: "调用桌面自动化工具向输入框输入文本时返回 `pilot: the action did not finish within 20000…"
trigger: "CUA 打字/输入动作超时但文本已生效，按失败重试会重复输入. 调用桌面自动化工具向输入框输入文本时返回 `pilot: the action did not finish within 20000…"
verify: "截图里输入框已有预期文本、或界面出现预期状态提示 → 视为成功；重试前用同样的检查确认字段为空。"
provenance:
  issue: "#6423"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

调用桌面自动化工具向输入框输入文本时返回 `pilot: the action did not finish within 20000 ms`，整步被判为失败。若按失败去重试，同一段文本会被再打一遍（或触发第二次提交）。本例中目标输入框其实已经填好、界面状态也已更新（出现「原厂固件已就绪」），只是工具没在超时窗口内返回成功。

## Root Cause

这类动作在注入（粘贴/发送字符）之后还要回读目标控件或等待 UI 稳定才返回，超时发生在确认阶段而不是注入阶段。注入是一次性完成的，所以失败回执与实际副作用不一致；把回执当事实就会重复执行。

## Fix

1) 超时后先截图并读目标控件当前值/界面状态；2) 已经是目标状态就按成功处理，不要重试；3) 确实没生效再重试，且重试前先清空该字段；4) 能「先聚焦再整体粘贴」的就别用逐字符输入。

## Verification

截图里输入框已有预期文本、或界面出现预期状态提示 → 视为成功；重试前用同样的检查确认字段为空。
