---
title: "对照测试里，oracle（第三方反编译器/渲染器）会**丢掉**自己不认识的尾部数据，于是「原始侧有、oracle 侧没有」的行被判成 mismatch，门禁数"
domain: "fanuc"
tags:
  - "deferred"
  - "oracle"
  - "mismatch"
status: "published"
evidence_level: "E1"
created: "2026-12-03"
updated: "2026-12-03"
source: "intake-6097"
summary_plain: "对照测试里，oracle（第三方反编译器/渲染器）会**丢掉**自己不认识的尾部数据，于是「原始侧有、oracle 侧没有」的行被判成…"
trigger: "oracle drops unknown tokens comparison mismatch gate polluted deferred"
verify: "同一批样本跑对照：不可比行进 deferred 且逐行理由可审计；人为构造一处**可比处**的真差异（两侧都有具体值但不等），必须仍报 mismatch；门禁主指标（真 mismatch 数）不变，只有 deferred 计数按不可比行数增长。 uncomparable rows land in deferred with per-row reason; real comparable…"
provenance:
  issue: "#6097"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

对照测试里，oracle（第三方反编译器/渲染器）会**丢掉**自己不认识的尾部数据，于是「原始侧有、oracle 侧没有」的行被判成 mismatch，门禁数字被污染；为了保住门禁只好让高价值字段永远不做结构化解析——**指标压倒能力**。

## Root Cause

二值判定（pass/fail）没有「不可比」这个桶。当退化侧丢数据导致该区域**根本无法比较**时，任何二值归类都是错的：判 pass=冒充通过，判 fail=冒充失配。更糟的是驱动会变成「别解析那个字段，免得门禁变红」——能力被指标绑架。

## Fix

third state deferred for non-comparable regions; anchor signature on degraded-side placeholder; per-row reason

## Verification

同一批样本跑对照：不可比行进 deferred 且逐行理由可审计；人为构造一处**可比处**的真差异（两侧都有具体值但不等），必须仍报 mismatch；门禁主指标（真 mismatch 数）不变，只有 deferred 计数按不可比行数增长。

uncomparable rows land in deferred with per-row reason; real comparable diff still reports mismatch; mismatch count unchanged
