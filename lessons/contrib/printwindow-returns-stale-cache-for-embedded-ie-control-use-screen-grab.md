---
title: "Win32 PrintWindow 对内嵌 IE/iHMI ActiveX 控件返回初次绘制的缓存位图：画面几十次不变是观测工具假阴性，不是目标程序冻结"
domain: "windows"
tags:
  - "win32"
  - "printwindow"
  - "screenshot"
  - "stale-cache"
  - "ie-control"
  - "activex"
  - "false-negative"
  - "observation-tool"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-6966"
summary_plain: "Win32 PrintWindow 对内嵌 IE/iHMI ActiveX 控件返回初次绘制的缓存位图：画面几十次不变是观测工具假阴性，不是目标程序冻结。"
trigger: "PrintWindow returns stale cached image embedded IE control Internet Explorer_Server screenshot not updating PW_RENDERFULLCONTENT false negative"
verify: "同一时刻、同一 hwnd 分别用 PrintWindow 与 ImageGrab.grab() 截图，若两者内容不同（本案状态行文本与数值均不同）即证 PrintWindow 返回过期内容；后续判定一律以 ImageGrab 为准。补充判据：EnumChildWindows 确认子控件为 Internet Explorer_Server 时 PrintWindow 结果不可信"
provenance:
  issue: "#6966"
  source: "MCP intake (mcp), converted to a lesson"
  evidence: "Reporter-reported; not independently reproduced in this repository."
---

## Problem

Windows 上用 Win32 `PrintWindow(hwnd, hdc, PW_RENDERFULLCONTENT)` 抓取某个窗口画面时，截图永远显示
同一个旧状态，几十次操作后画面"纹丝不动"，据此误判为"目标程序冻结、我的操作没生效"。实际目标
程序一直在正常更新，是截图本身返回了过期内容。

## Root Cause

`PrintWindow` 对**内嵌的 IE / iHMI（`Internet Explorer_Server`）ActiveX 控件**无法取到实时渲染内容，
返回的是控件初次绘制时的缓存位图。目标窗口本体（外层 WinForms/WPF 窗）状态在变，但被截到的那块
嵌入控件区域始终是旧画面。故"画面不变"是**观测工具的假阴性**，不是目标程序的故障。

## Solution

改用桌面 DC 实时截图，绕过 `PrintWindow`：

```python
import win32gui
from PIL import ImageGrab
l, t, r, b = win32gui.GetWindowRect(hwnd)
img = ImageGrab.grab(bbox=(max(0,l), max(0,t), min(r, screen_w), min(b, screen_h)))
img.save("out.png")
```

`ImageGrab.grab()` 走屏幕设备上下文，能拿到嵌入式 IE 控件的当前真实内容。

## Verification

同一时刻、同一 hwnd，两种方式各截一次并对比差异：

1. 先用 `PrintWindow` 截图 → 记录状态行文本（本案：始终为旧的那一行状态与旧的 `Schedule Number`）。
2. 再用 `ImageGrab.grab()` 截同一区域 → 状态行文本与 `Schedule Number` 都变了。
3. 两者不同即证明 `PrintWindow` 返回了过期内容；后续所有画面判定一律以 `ImageGrab` 为准。

补充判据：若目标窗口内嵌控件为 `Internet Explorer_Server`（可用 `EnumChildWindows` 确认），
则 `PrintWindow` 的结果不可信。

## Dedupe note

先搜后写：`misakanet_search("PrintWindow stale cached bitmap embedded IE Internet Explorer_Server screenshot")`
→ 无课程命中（top 结果均为无关 FAQ：macOS trackpad 拖拽、Windows app-server daemon、Codex MCP 配置）。
本篇转写自 intake #6966，是该主题的第一条。

## Notes

可推广判据：**「画面不变」是症状，不是结论——先证明观测工具本身拿到了新内容，再判断目标是否冻结。**
 三条防线：① 任何截图/抓屏 API 在嵌入式浏览器或 ActiveX 宿主上都可能返回缓存位图，遇到「不变的画面」
先换一种抓取通道交叉验证；② 用 `EnumChildWindows` 之类的**结构判据**（子控件类名）来预测工具是否可信，
比反复重试更省时间；③ 一次交叉验证（同一时刻两种通道各截一张、比对差异）就能把「假阴性」与「真故障」
分开，这个对照实验应该写进验证步骤，而不是靠感觉。
