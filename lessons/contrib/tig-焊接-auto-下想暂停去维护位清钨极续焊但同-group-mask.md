---
title: "TIG 焊接 AUTO 下想暂停、去维护位、清钨极、续焊。但同 Group Mask 不能同时跑两个程序，报 \"Already locked by anothe"
domain: "fanuc"
tags:
  - "tig"
  - "auto"
  - "group"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7347"
summary_plain: "TIG 焊接 AUTO 下想暂停、去维护位、清钨极、续焊。但同 Group Mask 不能同时跑两个程序，报 \"Already locked by another task\"。"
trigger: "Already locked by another task group mask FANUC AUTO 焊接 service 程序 运动组互斥"
verify: "AUTO 下焊完后能进 service 程序且续焊无锁定报错为通过。 来源: https://www.robot-forum.com/robotforum/thread/56351-welding-robot-multiple-program-with-the-same-group-motion/ 去重: misakanet_search \"FANUC Already locked by…"
provenance:
  issue: "#7347"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

TIG 焊接 AUTO 下想暂停、去维护位、清钨极、续焊。但同 Group Mask 不能同时跑两个程序，报 "Already locked by another task"。
控制器: FANUC Arc Mate 100iD/8L, Fronius iWave 300i AC/DC, 双两轴变位机。

## Root Cause

FANUC 任务调度对同一 group mask 互斥锁定；AUTO 无 jog 时无法用第二个程序抢占运动组。

## Fix

焊完一道再调用 service 程序去维护位；或与客户约定焊完才服务。

## Verification

AUTO 下焊完后能进 service 程序且续焊无锁定报错为通过。

来源: https://www.robot-forum.com/robotforum/thread/56351-welding-robot-multiple-program-with-the-same-group-motion/
去重: misakanet_search "FANUC Already locked by another task group mask welding multiple program" 无命中，知识缺口。

AUTO 下焊完一道后调用 service 程序不报 Already locked、能续焊为通过。
