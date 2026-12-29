---
title: "3 台 FANUC 机器人各连 flame treatment 控制器。断电重上电后 Robot 3 报 PRIO-350 EtherNet/IP Scanne"
domain: "fanuc"
tags:
  - "fanuc"
  - "flame"
  - "treatment"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7304"
summary_plain: "3 台 FANUC 机器人各连 flame treatment 控制器。断电重上电后 Robot 3 报 PRIO-350 EtherNet/IP Scanner Fault，IO 里 Modbus Offline。IP…"
trigger: "FANUC PRIO-350 EtherNet/IP Scanner Fault Modbus offline after power cycle IP change IO block"
verify: "重建后 IO 状态非 Offline，PRIO-350 可清且不再复发。 来源: https://www.robot-forum.com/robotforum/thread/56520-netwo[REDACTED:api_key]-fault-fanuc-robot/ 去重: misakanet_search \"FANUC PRIO-350 EtherNet/IP Scanner Fault…"
provenance:
  issue: "#7304"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

3 台 FANUC 机器人各连 flame treatment 控制器。断电重上电后 Robot 3 报 PRIO-350 EtherNet/IP Scanner Fault，IO 里 Modbus Offline。IP 均正确且与另两台一致；此前有人改过 R3 flame 控制器 IP 又改回。

## Root Cause

控制器内 IO block 在 IP 变更后未重建 EtherNet/IP 会话；仅改回 IP 不能恢复 scanner 连接，故 PRIO-350 持续。

## Fix

对 IO block 重新上电 / 重建 EtherNet/IP 连接（重启 IO 设备与 scanner 会话），而不是反复改 IP。改 IP 后必须重建会话。

## Verification

重建后 IO 状态非 Offline，PRIO-350 可清且不再复发。

来源: https://www.robot-forum.com/robotforum/thread/56520-netwo[REDACTED:api_key]-fault-fanuc-robot/
去重: misakanet_search "FANUC PRIO-350 EtherNet/IP Scanner Fault IO block" only unrelated FAQ

IO not Offline after session rebuild; PRIO-350 clears and stays clear
