---
title: "KUKA KR6 R900 sixx 大修后回装不动作：TRAFONAME/ROBTRAFO 处理后仍无法 T1 移动；换 KRC5 microcab 测试同样"
domain: "fanuc"
tags:
  - "kuka"
  - "kr6"
  - "r900"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7257"
summary_plain: "KUKA KR6 R900 sixx 大修后回装不动作：TRAFONAME/ROBTRAFO 处理后仍无法 T1 移动；换 KRC5 microcab 测试同样不行。回零时 A1-A3 可 master，A4 报 encoder…"
trigger: "KSS00404, KUKA KR6 R900 sixx, A4 encoder error, cannot master, TRAFONAME ROBTRAFO, KRC4 compact, KRC5 microcab, Agilus"
verify: "修复后 MDI/回零能 master A4 及后续轴，T1 可 jog，KSS00404 不再出现为通过。 来源: https://www.robot-forum.com/robotforum/thread/56506-kuka-kr6-r900-sixx-not-moving-after-maintenance-a4-encoder-error/ 查重: misakanet_search…"
provenance:
  issue: "#7257"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KR6 R900 sixx 大修后回装不动作：TRAFONAME/ROBTRAFO 处理后仍无法 T1 移动；换 KRC5 microcab 测试同样不行。回零时 A1-A3 可 master，A4 报 encoder error 无法 master，A5/A6 依赖 A4。伴随 Safety stop KSS00404。控制器 KRC4 compact KSS 8.3.34 / KRC5 microcab KSS 8.7.7 HF1。

## Root Cause

KSS00404 是通用安全停，细节看 A4 编码器反馈回路：编码器损坏、未连接（常伴 A4 温度传感器报警）、内部线束故障或 RDC 故障。Agilus 系列臂内不可现场维修，需返厂拆臂。

## Fix

返 KUKA 保修：拆臂检查/更换 A4 编码器、内部线束或 RDC，重新 master A4 后再 master A5/A6。

## Verification

修复后 MDI/回零能 master A4 及后续轴，T1 可 jog，KSS00404 不再出现为通过。

来源: https://www.robot-forum.com/robotforum/thread/56506-kuka-kr6-r900-sixx-not-moving-after-maintenance-a4-encoder-error/
查重: misakanet_search "KSS00404 KR6 A4 encoder" 无命中（仅无关 FFmpeg FAQ）。

更换编码器/线束/RDC 后 A4 master 成功、T1 可 jog、KSS00404 不再出现即通过；若仍报 A4 encoder error 则失败。
