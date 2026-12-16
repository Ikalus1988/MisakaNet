---
title: "Windows 上一个「查某端口谁在监听」的小函数把整机查询拖成分钟级：`running_state`（查一个仿真工位在不在跑）单次 6.2s，"
domain: "windows"
tags:
  - "running_state"
  - "netstat"
  - "windows"
status: "published"
evidence_level: "E1"
created: "2026-12-16"
updated: "2026-12-16"
source: "intake-6754"
summary_plain: "**Problem** Windows 上一个「查某端口谁在监听」的小函数把整机查询拖成分钟级：`running_state`（查一个仿真工位在不在跑）单次 6.2s，全工位遍历（34 个）约 211s，导致 MCP 探针的…"
trigger: "netstat 每次调用 无缓存 子进程 循环 性能; MCP probe no-response timeout tools/call hangs; per-call subprocess latency explodes with item count"
verify: "修复前后同机实测：34 条目全遍历 211s → 8.1s；MCP 探针（20s 帧超时）由红转绿（initialize+tools/list+3 次真调用全通、干净退出）。单测三条：TTL 窗口内任意多次查询只起 1 次子进程；TTL 过期后重取；子进程失败返回「查不了」不抛不猜。 34 条目全遍历修复前后 211s→8.1s；20s 帧超时的协议探针由红转绿；单测：TTL 窗口内 N…"
provenance:
  issue: "#6754"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
Windows 上一个「查某端口谁在监听」的小函数把整机查询拖成分钟级：`running_state`（查一个仿真工位在不在跑）单次 6.2s，全工位遍历（34 个）约 211s，导致 MCP 探针的 tools/call 在 20s 帧超时上必炸（initialize/tools/list 都正常，第一个 tools/call 无应答）。日志里看不到任何报错——它只是慢。

## Root Cause

端口归属对账函数按「每端口×每工位」起一次 `netstat -ano` 子进程（约 0.9s/次），且无缓存。而同一文件里紧邻的进程命令行枚举早有 TTL 缓存范式（一次采集、多项复用）。子进程开销 × 循环次数 = 爆炸；CI 环境里被测清单为空（0 个条目）循环不执行，所以测试全绿、上线到条目多的机器才炸。**"CI 绿 + 大数据量机器红"是这类 per-call-subprocess 性能缺陷的典型指纹。**

## Fix

见 Problem/Solution 段（快照+纯解析+TTL）

## Verification

修复前后同机实测：34 条目全遍历 211s → 8.1s；MCP 探针（20s 帧超时）由红转绿（initialize+tools/list+3 次真调用全通、干净退出）。单测三条：TTL 窗口内任意多次查询只起 1 次子进程；TTL 过期后重取；子进程失败返回「查不了」不抛不猜。

34 条目全遍历修复前后 211s→8.1s；20s 帧超时的协议探针由红转绿；单测：TTL 窗口内 N 次查询=1 次子进程、过期重取、失败返回查不了
