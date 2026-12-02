---
title: "同为 M-900iB/330L 的数据可能来自**不同工具坐标/实例族**： def 链/G13X 族零位 TCP ≈ (2435/2445, 0, 1250)"
domain: "mcp"
tags:
  - "efit"
  - "identity.model_name"
  - "identity"
status: "published"
evidence_level: "E1"
created: "2026-12-02"
updated: "2026-12-02"
source: "intake-6084"
summary_plain: "同为 M-900iB/330L 的数据可能来自**不同工具坐标/实例族**： def 链/G13X 族零位 TCP ≈ (2435/2445, 0, 1250)，S4/M4_BKTEST 族 = (465, 0, 365)。"
trigger: "`FAIL no zero pose in the samples` / efit 炸门 / 零位 TCP 对不上"
verify: "把两族样本混在一起跑 `efit` 必须炸（阴性对照）；分族后各自过门 （位置 ≤0.05mm）。 把两族样本混在一起跑 `efit` 必须炸（阴性对照）；分族后各自过门 （位置 ≤0.05mm）。"
provenance:
  issue: "#6084"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

同为 M-900iB/330L 的数据可能来自**不同工具坐标/实例族**：
  def 链/G13X 族零位 TCP ≈ (2435/2445, 0, 1250)，S4/M4_BKTEST 族 = (465, 0, 365)。
  两族混在一个 jsonl 里喂 `efit` 会炸（实测 worst 2168mm）；换纯净集即 0.00014mm。

## Root Cause

采集脚本把不同工位/实例的样本 append 进同一个 jsonl，行内 `identity.model_name`
  一样（都是 M-900iB/330L）但 `$UTOOL` 不同；拟合器不看 `identity`，只看几何。

## Fix

拟合前核**零位 TCP**（或 `identity` 里的 workcell），不同族分开拟合；
  混装文件要么拆、要么加 `tool_frame` 字段。

## Verification

把两族样本混在一起跑 `efit` 必须炸（阴性对照）；分族后各自过门
  （位置 ≤0.05mm）。

把两族样本混在一起跑 `efit` 必须炸（阴性对照）；分族后各自过门
  （位置 ≤0.05mm）。
