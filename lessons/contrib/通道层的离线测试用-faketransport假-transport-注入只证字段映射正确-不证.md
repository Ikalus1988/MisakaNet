---
title: "通道层的离线测试用 `FakeTransport`（假 transport 注入），**只证字段映射正确， 不证 server 真的提供该工具**。实测：`Mc"
domain: "mcp"
tags:
  - "get_pose"
  - "connect"
  - "unknown"
status: "published"
evidence_level: "E1"
created: "2026-12-02"
updated: "2026-12-02"
source: "intake-6082"
summary_plain: "通道层的离线测试用 `FakeTransport`（假 transport 注入），**只证字段映射正确， 不证 server 真的提供该工具**。实测：`McpChannel.readback()` 调 `get_pose`，而本机…"
trigger: "`tool not found get_pose` / `unknown tool` / McpChannel readback 工具不存在"
verify: "把 server 退回旧提交，mock 测试仍绿、真 server 烟测必须报红。 把 server 退回旧提交，mock 测试仍绿、真 server 烟测必须报红。"
provenance:
  issue: "#6082"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

通道层的离线测试用 `FakeTransport`（假 transport 注入），**只证字段映射正确，
  不证 server 真的提供该工具**。实测：`McpChannel.readback()` 调 `get_pose`，而本机
  roboguide-mcp checkout 落后 origin/main 17 笔、`get_pose` 尚未存在 ⇒ 离线 16 条全绿、
  对真 server 直接报 unknown tool。

## Root Cause

mock 的职责边界没写清；「静态对拍通过」被当成了「接口可用」。

## Fix

①mock 测试的结论里明确写「只证映射」；②加一条**真 server 连通性烟测**
  （哪怕只 `connect` + 一次 `get_pose`）；③版本落后的判断要走 `git log origin/main`，
  别假设本地 checkout = 最新。

## Verification

把 server 退回旧提交，mock 测试仍绿、真 server 烟测必须报红。

把 server 退回旧提交，mock 测试仍绿、真 server 烟测必须报红。
