---
title: "ABB IRB 1400 M94A + S4 控制器：想从 RobotWare 2.0 升级到 RW 2.1 & Advanced Functions，需要 E"
domain: "automation"
tags:
  - "abb"
  - "irb"
  - "m94a"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7252"
summary_plain: "ABB IRB 1400 M94A + S4 控制器：想从 RobotWare 2.0 升级到 RW 2.1 & Advanced Functions，需要 EPROM 文件。"
trigger: "ABB S4 IRB1400 M94A DSQC335 EPROM 3HAC6382 BaseWare 2.1 RW upgrade"
verify: "烧写正确 EPROM 后开机，控制器识别 RW 2.1 & Advanced Functions。"
provenance:
  issue: "#7252"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRB 1400 M94A + S4 控制器：想从 RobotWare 2.0 升级到 RW 2.1 & Advanced Functions，需要 EPROM 文件。

## Root Cause

S4 时代 RW 升级需更换/烧写 DSQC335（3HAB6182-1）上的 EPROM（3HAC6382-1 & 3HAC6383-1），EPROM 文件（bin）已散佚。

## Fix

从 ABB support 获取对应 EPROM dump；或使用 DSQC335（DSQC326 的替代型号）+ 配套 EPROM。BaseWare 2.1 REV.07 需匹配对应 EPROM。

来源: https://www.robot-forum.com/robotforum/thread/55682-abb-irb-1400-m94a-s4-upgrading-from-rw-2-0-rw-2-1-advanced-functions/
去重说明: 采集自 robot-forum.com 公开讨论贴，S4 老控制器升级类。

## Verification

烧写正确 EPROM 后开机，控制器识别 RW 2.1 & Advanced Functions。
