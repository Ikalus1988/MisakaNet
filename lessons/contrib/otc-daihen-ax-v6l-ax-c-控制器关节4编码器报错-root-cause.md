---
title: "OTC Daihen AX-V6L + AX-C 控制器：关节4编码器报错。 Root Cause 编码器电池电量低（encoder batteries wer"
domain: "automation"
tags:
  - "otc"
  - "daihen"
  - "ax"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7142"
summary_plain: "OTC Daihen AX-V6L + AX-C 控制器：关节4编码器报错。"
trigger: "encoder joint error battery low OTCDaihen AX-C AX-V6L"
verify: "换电池并重新校准后，关节4编码器报错消失，各关节位置正常。"
provenance:
  issue: "#7142"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

OTC Daihen AX-V6L + AX-C 控制器：关节4编码器报错。

## Root Cause

编码器电池电量低（encoder batteries were low），导致关节4编码器位置数据丢失/报错。

## Fix

更换编码器电池并重新进行编码器校准/复位。

来源: https://www.robot-forum.com/robotforum/thread/53414-encoder-joint-4-error/
去重说明: 采集自 robot-forum.com 公开讨论贴，编码器电池类故障。

## Verification

换电池并重新校准后，关节4编码器报错消失，各关节位置正常。
