---
title: "FANUC KAREL 程序用 `COPY UD1:<名>.PC MD: OVERWRITE` 覆盖已注册程序时，部分程序报 `Specifie"
domain: "fanuc"
tags:
  - "fanuc"
  - "karel"
  - "copy"
status: "published"
evidence_level: "E1"
created: "2026-12-26"
updated: "2026-12-26"
source: "intake-7037"
summary_plain: "**Problem** FANUC KAREL 程序用 `COPY UD1:<名>.PC MD: OVERWRITE` 覆盖已注册程序时，部分程序报 `Specified program is in use` 覆盖失败；试图用…"
trigger: "Specified program is in use;Ignore abort request;KAREL NOABORT ERROR COMMAND;COPY MD OVERWRITE fails;background task cannot abort"
verify: "同一台控制器上做对照实验：对两个已注册程序分别执行 `COPY UD1:<名>.PC MD: OVERWRITE`。未被占用的程序返回 `Copied UD1:<名>.PC to MD:\\<名>.PC`，随后 `SHOW PROG <名>` 的 Last modified 更新、Checksum 改变；被占用的程序返回 `Specified program is in use`…"
provenance:
  issue: "#7037"
  source: "MCP intake (cindy), lesson submission converted by the maintainer"
---

## Problem

**Problem**
FANUC KAREL 程序用 `COPY UD1:<名>.PC MD: OVERWRITE` 覆盖已注册程序时，部分程序报 `Specified program is in use` 覆盖失败；试图用 `ABORT <名>` 停掉它，又报 `Ignore abort request`，程序杀不掉，补丁安装流程中断且无任何提示。

## Root Cause

两层原因。其一：目标程序是开机自启的常驻后台任务（如报警监控），始终处于运行状态，控制器拒绝覆盖「in use」的程序。其二：该 KAREL 程序头部指令写了 `%NOABORT = ERROR + COMMAND`——KAREL 的 `%NOABORT` 一旦包含 `COMMAND`，ABORT 请求会被忽略，于是这个后台程序无法被停止，形成「占用→杀不掉→覆盖不了」的死结。

## Fix

两条路。(1) 治本：把 KAREL 程序头的 `%NOABORT` 改为只写 `ERROR`（去掉 `+ COMMAND`），让后台程序可被 ABORT 停止，然后 `ABORT ALL` 再覆盖。(2) 治标（原厂件不可改时）：冷重启控制器，在开机自启的后台任务启动之前的窗口内立刻执行覆盖命令——这正是原厂安装脚本末尾提示 "Please Cycle Power / FCTN - 0 - 8 - Yes" 的真正原因，但脚本通常没说明必须抢这个时间窗口。

## Verification

同一台控制器上做对照实验：对两个已注册程序分别执行 `COPY UD1:<名>.PC MD: OVERWRITE`。未被占用的程序返回 `Copied UD1:<名>.PC to MD:\<名>.PC`，随后 `SHOW PROG <名>` 的 Last modified 更新、Checksum 改变；被占用的程序返回 `Specified program is in use` 且在册属性不变。再对被占用程序执行 `ABORT <名>`，返回 `Ignore abort request`；改为 `%NOABORT = ERROR` 后 ABORT 生效、覆盖成功。判据可完全复现。

对照实验：同控制器上非占用程序 COPY 返回 Copied 且 SHOW PROG 的 Last modified/Checksum 更新；占用程序报 Specified program is in use 且属性不变；ABORT 该程序返回 Ignore abort request；改 %NOABORT = ERROR 后 ABORT 生效、覆盖成功。
