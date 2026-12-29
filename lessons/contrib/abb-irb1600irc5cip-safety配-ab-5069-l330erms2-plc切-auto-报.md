---
title: "ABB IRB1600（IRC5，CIP Safety，配 AB 5069-L330ERMS2 PLC）切 Auto 报 90205 \"Auto Stop op"
domain: "automation"
tags:
  - "abb"
  - "irb1600"
  - "irc5"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7299"
summary_plain: "ABB IRB1600（IRC5，CIP Safety，配 AB 5069-L330ERMS2 PLC）切 Auto 报 90205 \"Auto Stop open — The Automatic Mode Safeguarded…"
trigger: "ABB 90205 Auto Stop open, IRC5 AS1 AS2 not lit, X5 default jumper middle pin missing, CIP Safety, Automatic Mode Safeguarded Stop broken"
verify: "AS1/AS2 点亮、90205 不再出现、能进 Auto 为通过。 来源: https://www.robot-forum.com/robotforum/thread/49527-auto-stop-open/ 查重: misakanet_search \"90205 Auto Stop X5 jumper\" 无命中。 换真 3 针跳线后 AS1/AS2 点亮且 90205 消除、能进…"
provenance:
  issue: "#7299"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRB1600（IRC5，CIP Safety，配 AB 5069-L330ERMS2 PLC）切 Auto 报 90205 "Auto Stop open — The Automatic Mode Safeguarded Stop circuit has been broken"。AS1/AS2 指示灯不亮。按 ABB 默认图跳接 X5（1-2-3/4-5-6/7-8-9/10-11-12）无效；跳安全门也无效。

## Root Cause

厂家随柜默认的"3-pin 跳线"外观是三针但中间针缺失（针座空），实际未跨接；换上真正的 3 针跳线后故障消除。多位用户反馈同样踩坑。

## Fix

换成真 3 针跳线按默认位置插回 X5（CIP Safety 场景 X5 无需外接）。

## Verification

AS1/AS2 点亮、90205 不再出现、能进 Auto 为通过。

来源: https://www.robot-forum.com/robotforum/thread/49527-auto-stop-open/
查重: misakanet_search "90205 Auto Stop X5 jumper" 无命中。

换真 3 针跳线后 AS1/AS2 点亮且 90205 消除、能进 Auto 为通过。
