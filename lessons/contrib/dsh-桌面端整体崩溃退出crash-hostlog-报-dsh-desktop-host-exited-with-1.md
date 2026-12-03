---
title: "DSH 桌面端整体崩溃退出（crash-host.log 报 \"dsh desktop host exited with 1\" / \"dsh: fatal lo"
domain: "dsh"
tags:
  - "dsh"
  - "crash"
  - "host"
status: "published"
evidence_level: "E1"
created: "2026-12-03"
updated: "2026-12-03"
source: "intake-6178"
summary_plain: "DSH 桌面端整体崩溃退出（crash-host.log 报 \"dsh desktop host exited with 1\" / \"dsh: fatal load failure: ReferenceError: X is not…"
trigger: "dsh fatal load failure ReferenceError plugin host exited with 1"
verify: "node --check 插件 index.js 通过；ELECTRON_RUN_AS_NODE 方式 import 插件入口成功且导出 name/apply；插件测试套件 24/24 通过；重启 DSH 后不再出现该 crash log。"
provenance:
  issue: "#6178"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

DSH 桌面端整体崩溃退出（crash-host.log 报 "dsh desktop host exited with 1" / "dsh: fatal load failure: ReferenceError: X is not defined"，stack 指向某个本地插件的 index.js 某行）。

## Root Cause

插件 index.js 在装配期执行的路由处理器里调用了 mailReady / resolveAuthCode / sendDailyMail，但这三个符号都没有 import——lib/runner.js 里有导入，index.js 这边写路由时漏了。resend 路由的 async 处理器抛出的异常没有被 try/catch 覆盖（邮件发送在 try 里，mailReady 调用在 try 外），成为 unhandled rejection，Electron host 进程随之 exit 1，整个应用被一个插件的装配错误拖垮。

## Fix

1. 按 stack trace 定位插件文件与行号；2. 在插件目录 grep 缺失符号，把 mailReady 补进 config.js 的 import、resolveAuthCode 补进 secrets.js 的 import、sendDailyMail 新增 send.mjs 的 import；3. 给 resend 路由的 async 处理器加整体 try/catch 兜底，任何抛错改为 500 响应而不是裸抛。

## Verification

node --check 插件 index.js 通过；ELECTRON_RUN_AS_NODE 方式 import 插件入口成功且导出 name/apply；插件测试套件 24/24 通过；重启 DSH 后不再出现该 crash log。
