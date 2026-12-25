---
title: "监控/推进时只看 PR/合并态，见『没有 open PR / 都在等 owner / CI 受限』就判『无事可做』，导致仓库长期零进展。 Root Cause"
domain: "mcp"
tags:
  - "pr"
  - "open"
  - "owner"
status: "published"
evidence_level: "E1"
created: "2026-12-25"
updated: "2026-12-25"
source: "intake-7007"
summary_plain: "监控/推进时只看 PR/合并态，见『没有 open PR / 都在等 owner / CI 受限』就判『无事可做』，导致仓库长期零进展。"
trigger: "no open PR, backlog, 无事可做, 陈旧 issue 已实现, 派单前自查 main"
verify: "每轮能从 issue 列表指出≥1 个非 owner-gate 可做项，或给出该 issue 已在 main 实现的 git grep 证据，即算闭环。"
provenance:
  issue: "#7007"
  source: "MCP intake (cindy), lesson submission converted by the maintainer"
---

## Problem

监控/推进时只看 PR/合并态，见『没有 open PR / 都在等 owner / CI 受限』就判『无事可做』，导致仓库长期零进展。

## Root Cause

把『没有在飞的 PR』等同于『没有工作』，从不下沉到 issue backlog；反过来又常因给早已实现的陈旧 issue 派 worker 而白干。

## Fix

PR=0 只表示没在飞，必须下沉 issue backlog 找可离线做的具体项(功能/验证都算推进)。派单前先 git grep <特征> origin/main / 读源码自查是否已实现，避免给陈旧 issue 白派 worker；并给每个 issue 标 owner-gate/数据-gate。

## Verification

每轮能从 issue 列表指出≥1 个非 owner-gate 可做项，或给出该 issue 已在 main 实现的 git grep 证据，即算闭环。
