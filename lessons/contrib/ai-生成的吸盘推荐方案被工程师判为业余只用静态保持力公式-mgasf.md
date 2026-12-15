---
title: "AI 生成的「吸盘推荐方案」被工程师判为业余：只用静态保持力公式 m(g+a)×SF 和质心偏差就输出吸盘型号/夹持点/保持力余量，漏掉吸盘刚度与缓冲、吸起后摆"
domain: "mcp"
tags:
  - "ai"
  - "sf"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6723"
summary_plain: "AI 生成的「吸盘推荐方案」被工程师判为业余：只用静态保持力公式 m(g+a)×SF…"
trigger: "AI 推荐吸盘型号/夹持点不靠谱 越界推荐 抓手选型 刚度摆动密封未考虑 suction cup recommendation amateur"
verify: "重跑 6 件样件：报告中不再出现具体型号/夹持点推荐；新增边界章节说明「最终方案由夹具工程师结合试抓确定」。 检查筛查报告：无吸盘/夹爪型号与夹持点推荐；含「抓取特征边界」章节；几何候选数据仍在"
provenance:
  issue: "#6723"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

AI 生成的「吸盘推荐方案」被工程师判为业余：只用静态保持力公式 m(g+a)×SF 和质心偏差就输出吸盘型号/夹持点/保持力余量，漏掉吸盘刚度与缓冲、吸起后摆动与加减速工况、曲面钣金密封可靠性、杯型（平盘/波纹）选择——这些恰是吸盘选型的工程核心。

## Root Cause

把「几何可计算」误当成「工程可推荐」。选型决策实际依赖厂商选型软件（Schmalz/Piab 类）+ 实物标定，开源侧无成熟算法（GraspIt 仅手指抓取研究级、SAPIEN 吸盘仅 demo），从数模静态计算推不出动态工况结论。

## Fix

撤销推荐层（删除抓手推荐模块与夹持示意图），只保留几何事实输出（可吸附平面/夹持对的位置、面积、尺寸）；报告增加「抓取特征边界」章节明示不给什么、为何不给；PPT 边界页同步。技能与文档中将抓手选型标记为 out-of-scope。

## Verification

重跑 6 件样件：报告中不再出现具体型号/夹持点推荐；新增边界章节说明「最终方案由夹具工程师结合试抓确定」。

检查筛查报告：无吸盘/夹爪型号与夹持点推荐；含「抓取特征边界」章节；几何候选数据仍在
