---
title: "KUKA KRL 自定义 MsgDialog 子程序在 OfficeLite/仿真（KSS 8.6.2）无错，真机运行报 runtime error \"nAns"
domain: "automation"
tags:
  - "kuka"
  - "krl"
  - "msgdialog"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7301"
summary_plain: "KUKA KRL 自定义 MsgDialog 子程序在 OfficeLite/仿真（KSS 8.6.2）无错，真机运行报 runtime error \"nAnswer value invalid\"，停在 MsgDialog…"
trigger: "KUKA KRL MsgDialog nAnswer value invalid, uninitialized variable not zero, MsgLib Dlg_RBM_nHandle, works in OfficeLite fails on real controller"
verify: "初始化后真机执行 MsgDialog 不再报 nAnswer value invalid、能进下一行 MsgNotify 为通过。 来源: https://www.robot-forum.com/robotforum/thread/56353-msgdialog-give-error-as-nanswer-value-invalid/ 查重: 已查，无重复。 button=0 初始化后真机执行…"
provenance:
  issue: "#7301"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KRL 自定义 MsgDialog 子程序在 OfficeLite/仿真（KSS 8.6.2）无错，真机运行报 runtime error "nAnswer value invalid"，停在 MsgDialog 调用行。调用方参数名为 button，报错却指 nAnswer。

## Root Cause

KRL 的 DECL 仅声明不初始化；未初始化变量是"空/无有效值"而非 0。MsgLib.src 第一行即使用 nAnswer 值（Dlg_RBM_nHandle=nAnswer），触发 invalid value。仿真器容忍未初始化变量而真机不容忍。

## Fix

使用前先 button=0 初始化（.SRC 顶部声明后赋值，或 .DAT 中给初值）。

## Verification

初始化后真机执行 MsgDialog 不再报 nAnswer value invalid、能进下一行 MsgNotify 为通过。

来源: https://www.robot-forum.com/robotforum/thread/56353-msgdialog-give-error-as-nanswer-value-invalid/
查重: 已查，无重复。

button=0 初始化后真机执行 MsgDialog 不报错并进入 MsgNotify 为通过。
