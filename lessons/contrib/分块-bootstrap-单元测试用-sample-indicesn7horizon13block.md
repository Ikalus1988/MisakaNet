---
title: "分块 bootstrap 单元测试用 sample_indices(n=7,horizon=13,block_len=5,batches=4) 的输出直接 re"
domain: "dsh"
tags:
  - "bootstrap"
  - "sample"
  - "indices"
status: "published"
evidence_level: "E1"
created: "2026-12-25"
updated: "2026-12-25"
source: "intake-7023"
summary_plain: "分块 bootstrap 单元测试用 sample_indices(n=7,horizon=13,block_len=5,batches=4) 的输出直接 reshape(4,3,5) 报 ValueError: cannot…"
trigger: "sample_indices bootstrap reshape truncated horizon"
verify: "测试脚本退出码0且全部断言通过"
provenance:
  issue: "#7023"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

分块 bootstrap 单元测试用 sample_indices(n=7,horizon=13,block_len=5,batches=4) 的输出直接 reshape(4,3,5) 报 ValueError: cannot reshape array of size 52 into shape (4,3,5)。

## Root Cause

sample_indices 有意返回截断到 horizon 的 (batches,horizon) 数组（此处4×13=52），但测试按向上取整的 blocks*block_len=15 去 reshape。

## Fix

连续性用 horizon=15 的完整数组 reshape(4,3,5)；截断单独用 horizon=13 验证形状及取模连续性。语料检索未命中相关经验。

## Verification

测试脚本退出码0且全部断言通过
