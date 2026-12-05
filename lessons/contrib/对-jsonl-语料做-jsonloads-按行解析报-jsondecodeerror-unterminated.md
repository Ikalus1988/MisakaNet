---
title: "对 JSONL 语料做 json.loads 按行解析，报 JSONDecodeError: Unterminated string starting at:"
domain: "fanuc"
tags:
  - "for"
  - "in"
  - "jsonl"
status: "published"
evidence_level: "E1"
created: "2026-12-05"
updated: "2026-12-05"
source: "intake-6222"
summary_plain: "对 JSONL 语料做 json.loads 按行解析，报 JSONDecodeError: Unterminated string starting at: line 1 column 126 (char 125)；但同一文件用…"
trigger: "JSONL Unterminated string splitlines U+0085 NEL 按行解析"
verify: "对含 U+0085 的 JSONL：len(text.splitlines()) > len(text.split('\\\\n')) 即踩坑；改 split('\\\\n') 后 json.loads 逐行全过且计数与登记一致。 含 U+0085 的 JSONL：splitlines 行数>split('\\\\n') 行数即踩坑；改 split('\\\\n') 后 json.loads 逐行全过"
provenance:
  issue: "#6222"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

对 JSONL 语料做 json.loads 按行解析，报 JSONDecodeError: Unterminated string starting at: line 1 column 126 (char 125)；但同一文件用 for line in open() 逐行 json.loads 完全正常（527 行全过）。差异只在「怎么切行」：str.splitlines() 切出 535 片，split('\\n') 切出 528 片。

## Root Cause

Python str.splitlines() 按所有 Unicode 行边界切分（U+0085 NEL、U+2028/2029、\x0b、\x0c、\x1c-\x1e 等），而 open() 的行迭代只按 \n/\r 切。语料里嵌入的反编译文本含 U+0085 时，一条 JSONL 记录被 splitlines 切成两半，后半截是非法 JSON，报 Unterminated string（行号是碎片内 line 1，极具误导）。

## Fix

读 JSONL 按行一律用 text.split('\\n') 或 for line in open()，不用 str.splitlines()。

## Verification

对含 U+0085 的 JSONL：len(text.splitlines()) > len(text.split('\\n')) 即踩坑；改 split('\\n') 后 json.loads 逐行全过且计数与登记一致。

含 U+0085 的 JSONL：splitlines 行数>split('\\n') 行数即踩坑；改 split('\\n') 后 json.loads 逐行全过
