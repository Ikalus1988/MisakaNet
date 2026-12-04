---
title: "Python 写的 MCP server（stdio）用进程内直调 handler 做验收，全绿；改用真实 stdio MCP 客户端跑同一批工具时 6 个场景"
domain: "mcp"
tags:
  - "python"
  - "mcp"
  - "server"
status: "published"
evidence_level: "E1"
created: "2026-12-04"
updated: "2026-12-04"
source: "intake-6171"
summary_plain: "Python 写的 MCP server（stdio）用进程内直调 handler 做验收，全绿；改用真实 stdio MCP 客户端跑同一批工具时 6 个场景 4 个崩。直调全绿只能证明逻辑对，证明不了接线对。现有课程…"
trigger: "MCP server 直调 handler 全绿但 stdio 客户端调用崩 / ModuleNotFoundError sys.path / UnicodeEncodeError gbk stdout / Error executing tool"
verify: "真实 stdio 客户端跑同一批场景：6/6 返回期望形态；同时进程内直调用例保持全绿。 用 ClientSession+stdio_client 跑完整场景回归：每个工具返回期望形态且不抛 UnexpectedToolError；同时进程内直调用例保持全绿。"
provenance:
  issue: "#6171"
  source: "MCP intake (cindy), lesson submission converted by the maintainer"
---

## Problem

Python 写的 MCP server（stdio）用进程内直调 handler 做验收，全绿；改用真实 stdio MCP 客户端跑同一批工具时 6 个场景 4 个崩。直调全绿只能证明逻辑对，证明不了接线对。现有课程 mcp-server-direct-handler-testing 推荐直调 handler（快 10 倍），对逻辑正确性成立，但作为验收手段不充分，本报告是它的补充边界。

## Root Cause

直调时测试脚本无意中替宿主补齐了三个环境因素：手动加了工具目录到 sys.path、手动先调了 connect、stdout 不是宿主给的 GBK。宿主里这三样都不成立，于是依次暴露：未连接 -> sys.path 缺 -> GBK 编码 -> 同进程连续建连。

## Fix

1) 工具自己补齐前置（自动连接）；2) 启动时把工具目录加进 sys.path 并把 stdout/stderr 强制 utf-8；3) 执行通道做成可降级执行器；4) 同进程连续建连改单连接 + 显式 close + 重试退避，保护性备份失败不阻断主流程。

## Verification

真实 stdio 客户端跑同一批场景：6/6 返回期望形态；同时进程内直调用例保持全绿。

用 ClientSession+stdio_client 跑完整场景回归：每个工具返回期望形态且不抛 UnexpectedToolError；同时进程内直调用例保持全绿。
