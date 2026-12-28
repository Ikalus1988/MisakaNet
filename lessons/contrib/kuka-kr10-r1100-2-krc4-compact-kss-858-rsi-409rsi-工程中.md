---
title: "KUKA KR10 R1100-2 + KRC4 Compact, KSS 8.5.8, RSI 4.0.9：RSI 工程中 Object Stop 偶发返回"
domain: "automation"
tags:
  - "kuka"
  - "kr10"
  - "r1100"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7132"
summary_plain: "KUKA KR10 R1100-2 + KRC4 Compact, KSS 8.5.8, RSI 4.0.9：RSI 工程中 Object Stop 偶发返回 KSS29002 / RSIBad。"
trigger: "KSS29002 RSIBad RSI Stop ExitMoveCorr KRC4 KSS8.5.8"
verify: "在 RSI_MOVECORR 模式外触发 Stop 不再报 KSS29002；模式匹配后连续运行无 RSIBad。"
provenance:
  issue: "#7132"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KR10 R1100-2 + KRC4 Compact, KSS 8.5.8, RSI 4.0.9：RSI 工程中 Object Stop 偶发返回 KSS29002 / RSIBad。

## Root Cause

RSI 工程中 Stop 功能块配置 mode: 'ExitMoveCorr'，但机器人当前不在 RSI_MOVECORR 模式时触发该 Stop，报 KSS29002/RSIBad。作者确认“found the source of the error”。

## Fix

将 Stop 块的 mode 与实际 RSI 运行模式对齐（进入 MoveCorr 再触发 ExitMoveCorr），或用 RSIMonitor 监视输入状态后再触发。

来源: https://www.robot-forum.com/robotforum/thread/34187-error-kss29002-object-stop-returns-error-rsibad-pops-up-sometimes/
去重说明: 采集自 robot-forum.com 公开讨论贴，RSI 配置类故障。

## Verification

在 RSI_MOVECORR 模式外触发 Stop 不再报 KSS29002；模式匹配后连续运行无 RSIBad。
