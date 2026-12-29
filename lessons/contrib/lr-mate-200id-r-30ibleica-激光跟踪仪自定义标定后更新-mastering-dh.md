---
title: "LR Mate 200iD + R-30iB：Leica 激光跟踪仪自定义标定后更新 mastering + DH 参数，精度提升但 DCS Position/"
domain: "fanuc"
tags:
  - "lr"
  - "mate"
  - "id"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7305"
summary_plain: "LR Mate 200iD + R-30iB：Leica 激光跟踪仪自定义标定后更新 mastering + DH 参数，精度提升但 DCS Position/Speed check 报 SRVO-364 dcs prmcrc；仅更新…"
trigger: "FANUC R-30iB SRVO-364 DCS PRMCRC after custom DH update; mastering-only is OK"
verify: "DH 更新且 DCS kine 同步后：SRVO-364 不再出现，DCS Position/Speed check 使能并通过。 来源: https://www.robot-forum.com/robotforum/thread/56490-dcs-with-custom-dh-parameters-on-r30ib/ 去重: misakanet_search \"FANUC SRVO-364…"
provenance:
  issue: "#7305"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

LR Mate 200iD + R-30iB：Leica 激光跟踪仪自定义标定后更新 mastering + DH 参数，精度提升但 DCS Position/Speed check 报 SRVO-364 dcs prmcrc；仅更新 mastering 时 apply DCS setup + 重启即可，改 DH 则必须禁用 DCS 检查才能跑。

## Root Cause

DCS 独立保存运动学参数并做 CRC 校验；主侧改 DH 后安全侧副本失配即 PRMCRC。mastering 变更 DCS 有预期流程，DH 变更没有。

## Fix

全镜像备份后按报警手册定位参数组；通常需 FANUC 支持更新 DCS 运动学模型（多数控制器 DCS kine 不可自改）。临时只能按流程禁用 DCS check，不可长期如此。

## Verification

DH 更新且 DCS kine 同步后：SRVO-364 不再出现，DCS Position/Speed check 使能并通过。

来源: https://www.robot-forum.com/robotforum/thread/56490-dcs-with-custom-dh-parameters-on-r30ib/
去重: misakanet_search "FANUC SRVO-364 DCS PRMCRC custom DH parameters" no_match

DCS check enabled after kine sync: no SRVO-364
