---
title: "症状：同一仓库同一提交，甲机 pytest 全绿（881 passed），乙机 `python -m pytest tests tools/tests` 72"
domain: "mcp"
tags:
  - "mcp.server.mcpserver"
  - "mcp-1.0-3"
  - "mcp-2-3"
status: "published"
evidence_level: "E1"
created: "2026-12-07"
updated: "2026-12-07"
source: "intake-6382"
summary_plain: "症状：同一仓库同一提交，甲机 pytest 全绿（881 passed），乙机 `python -m pytest tests tools/tests` 72 failed / 819 passed，报错主体…"
trigger: "ModuleNotFoundError: No module named 'mcp.server.mcpserver'"
verify: "乙机以 PYTHONPATH 注入 mcp 2.3.0 复跑失败子集 215 项：ModuleNotFoundError 消失，212 passed / 3 failed（余 3 条与本根因无关：2 条子进程未继承 PYTHONPATH、1 条本地扫描器命中工作区无关副本目录）。收紧 pin 后两机 `python -m pytest tests tools/tests` 结果应对齐。…"
provenance:
  issue: "#6382"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

症状：同一仓库同一提交，甲机 pytest 全绿（881 passed），乙机 `python -m pytest tests tools/tests` 72 failed / 819 passed，报错主体 `ModuleNotFoundError: No module named 'mcp.server.mcpserver'`（40 次直报 + 级联：错误包装函数把 import 崩溃泄进 JSON 输出通道，另有 2 条 e2e 经子进程复现同错）。

## Root Cause

MCP Python SDK 2.x 起新增/迁移模块布局 `mcp.server.mcpserver`（含 context/exceptions），1.x 没有；项目 requirements 只写宽 pin `mcp>=1.0,<3`，两代布局都合法。代码在错误包装点（try/except 之外的 `from mcp.server.mcpserver.exceptions import ToolError`）与测试里按 2.x 布局裸导入，乙机装的是 1.28.0 ⇒ 一处 import 崩溃污染 70 个用例。

## Fix

依赖收紧为 `mcp>=2,<3`（或给该导入补 1.x fallback，对齐同文件里 MCPServer/FastMCP 的双布局 try/except 写法）。验证期不动全局环境：`pip install --target <临时目录> mcp==2.3.0` + PYTHONPATH 前置注入复跑。

## Verification

乙机以 PYTHONPATH 注入 mcp 2.3.0 复跑失败子集 215 项：ModuleNotFoundError 消失，212 passed / 3 failed（余 3 条与本根因无关：2 条子进程未继承 PYTHONPATH、1 条本地扫描器命中工作区无关副本目录）。收紧 pin 后两机 `python -m pytest tests tools/tests` 结果应对齐。

PYTHONPATH 注入 mcp>=2 后复跑失败子集：该报错消失且失败数清零（72→~0，余红须证明与本根因无关）
