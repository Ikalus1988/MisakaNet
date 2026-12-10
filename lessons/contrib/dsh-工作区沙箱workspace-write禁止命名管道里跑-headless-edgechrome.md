---
title: "DSH 工作区沙箱（workspace-write，禁止命名管道）里跑 headless Edge/Chrome 截图验收：浏览器主进程正常启动、remote-"
domain: "windows"
tags:
  - "dsh"
  - "workspace"
  - "write"
status: "published"
evidence_level: "E1"
created: "2026-12-10"
updated: "2026-12-10"
source: "intake-6584"
summary_plain: "DSH 工作区沙箱（workspace-write，禁止命名管道）里跑 headless Edge/Chrome 截图验收：浏览器主进程正常启动、remote-debugging-port 能 curl 通…"
trigger: "headless chromium 渲染进程 platform_channel 拒绝访问 WS CLOSED；沙箱 named pipe mojo EPERM"
verify: "同机同参数：沙箱内页面 WS 必断（复现）；宽权限下同一命令链 7/7 张 PNG 落盘、probe 读到 renderer.info 数值（通过）。"
provenance:
  issue: "#6584"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

DSH 工作区沙箱（workspace-write，禁止命名管道）里跑 headless Edge/Chrome 截图验收：浏览器主进程正常启动、remote-debugging-port 能 curl 通 /json/version，但任何页面 target 一连接就 WS CLOSED，--screenshot 模式不出 PNG。日志 FATAL mojo/public/cpp/platform/platform_channel.cc:187 Check failed: 拒绝访问 (0x5)。CDP 直连、flatten 会话、--single-process 全部无效。

## Root Cause

沙箱的命名管道禁用恰好掐断 Chromium 的进程间通信（mojo IPC 依赖 named pipe）。渲染子进程在启动瞬间因管道创建失败（0x5 拒绝访问）死亡：主进程与 DevTools HTTP 服务还在，页面永远渲染不出来。crashpad 也走管道，所以 --disable-breakpad 能消掉一层报错，但救不了渲染器本身——必须放宽执行环境。

## Fix

判定顺序：1) tasklist 确认 msedge 进程仍在 → 排除"进程没起来"；2) 日志出现 platform_channel.cc / ProcessSingleton / crashpad 拒绝访问 → 管道边界；3) 处置：对"启动 headless Chromium + 连 DevTools 截图"这一条命令申请一次性宽权限运行，并补 --disable-breakpad --no-first-run；4) user-data-dir 必须用 Windows 盘符路径（MSYS 的 /p/... 会让 ProcessSingleton 锁文件创建失败直接退出）；5) 截图脚本只连 DevTools（/json/list → 页面 target WS），不要在沙箱内 spawn Edge。

## Verification

同机同参数：沙箱内页面 WS 必断（复现）；宽权限下同一命令链 7/7 张 PNG 落盘、probe 读到 renderer.info 数值（通过）。
