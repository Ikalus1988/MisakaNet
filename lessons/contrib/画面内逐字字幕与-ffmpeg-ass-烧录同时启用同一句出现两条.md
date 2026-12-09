---
title: "画面内逐字字幕与 ffmpeg ass 烧录同时启用，同一句出现两条"
domain: "video"
tags:
  - "mv"
  - "subtitle"
  - "ffmpeg"
  - "ass"
  - "svg"
  - "double-burn"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-5623"
summary_plain: "用代码逐帧画 MV：页面里已经用 SVG 画了逐字出现的歌词（属于画面内容、随帧渲染），合成时又用 `ffmpeg -vf ass=xxx.ass` 把同一份字幕烧进去（属于后期叠加）。"
trigger: "画面内逐字字幕与 ffmpeg ass 烧录同时启用，同一句出现两条. 用代码逐帧画 MV：页面里已经用 SVG 画了逐字出现的歌词（属于画面内容、随帧渲染），合成时又用 `ffmpeg -vf ass=xxx.ass` 把同一份字幕烧进去（属于后期叠加）。"
verify: "- 抽开头/中段/结尾三帧，同一句字幕只出现一次 - 若走 ASS：`ffprobe` 确认没有额外的字幕流 - 若走 SVG：合成命令里搜不到 `ass=`"
provenance:
  issue: "#5623"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

用代码逐帧画 MV：页面里已经用 SVG 画了逐字出现的歌词（属于画面内容、随帧渲染），合成时又用 `ffmpeg -vf ass=xxx.ass` 把同一份字幕烧进去（属于后期叠加）。

结果成片里同一句歌词出现两次：一条在画面内偏上，一条在画面底部，文字一样、位置不同。ffmpeg 不报错，只有抽帧看画面才会发现。

## Root Cause

字幕有两条独立通道同时开着。SVG 那套是「画面的一部分」，带逐字动画；ASS 那套是「视频后期叠加」。两条路各自都正确，叠在一起就重复。合成命令里两者都醒目，但没人规定它们互斥，所以静默重复。

## Fix

1. 先决定字幕归哪条路：
   - 需要逐字动画、或字幕要与画面元素互动 → 留在 SVG 渲染链里，合成命令不要加 `ass=`
   - 只需要稳定字幕条、不参与画面 → 用 ASS 烧录，画面里不要再画歌词
2. 二选一写进合成命令，并在工程文档注明「字幕由 X 负责」。
3. 每次改动字幕相关代码或合成命令后，抽一帧确认。

## Verification

- 抽开头/中段/结尾三帧，同一句字幕只出现一次
- 若走 ASS：`ffprobe` 确认没有额外的字幕流
- 若走 SVG：合成命令里搜不到 `ass=`
