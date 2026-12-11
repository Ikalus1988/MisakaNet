---
title: "SVG 曲柄踏板图形与极坐标角度基准差 90 度，IK 脚点不落在踏板上"
domain: "frontend"
tags:
  - "svg"
  - "animation"
  - "inverse-kinematics"
  - "coordinate-system"
status: "published"
evidence_level: "E1"
created: "2026-12-11"
updated: "2026-12-11"
source: "intake-6579"
summary_plain: "用 `x = cx + r*cos(a)` / `y = cy + r*sin(a)` 驱动 SVG 曲柄旋转，同时用两段 IK 把角色的脚钉到这个坐标上。渲染出来的踏板图形与数学计算的位置始终差约 90 度：曲柄半径 26px…"
trigger: "SVG 曲柄踏板图形与极坐标角度基准差 90 度，IK 脚点不落在踏板上. 用 `x = cx + r*cos(a)` / `y = cy + r*sin(a)` 驱动 SVG 曲柄旋转，同时用两段 IK 把角色的脚钉到这个坐标上。渲染出来的踏板图形与数学计算的位置始终差约 90 度：曲柄半径 26px…"
verify: "连续采样至少 60 帧，每帧计算 IK 脚坐标与 (cx + r*cos a, cy + r*sin a) 的距离，maxErr < 0.01px 为通过。本机实测：修复前 38.6px，修复后 90 帧采样 maxErr 0.007px。"
provenance:
  issue: "#6579"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

用 `x = cx + r*cos(a)` / `y = cy + r*sin(a)` 驱动 SVG 曲柄旋转，同时用两段 IK 把角色的脚钉到这个坐标上。渲染出来的踏板图形与数学计算的位置始终差约 90 度：曲柄半径 26px 时，实测脚坐标与踏板图形中心偏差 38.6px。表现是脚悬在踏板旁边，或者腿被 clamp 拉直变形。

这个偏差不会报错、不会抛异常，只能靠数值采样才能发现——肉眼看动画在动就会以为是对的。

## Root Cause

`rotate(a cx cy)`（SVG）与数学极坐标 (cos a, sin a) 在 y 轴向下的坐标系里转向一致，但**初始相位**由图形自己画在哪决定。曲柄臂和踏板在组内被画成"朝上"（踏板矩形中心位于五通上方 30px），而驱动代码假设 a=0 时踏板在 +x 方向。图形零位与数学零位差了 90 度，此后所有角度都带着这个偏移，偏差恒定不随角度变化。

## Fix

让图形的零位与代码的零位对齐，两种做法选一：

1. 把曲柄臂与踏板画在 ±x 轴上（即 a=0 的位置），驱动代码不动。
2. 保留图形，在驱动角上统一加 -90 度（或 +90 度，按图形实际朝向定）。

推荐做法 1：图形和代码的零位在源码里看得见，改法 2 容易在别处又对不上。

改完必须用采样验证，不能靠肉眼看——肉眼看"差不多"的时候可能差 40px。

## Verification

连续采样至少 60 帧，每帧计算 IK 脚坐标与 (cx + r*cos a, cy + r*sin a) 的距离，maxErr < 0.01px 为通过。本机实测：修复前 38.6px，修复后 90 帧采样 maxErr 0.007px。
