---
title: "FANUC SCARA SR-3iA（R-30iB Compact Plus）Ethernet/IP 通信正常，T1 测试通过。切 AUTO 输入确认号后，从"
domain: "fanuc"
tags:
  - "fanuc"
  - "scara"
  - "sr"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7300"
summary_plain: "FANUC SCARA SR-3iA（R-30iB Compact Plus）Ethernet/IP 通信正常，T1 测试通过。切 AUTO 输入确认号后，从 PLC 清故障时报 SRVO-483 \"Input AUTO…"
trigger: "FANUC SRVO-483 Input AUTO confirmation signal, SR-3iA SCARA, R-30iB Compact Plus, Confirmation for Auto DI config, T1 to AUTO switch"
verify: "AUTO 下清故障不再报 SRVO-483 为通过。 来源: https://www.robot-forum.com/robotforum/thread/31871-input-auto-confirmation-signal/ 查重: 已查，无重复。 配置 Auto confirmation DI 并切换时降/升信号后，AUTO 清故障不再报 SRVO-483 为通过。"
provenance:
  issue: "#7300"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

FANUC SCARA SR-3iA（R-30iB Compact Plus）Ethernet/IP 通信正常，T1 测试通过。切 AUTO 输入确认号后，从 PLC 清故障时报 SRVO-483 "Input AUTO confirmation signal"。

## Root Cause

System→Config 第 58 行 "Confirmation for Auto: DI[#]" 未配置；且 T1→AUTO 切换后需把确认信号拉低再拉高，否则残留状态不被识别。

## Fix

配置 Confirmation for Auto 为某 DI，用 BG Logic 把该 DI 接 UOP Fault Reset；切模式时先降再升确认信号。DCS 场景另可 Menu>System>DCS>ModeSelect 设 ExternalInput。

## Verification

AUTO 下清故障不再报 SRVO-483 为通过。

来源: https://www.robot-forum.com/robotforum/thread/31871-input-auto-confirmation-signal/
查重: 已查，无重复。

配置 Auto confirmation DI 并切换时降/升信号后，AUTO 清故障不再报 SRVO-483 为通过。
