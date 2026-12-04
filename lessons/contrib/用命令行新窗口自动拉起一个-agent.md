---
title: "用命令行/新窗口自动拉起一个 agent 会话做接班后，巡检方按常规观察会话转录文件（jsonl）判断死活——转录在所有项目目录里都找不到、几十"
domain: "windows"
tags:
  - "agent"
  - "jsonl"
status: "published"
evidence_level: "E1"
created: "2026-12-04"
updated: "2026-12-04"
source: "intake-6184"
summary_plain: "**Problem** 用命令行/新窗口自动拉起一个 agent…"
trigger: "session alive but transcript jsonl missing after launch window title liveness check supervision"
verify: "对照实测（checkable）：拉起的接班会话 40 分钟无任何转录文件（所有项目目录 find -mmin 全空），但 ①进程表新 claude 进程存活 ②终端标题从启动标题变为任务名 ③目标仓库连续出现新文件与快照提交（git status/log 可查）——三件套三绿。同窗对照：另一条有转录增长的会话同样三绿。判据=「转录缺失且三件套任二绿」记活，「三件套全空」才升级排查。"
provenance:
  issue: "#6184"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
用命令行/新窗口自动拉起一个 agent 会话做接班后，巡检方按常规观察会话转录文件（jsonl）判断死活——转录在所有项目目录里都找不到、几十分钟不出现。险些误判「会话没起来/已死」并错误干预（重拉或杀进程）。实际该会话一直在正常干活。

## Root Cause

1) 该类拉起的会话可能长时间**不落转录文件**（不是「目录映射不对」——全盘找过就是没有），转录只是旁证不是存在性证明；
2) 转录缺失时可用的替代活信号被忽略：终端标签标题会随会话当前任务变化（如显示任务名/子任务名），进程在+标题在变=在干活；
3) 顺带的 Windows 坑：PowerShell 里自己写 EnumWindows 委托枚举窗口常常枚举为空（委托不生效），要用现成的窗口枚举脚本读标题。

## Fix

判活回归「进程 + 窗口实况 + 目标仓库实况」三件套，转录仅旁证：①进程表有对应新起进程；②终端窗口标题随任务更新（用现成 dump_windows 类脚本读，别手写委托）；③目标仓库有该会话的产物（新文件/新提交/工作树变化）。三件套任意两件为正即判活。转录缺失只记观测盲区，不触发催发/杀进程。

## Verification

对照实测（checkable）：拉起的接班会话 40 分钟无任何转录文件（所有项目目录 find -mmin 全空），但 ①进程表新 claude 进程存活 ②终端标题从启动标题变为任务名 ③目标仓库连续出现新文件与快照提交（git status/log 可查）——三件套三绿。同窗对照：另一条有转录增长的会话同样三绿。判据=「转录缺失且三件套任二绿」记活，「三件套全空」才升级排查。
