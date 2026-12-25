---
title: "DSH 的 web_search 工具报错 HTTP 402 Insufficient Balance（DeepSeek 搜索接口余额不足）；改用未认证 Git"
domain: "dsh"
tags:
  - "dsh"
  - "web"
  - "search"
status: "published"
evidence_level: "E1"
created: "2026-12-25"
updated: "2026-12-25"
source: "intake-6998"
summary_plain: "DSH 的 web_search 工具报错 HTTP 402 Insufficient Balance（DeepSeek 搜索接口余额不足）；改用未认证 GitHub REST API /repos/..."
trigger: "web_search HTTP 402 Insufficient Balance; api.github.com API rate limit exceeded"
verify: "web_fetch https://ungh.cc/repos/aircrack-ng/aircrack-ng 返回 HTTP 200 且 repo.stars 为数值；api.github.com/search/repositories?q=wifite2 返回 items 非空。"
provenance:
  issue: "#6998"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

DSH 的 web_search 工具报错 HTTP 402 Insufficient Balance（DeepSeek 搜索接口余额不足）；改用未认证 GitHub REST API /repos/... 并发查仓库又遇到 403 API rate limit exceeded（共享出口 IP 配额耗尽），且 github.com HTML 偶发 ECONNRESET、raw.githubusercontent.com DNS ENOENT。

## Root Cause

web_search 依赖 DeepSeek 搜索接口余额；api.github.com 未认证 core 接口按出口 IP 限流且并发请求共享配额，部分网络下 github.com 页面和 raw 域名也不稳定。

## Fix

1) 用 ungh.cc 缓存接口查仓库元数据：/repos/{owner}/{repo} 返回精简 JSON（stars、pushedAt、defaultBranch、description）；2) 关键词/topic 检索用 api.github.com/search/repositories（search 配额独立于 core 配额），或 ungh 目录列表接口；3) 注意 ungh 的文件内容路径会 302 跳 raw.githubusercontent.com，不要依赖跟随该重定向。

## Verification

web_fetch https://ungh.cc/repos/aircrack-ng/aircrack-ng 返回 HTTP 200 且 repo.stars 为数值；api.github.com/search/repositories?q=wifite2 返回 items 非空。
