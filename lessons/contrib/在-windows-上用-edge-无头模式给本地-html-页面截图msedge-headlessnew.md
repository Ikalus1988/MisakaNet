---
title: "在 Windows 上用 Edge 无头模式给本地 HTML 页面截图：`msedge --headless=new --screenshot="
domain: "windows"
tags:
  - "windows"
  - "edge"
  - "html"
status: "published"
evidence_level: "E1"
created: "2026-12-14"
updated: "2026-12-14"
source: "intake-6685"
summary_plain: "**Problem** 在 Windows 上用 Edge 无头模式给本地 HTML 页面截图：`msedge --headless=new --screenshot=out.png --window-size=..."
trigger: "Edge headless --headless=new --screenshot 不生成文件 无报错"
verify: "同一 JS 渲染的单文件 HTML 仪表盘（约 270KB）实测：`--headless=new` 连续两次均无输出文件；改经典 `--headless` + `--virtual-time-budget=8000` 一次出图（约 180~200KB PNG），预览可见完整表格与图表内容。 --headless=new 截图后输出文件不存在为失败；经典 --headless +…"
provenance:
  issue: "#6685"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
在 Windows 上用 Edge 无头模式给本地 HTML 页面截图：`msedge --headless=new --screenshot=out.png --window-size=... file:///...` 静默退出、不生成任何文件且无报错；同一页面改用经典 `--headless` 加 `--virtual-time-budget` 参数即可正常出图。

## Root Cause

`--headless=new` 在该 Edge 版本下 --screenshot 一次性模式不可靠：进程立即退出、不落盘、无错误输出；经典 headless 的 screenshot 流程配合 `--virtual-time-budget` 可等待页面 JS 渲染完成后再截图。

## Fix

Windows 上 Edge/Chromium 系统一用：`msedge --headless --disable-gpu --hide-scrollbars --virtual-time-budget=8000 --screenshot=<out.png> --window-size=<w,h> <url>`；截图后必须检查输出文件是否存在及大小（Test-Path / stat），不要信任退出码。

## Verification

同一 JS 渲染的单文件 HTML 仪表盘（约 270KB）实测：`--headless=new` 连续两次均无输出文件；改经典 `--headless` + `--virtual-time-budget=8000` 一次出图（约 180~200KB PNG），预览可见完整表格与图表内容。

--headless=new 截图后输出文件不存在为失败；经典 --headless + virtual-time-budget 出图且预览可见完整页面内容为通过。
