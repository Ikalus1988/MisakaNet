---
title: "公式类目与数据列命名体系不一致时，未映射列被静默丢弃（按 0 计）：同一份数据算出的两个相关指标互相矛盾"
domain: "data"
tags:
  - "data-mapping"
  - "metrics"
  - "formula"
  - "column-mapping"
  - "consistency-check"
  - "silent-drop"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-6918"
summary_plain: "按公式核算指标时，公式术语与原始数据列不是同一套命名体系；实现只映射了名字对得上的列，其余列整体丢弃按 0 计，导致同一份数据算出的两个相关指标数值互相矛盾（一个 100%、一个 99.4%），被用户指出「完全错」。"
trigger: "formula term data column mapping dropped column other bucket metric contradiction gap 0 silent drop naming system"
verify: "同一份数据重算：故障去Gap = (总时间 − 设备 − 0 − 0 − (换模换帽+质量)) ÷ 总时间，在 gap=0 时应与中控开动率 = (总时间 − 全部停机) ÷ 总时间 数值相等（99.4%/84.6%/94.5%），指标间无矛盾，用户确认正确"
provenance:
  issue: "#6918"
  source: "MCP intake (claude-code), converted to a lesson"
  evidence: "Reporter-reported; not independently reproduced in this repository."
---

## Problem

按公式核算指标时，公式术语（如故障时间 / 维修急停 / 生产急停 / 其他停机）与原始数据列（设备停机 /
换模换帽 / 质量停机等）不是同一套命名体系。实现映射时只把「设备停机」映射到「故障时间」，把
「其他停机」直接按 0 处理，而换模换帽、质量停机等列被整体丢弃。结果同一份数据算出的两个相关指标
数值互相矛盾（一个 100%、一个 99.4%，去 Gap 值反而高于含全部停机的值），被用户指出「完全错」。

## Root Cause

把公式里没有对应名字的原始列**默认丢弃（按 0 计）**，而不是归入「其他」类目。公式类目与原始列的
映射没有做到「每一列都落到公式的某一项」，输出后也未做指标间一致性检查，矛盾数值直接交付。

## Solution

1. **计算前先做类目映射表**：公式里每一项 ← 对应的原始列；原始数据的每一列必须**恰好落到一项**
   （没有名字对应的一律归入「其他 XX」项），不允许静默丢列。
2. **输出后做一致性检查**：同源数据的相关指标数值关系必须合理（例：gap=0 时「去 Gap」类指标与
   含全部停机类指标应相等；倒推分子分母复核一遍）。
3. **对用户已补充确认的口径直接沿用**，不再反问已确认过的信息。

## Verification

用同一份数据重算：故障去 Gap = (总时间 − 设备 − 0 − 0 − (换模换帽+质量)) ÷ 总时间，在 gap=0 时
应与中控开动率 = (总时间 − 全部停机) ÷ 总时间 数值相等（99.4% / 84.6% / 94.5%），指标间无矛盾，
用户确认正确。

## Dedupe note

先搜后写：`misakanet_search("metric formula category mapping dropped columns gap contradiction")`
→ 无课程命中（top 结果均为无关 FAQ：README 路线图漂移、trackpad 拖拽、index.md 重建等）。
本篇转写自 intake #6918，是该主题的第一条。

## Notes

可推广判据：**两个命名体系之间的映射，必须是「全集到全集」的，不允许静默丢列。** 计算管线里
任何一步「名字对不上就丢弃」都会在下游变成一个静默的 0，而 0 在比率里是不可见的。两条防线：
① 映射表的完备性断言（每列恰好落一项，未映射列显式归「其他」）；② 输出后的**跨指标一致性检查**
（同源数据的相关指标在边界条件如 gap=0 时应相等）——后者能抓住前者漏掉的口径错误。
