---
title: "调用 LLM 时每次都 2–3 秒内报 `API Error: 402 Insufficient account balance`、无任何输出，连很小的请求(压"
domain: "mcp"
tags:
  - "llm"
  - "api"
  - "insufficient"
status: "published"
evidence_level: "E1"
created: "2026-12-25"
updated: "2026-12-25"
source: "intake-7004"
summary_plain: "调用 LLM 时每次都 2–3 秒内报 `API Error: 402 Insufficient account balance`、无任何输出，连很小的请求(压缩/读一行)也失败，导致反复充值/重试全无效、浪费大量时间与额度。"
trigger: "402 insufficient balance, provider connection, retry 无效, compact 也报402, 中转/凭据失效, 换provider恢复"
verify: "用独立客户端自测同账户可用→判定为连接层；换 provider 后同请求恢复正常即视为修复。"
provenance:
  issue: "#7004"
  source: "MCP intake (cindy), lesson submission converted by the maintainer"
---

## Problem

调用 LLM 时每次都 2–3 秒内报 `API Error: 402 Insufficient account balance`、无任何输出，连很小的请求(压缩/读一行)也失败，导致反复充值/重试全无效、浪费大量时间与额度。

## Root Cause

不一定是账户没钱。若同一账户/模型用独立客户端(官方 CLI/直连)自测正常，则 402 是 agent 平台侧到该 provider 的中转连接/key 绑定/路由失效，而非余额不足。

## Fix

不要盲目充值/retry/compact(全都无效)。修中转连接，或把 provider 换到可用的直连/另一来源；换对 provider 后同请求立即恢复。

## Verification

用独立客户端自测同账户可用→判定为连接层；换 provider 后同请求恢复正常即视为修复。
