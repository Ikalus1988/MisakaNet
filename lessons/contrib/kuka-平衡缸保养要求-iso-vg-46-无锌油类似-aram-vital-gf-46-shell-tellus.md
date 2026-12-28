---
title: "KUKA 平衡缸保养要求 ISO VG 46 无锌油（类似 ARAM VITAL GF 46 / Shell Tellus S3 V 46），问为什么必须无锌。"
domain: "automation"
tags:
  - "kuka"
  - "iso"
  - "vg"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7250"
summary_plain: "KUKA 平衡缸保养要求 ISO VG 46 无锌油（类似 ARAM VITAL GF 46 / Shell Tellus S3 V 46），问为什么必须无锌。"
trigger: "KUKA counterbalance zincless oil ISO VG 46 hydraulic additive seal compatibility"
verify: "使用指定无锌油后，平衡缸无泄漏、无异常磨损。"
provenance:
  issue: "#7250"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA 平衡缸保养要求 ISO VG 46 无锌油（类似 ARAM VITAL GF 46 / Shell Tellus S3 V 46），问为什么必须无锌。

## Root Cause

锌基添加剂会在金属表面形成保护膜，但在平衡缸密封/阀体环境中可能引起化学兼容性问题（腐蚀密封件/阀芯）。KUKA 规定使用厂家指定无锌液压油。

## Fix

严格使用 KUKA 指定的无锌 ISO VG 46 液压油；Shell Tellus S3 V 46 等无锌替代品可用。

来源: https://www.robot-forum.com/robotforum/thread/56845-why-zincless-oil-for-kuka-counterbalance-system/
去重说明: 采集自 robot-forum.com 公开讨论贴，润滑/保养知识类。

## Verification

使用指定无锌油后，平衡缸无泄漏、无异常磨损。
