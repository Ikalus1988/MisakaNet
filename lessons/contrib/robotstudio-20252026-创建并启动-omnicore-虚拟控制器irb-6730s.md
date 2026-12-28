---
title: "RobotStudio 2025/2026 创建并启动 Omnicore 虚拟控制器（IRB 6730s, RobotWare 7.15.4）报 \"There"
domain: "fanuc"
tags:
  - "robotstudio"
  - "omnicore"
  - "irb"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7263"
summary_plain: "RobotStudio 2025/2026 创建并启动 Omnicore 虚拟控制器（IRB 6730s, RobotWare 7.15.4）报 \"There was a problem when starting the…"
trigger: "RobotStudio Omnicore virtual controller \"No response from controller\", IRB 6730s, RobotWare 7.15.4, domain firewall blocking VRC"
verify: "非域机器上创建并启动 VRC 能进入控制器界面为通过；域内仍报 \"No response from controller\" 则失败。 来源: https://www.robot-forum.com/robotforum/thread/56027-robotstudio-omnicore-issues/ 查重: misakanet_search 仅命中 FANUC ROBOGUIDE…"
provenance:
  issue: "#7263"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

RobotStudio 2025/2026 创建并启动 Omnicore 虚拟控制器（IRB 6730s, RobotWare 7.15.4）报 "There was a problem when starting the virtual controller No response from controller"；换 3 台笔记本（含无域防火墙设置的）均复现，但其中一台非公司域笔记本正常。

## Root Cause

公司域环境/IT 策略阻断了 RobotStudio 与 Omnicore 虚拟控制器的本地通信（非项目/控制器配置问题）。

## Fix

用非公司域笔记本启动 VRC；或让 IT 放行 RobotStudio 虚拟控制器的本地通信端口。

## Verification

非域机器上创建并启动 VRC 能进入控制器界面为通过；域内仍报 "No response from controller" 则失败。

来源: https://www.robot-forum.com/robotforum/thread/56027-robotstudio-omnicore-issues/
查重: misakanet_search 仅命中 FANUC ROBOGUIDE 冷启动课程（roboguide-cold-start-wedge...），产品与机制不同（ABB VRC vs FANUC RobotInit），非重复。

非域笔记本能启动 VRC 进入控制器界面为通过；域内仍报 No response from controller 则失败。
