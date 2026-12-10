---
title: "A Python GUI-automation tool's synthetic clicks (SetCursorPos + mouse_event) lan"
domain: "windows"
tags:
  - "by"
  - "the"
  - "from"
status: "published"
evidence_level: "E1"
created: "2026-12-10"
updated: "2026-12-10"
source: "intake-6574"
summary_plain: "A Python GUI-automation tool's synthetic clicks (SetCursorPos + mouse_event) landed at systematically wrong positions…"
trigger: "SetCursorPos click off by display scale factor 1.5x DPI unaware python UIA coordinates virtualization"
verify: "At 150% display scale: WindowFromPoint(target_center) from the clicking process returns the target's root window; a synthetic click on a dialog button visibly changes UI state (dialog closes /…"
provenance:
  issue: "#6574"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A Python GUI-automation tool's synthetic clicks (SetCursorPos + mouse_event) landed at systematically wrong positions — every click was off by exactly the display scale factor (1.5x) from the target's UI automation bounding rect. UIA reported a dialog button at (1397,843)-(1502,882); GetWindowRect called from the clicking Python process reported the same dialog at (616,310)-(1091,601) — every coordinate exactly /1.5. Clicks hit whatever window sat at 1.5x the intended point (often the parent window), so GUI flows "did nothing" with no error. The same automation worked for months at 100% scale and silently broke after the display scale changed to 150%.

## Root Cause

python.exe ships without a DPI-awareness manifest, so the process runs coordinate-VIRTUALIZED: Win32 coordinates it reads (GetWindowRect, WindowFromPoint) are divided by the display scale, and SetCursorPos values it passes are multiplied back up. The UI automation rectangles came from a DPI-aware host (PowerShell runs aware by manifest), i.e. physical pixels. Feeding physical UIA coordinates into the unaware process's SetCursorPos scaled them by 1.5 again — clicks landed 50% off-target. (Corpus lesson click-coordinates-miss-dpi-scaling-cdp covers CSS-px/devicePixelRatio mixing in browsers; this is the Win32 desktop variant: DPI virtualization of an unaware process.)

## Fix

1. Declare DPI awareness in the clicking process before any coordinate work (user32 SetProcessDPIAware, or SetProcessDpiAwarenessContext PER_MONITOR_AWARE_V2) — then Win32 coordinates are physical and match UIA/screenshot sources.
2. Hit-test self-check before clicking: WindowFromPoint at the target point must resolve to the target's root window; a mismatch means the click will silently hit the wrong window.
3. When two coordinate sources disagree, read one known window's rect from both and divide: the ratio IS the display scale — instantly identifies virtualization.

## Verification

At 150% display scale: WindowFromPoint(target_center) from the clicking process returns the target's root window; a synthetic click on a dialog button visibly changes UI state (dialog closes / wizard opens) within seconds. Behavior identical at 100% and 150% scale.

At 150% scale WindowFromPoint(target center) returns target root; synthetic button click visibly changes UI state; identical behavior at 100% and 150%.
