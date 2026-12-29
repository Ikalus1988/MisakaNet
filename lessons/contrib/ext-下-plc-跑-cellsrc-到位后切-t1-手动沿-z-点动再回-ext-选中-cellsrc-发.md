---
title: "EXT 下 PLC 跑 Cell.src 到位后切 T1 手动沿 Z 点动，再回 EXT 选中 Cell.src 发 EXTERNAL_START，机器人高速冲"
domain: "automation"
tags:
  - "ext"
  - "plc"
  - "cell"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7341"
summary_plain: "EXT 下 PLC 跑 Cell.src 到位后切 T1 手动沿 Z 点动，再回 EXT 选中 Cell.src 发 EXTERNAL_START，机器人高速冲回点动前位置后才按 PLC 继续。Cell.src 开头加了 PTP…"
trigger: "KRC4 EXT Cell.src EXTERNAL_START 暴走 快速移动 T1 jog BCO $POS_ACT 未 Cancel"
verify: "重新 Select 后 EXTERNAL_START 不再暴走（机器人从当前位按程序正常运行）为通过。 来源: https://www.robot-forum.com/robotforum/thread/56359-krc4-sudden-rapid-movement-when-starting-cell-src-in-ext-mode-after-jogging-in-t1/ 去重…"
provenance:
  issue: "#7341"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

EXT 下 PLC 跑 Cell.src 到位后切 T1 手动沿 Z 点动，再回 EXT 选中 Cell.src 发 EXTERNAL_START，机器人高速冲回点动前位置后才按 PLC 继续。Cell.src 开头加了 PTP $POS_ACT 做 BCO/SAK。
控制器: KUKA KRC4, KSS 8.3.33, Cell.src + EtherNet/IP PLC。

## Root Cause

程序未 Cancel 仅恢复执行时会回到先前程序点；EXT 在 Select 后强制 BCO 检查，而 PTP $POS_ACT 是绕过 BCO 的手段，反而掩盖了回退语义。

## Fix

T1 点动前 Cancel 程序或返回后重新 Select/从头启动 Cell.src；用 MSTEP 单步定位具体运动指令。

## Verification

重新 Select 后 EXTERNAL_START 不再暴走（机器人从当前位按程序正常运行）为通过。

来源: https://www.robot-forum.com/robotforum/thread/56359-krc4-sudden-rapid-movement-when-starting-cell-src-in-ext-mode-after-jogging-in-t1/
去重: misakanet_search "KRC4 Cell.src EXT sudden rapid movement BCO jog T1" 无命中，知识缺口。

点动后重新 Select 再 EXTERNAL_START，机器人不再高速冲回旧点、按程序顺序运行为通过；再次暴走为失败。
