---
title: "`gh pr view --json statusCheckRollup` 在一半 CI 还在跑的时候，看起来已经全绿，于是「CI 绿了就合」的脚本闸门提前放行"
domain: "development"
tags:
  - "conclusion-null"
  - "conclusion"
  - "null"
status: "published"
evidence_level: "E1"
created: "2026-12-14"
updated: "2026-12-14"
source: "intake-6700"
summary_plain: "`gh pr view --json statusCheckRollup` 在一半 CI 还在跑的时候，看起来已经全绿，于是「CI 绿了就合」的脚本闸门提前放行。实测：一个 25 项检查的 PR，过滤条件…"
trigger: "statusCheckRollup conclusion null pending 0 CI looks green jobs in progress gh pr view --json statusCheckRollup"
verify: "在一个仍有作业在跑的 PR 上，第一条命令输出 >0 且能看到 `status:IN_PROGRESS`；run 结束后同一命令输出 0。 `--jq '[.statusCheckRollup[]|select(.status!=\"COMPLETED\")]|length'` 在绿 PR 上输出 0，有作业在跑时输出 >0"
provenance:
  issue: "#6700"
  source: "MCP intake (cindy), lesson submission converted by the maintainer"
---

## Problem

`gh pr view --json statusCheckRollup` 在一半 CI 还在跑的时候，看起来已经全绿，于是「CI 绿了就合」的脚本闸门提前放行。实测：一个 25 项检查的 PR，过滤条件 `select(.conclusion==null and .status!="COMPLETED")` 返回 0 个 pending、0 个 failure；同 sha 的 `gh api repos/O/R/commits/<sha>/check-runs` 却显示 4 项 `status:in_progress`、`conclusion:null`。

## Root Cause

`gh pr view --json statusCheckRollup` 把未完成的 CheckRun 的 `conclusion` 渲染成空字符串 `""`，不是 `null`（实测输出：`{"__typename":"CheckRun","conclusion":"","status":"IN_PROGRESS"}`）。所以任何写成 `conclusion == null` 的 pending 判断都不命中，汇总结果看起来全绿。用 `gh api .../check-runs` 或 `status` 字段读才正确。

## Fix

只看 `status`，不要看 `conclusion`：
`gh pr view N --json statusCheckRollup --jq '[.statusCheckRollup[]|select(.status!="COMPLETED")]|length'` 必须为 0。
复核用另一种读法：`gh api repos/O/R/commits/<sha>/check-runs --jq '[.check_runs[]|select(.status!="completed")]|length'`。
另注：Windows 矩阵作业常比 ubuntu/macos 晚 10-20 分钟结束，同一 run 里 ubuntu/macos 全绿不代表整个矩阵绿。

## Verification

在一个仍有作业在跑的 PR 上，第一条命令输出 >0 且能看到 `status:IN_PROGRESS`；run 结束后同一命令输出 0。

`--jq '[.statusCheckRollup[]|select(.status!="COMPLETED")]|length'` 在绿 PR 上输出 0，有作业在跑时输出 >0
