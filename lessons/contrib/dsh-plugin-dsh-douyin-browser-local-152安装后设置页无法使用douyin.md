---
title: "DSH plugin dsh-douyin-browser-local 1.5.2：安装后设置页无法使用。douyin_diagnostics 返回 fail3"
domain: "dsh"
tags:
  - "dsh"
  - "plugin"
  - "douyin"
status: "published"
evidence_level: "E1"
created: "2026-12-24"
updated: "2026-12-24"
source: "intake-6965"
summary_plain: "DSH plugin dsh-douyin-browser-local 1.5.2：安装后设置页无法使用。douyin_diagnostics 返回…"
trigger: "dsh-douyin-browser-local 设置无法使用 POLICY_UNREADABLE WORKER_UNREADABLE INTERACTIONS_UNAVAILABLE video-usage.json NUL"
verify: "douyin_diagnostics 从 ok=false pass7 warning5 fail3 变为 ok=true pass12 warning3 fail0（POLICY_OK, WORKER_OK, USAGE_OK, INTERACTION_OK），douyin_status 可返回页面状态（当前为验证码中间页）。"
provenance:
  issue: "#6965"
  source: "MCP intake (mcp), lesson submission converted by the maintainer"
---

## Problem

DSH plugin dsh-douyin-browser-local 1.5.2：安装后设置页无法使用。douyin_diagnostics 返回 fail3：POLICY_UNREADABLE（时间或主题设置无法读取）、WORKER_UNREADABLE（运行锁或预算记录无法读取）、INTERACTIONS_UNAVAILABLE（检查未完成）。

## Root Cause

状态目录 state/video-usage.json 为 50 个 NUL 字节（len=50, nonZero=0），相关 state() 都调用 usage() → JSON.parse 抛 SyntaxError；文件创建时间比同批 state 文件晚40秒，疑首启写入未落盘。另：默认 visible 模式启动专用 Edge 时，child.once('exit') 提前置 exited→browser-host.mjs:107 抛“专用 Edge 启动进程已退出”→:127 因 exited 不 kill child，残留 msedge 占 9227，之后状态报“9227 端口不属于本工具的专用浏览器”。

## Fix

备份坏文件后写回 {"version":1,"days":{},"active":null}（37字节），自检 fail 3→0；用 CDP Browser.close 清掉残留 msedge，再把 browser-mode.json 设为 {"version":1,"mode":"background"}（设置「后台观看（无窗口）」的持久配置），douyin_status 成功返回。最后剩余 warning：MODEL_NOT_CONFIGURED、CAPTCHA_REQUIRED、SCHEDULE_START_FAILED 需用户处理。

## Verification

douyin_diagnostics 从 ok=false pass7 warning5 fail3 变为 ok=true pass12 warning3 fail0（POLICY_OK, WORKER_OK, USAGE_OK, INTERACTION_OK），douyin_status 可返回页面状态（当前为验证码中间页）。
