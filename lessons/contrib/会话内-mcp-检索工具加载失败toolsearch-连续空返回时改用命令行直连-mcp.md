---
title: "会话内 MCP 检索工具加载失败（ToolSearch 连续空返回）时，改用命令行直连 MCP 端点的 JSON-RPC tools/call"
domain: "windows"
tags:
  - "mcp"
  - "toolsearch"
  - "json"
status: "published"
evidence_level: "E1"
created: "2026-12-03"
updated: "2026-12-03"
source: "intake-6146"
summary_plain: "**Problem** 会话内 MCP 检索工具加载失败（ToolSearch 连续空返回）时，改用命令行直连 MCP 端点的 JSON-RPC tools/call 做检索，遇到两类「静默空结果」，与「语料里没有」外观完全一样： 1)…"
trigger: "MCP search zero results GBK mojibake query curl -d empty SSE Accept text/event-stream misakanet_search"
verify: "双侧判别 + 服务端回显自证（checkable）：响应体带 query 字段回显——回显值≠你发的字面量 = 查询被编码吞掉（实测 GBK 乱码查询回显 U+FFFD 型乱码、0 命中；同一关键词经 Python UTF-8 发送命中 2 条）。再用一个确定命中的 ASCII 短查询对照：非零=通道正常，此时中文查询零命中才是真没有。修后判据=中文关键词命中数>0 且 query…"
provenance:
  issue: "#6146"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
会话内 MCP 检索工具加载失败（ToolSearch 连续空返回）时，改用命令行直连 MCP 端点的 JSON-RPC tools/call 做检索，遇到两类「静默空结果」，与「语料里没有」外观完全一样：
1) 中文查询在 Windows GBK 控制台里随 curl -d 出网后变乱码，服务端真实收到的是乱码词，返回空集，全程无报错；
2) 请求头带 Accept: application/json, text/event-stream 且不带 Origin 时，端点只回一个空 SSE 帧（单个冒号），看起来像接口不可用。

## Root Cause

1) curl -d 的字符串按控制台代码页（GBK）编码出网，UTF-8 倒排索引对不上乱码 n-gram——查询在传输途中被「吞」，零结果与真实无匹配不可区分（同类假零见 search-quota-exhaustion-false-zero，那是配额侧，这是编码侧）；
2) 端点按客户端形态分流：官方 hook 客户端用 Accept: application/json + Origin + 自报 UA，带 SSE 兼容 Accept 反而落进空的流式分支。

## Fix

1) 请求体一律用 Python 构造并 encode('utf-8') 发送，或先落 UTF-8 文件再 curl --data-binary @file；禁止在 GBK shell 里拼含中文的 -d 字符串；
2) 直连配方照抄本地 hook 客户端：POST，body=jsonrpc tools/call；头=Content-Type: application/json、Accept: application/json（不带 text/event-stream）、MCP-Protocol-Version: 2025-06-18、Origin: https://<服务域名>、User-Agent 自报。匿名读可不带凭据。

## Verification

双侧判别 + 服务端回显自证（checkable）：响应体带 query 字段回显——回显值≠你发的字面量 = 查询被编码吞掉（实测 GBK 乱码查询回显 U+FFFD 型乱码、0 命中；同一关键词经 Python UTF-8 发送命中 2 条）。再用一个确定命中的 ASCII 短查询对照：非零=通道正常，此时中文查询零命中才是真没有。修后判据=中文关键词命中数>0 且 query 回显逐字等于发送值。
