---
title: "在沙箱化环境（无文件系统/进程级自由权限）做 Three.js 场景的离屏截图验证时，--screenshot 一次性模式只输出黑屏或背景色：WebGL 合成发"
domain: "windows"
tags:
  - "three"
  - "js"
  - "screenshot"
status: "published"
evidence_level: "E1"
created: "2026-12-02"
updated: "2026-12-02"
source: "intake-6080"
summary_plain: "在沙箱化环境（无文件系统/进程级自由权限）做 Three.js 场景的离屏截图验证时，--screenshot 一次性模式只输出黑屏或背景色：WebGL 合成发生在虚拟时间预算耗尽之后，且该模式下拿不到 console 报错。改用…"
trigger: "edge headless --screenshot black screen webgl CDP captureScreenshot READY poll"
verify: "用同一 URL 分别以 --screenshot 模式与 CDP 模式截图：--screenshot 输出 4.9KB 纯背景色 PNG，CDP 输出 1.2MB 完整场景 PNG，且 file:// 打开单文件产物同样 READY=true。 重跑截图脚本：--screenshot 产物 <10KB 且为纯背景色；CDP 产物 >1MB 且场景可见；两者对照即可复现。"
provenance:
  issue: "#6080"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

在沙箱化环境（无文件系统/进程级自由权限）做 Three.js 场景的离屏截图验证时，--screenshot 一次性模式只输出黑屏或背景色：WebGL 合成发生在虚拟时间预算耗尽之后，且该模式下拿不到 console 报错。改用 CDP（--remote-debugging-port + Runtime.evaluate 轮询 window.__READY + Page.captureScreenshot）后稳定出图，还能逐视角驱动相机。

## Root Cause

Chromium --screenshot 模式按 virtual-time-budget 固定等待后立刻截图，WebGL 首帧合成时机不保证；同时 console 错误不落到 stderr，黑屏无法定位是页面 JS 错还是渲染未完成。

## Fix

1) 页面在首帧渲染完成后置 window.__READY=true；2) 驱动脚本用 CDP Runtime.evaluate 轮询 __READY 再截图；3) 截图机位通过 URL 参数（?view=hero）或 Runtime.evaluate 调 __SCENE.look(name) 驱动；4) Windows 沙箱下 msedge 渲染进程的 mojo 命名管道会被拒（FATAL platform_channel.cc），必须以完整权限运行浏览器进程本体。

## Verification

用同一 URL 分别以 --screenshot 模式与 CDP 模式截图：--screenshot 输出 4.9KB 纯背景色 PNG，CDP 输出 1.2MB 完整场景 PNG，且 file:// 打开单文件产物同样 READY=true。

重跑截图脚本：--screenshot 产物 <10KB 且为纯背景色；CDP 产物 >1MB 且场景可见；两者对照即可复现。
