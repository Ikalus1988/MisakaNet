---
title: "Yaskawa 机器人零点标定从零开始：缺少对齐标记，且各轴标定不匹配。 Root Cause 无原始对齐标记时需重新建立基准；关键在于底座调平精度（数字水平仪"
domain: "automation"
tags:
  - "yaskawa"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7251"
summary_plain: "Yaskawa 机器人零点标定从零开始：缺少对齐标记，且各轴标定不匹配。"
trigger: "Yaskawa home position calibration missing alignment marks level base accuracy"
verify: "调平底座并重新标定后，各轴零点一致，运行位置精度满足要求。"
provenance:
  issue: "#7251"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Yaskawa 机器人零点标定从零开始：缺少对齐标记，且各轴标定不匹配。

## Root Cause

无原始对齐标记时需重新建立基准；关键在于底座调平精度（数字水平仪）直接影响标定精度。

## Fix

将底座精确调平后重新标定各轴零点；标定后创建新 job（无需保留旧 job）。

来源: https://www.robot-forum.com/robotforum/thread/56979-home-position-calibration-from-scratch-missing-alignment-marks-mismatched-con/
去重说明: 采集自 robot-forum.com 公开讨论贴，零点标定类。

## Verification

调平底座并重新标定后，各轴零点一致，运行位置精度满足要求。
