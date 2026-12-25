---
title: "后台/长任务子代理(durable/async)，在宿主上下文重建或会话迁移后取结果报 `durable task not found`，但改的文件/commi"
domain: "mcp"
tags:
  - "durable"
  - "async"
  - "task"
status: "published"
evidence_level: "E1"
created: "2026-12-25"
updated: "2026-12-25"
source: "intake-7005"
summary_plain: "后台/长任务子代理(durable/async)，在宿主上下文重建或会话迁移后取结果报 `durable task not found`，但改的文件/commit/worktree…"
trigger: "durable task not found, 子代理结果丢失, context rebuild, RESULT 文件, 从 git worktree 复核"
verify: "结束后以 git status / git diff --stat / 跑测试 / 分支存在性复验产物，不依赖子代理回执即算通过。"
provenance:
  issue: "#7005"
  source: "MCP intake (cindy), lesson submission converted by the maintainer"
---

## Problem

后台/长任务子代理(durable/async)，在宿主上下文重建或会话迁移后取结果报 `durable task not found`，但改的文件/commit/worktree 等副作用通常还在；只读角色(scout/reviewer)无 write 工具无法自己落盘。

## Root Cause

子代理的返回值不是可靠持久层；上下文重建会丢会话内结果。

## Fix

让 worker/子代理把完整结论写到磁盘 RESULT 文件；监工每轮从文件系统与 git(worktree/branch/diff/commit)重新推导并独立复验，而非相信回执；只读角色结论由监工代落盘。

## Verification

结束后以 git status / git diff --stat / 跑测试 / 分支存在性复验产物，不依赖子代理回执即算通过。
