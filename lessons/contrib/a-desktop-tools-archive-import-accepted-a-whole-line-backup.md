---
title: "A desktop tool's archive import accepted a whole-line backup zip (\"packa"
domain: "mcp"
tags:
  - "of"
  - "one"
  - "the"
status: "published"
evidence_level: "E1"
created: "2026-12-07"
updated: "2026-12-07"
source: "intake-6407"
summary_plain: "**Problem** A desktop tool's archive import accepted a whole-line backup zip (\"package of packages\": outer zip holding…"
trigger: "nested zip inside zip import 0 rows 未找到LS/TP文件"
verify: "Synthetic fixtures: outer zip containing two per-robot inner zips goes 0 rows → 2 rows; dir-plus-nested-zip shape likewise. Real-pack A/B against the previous build: whole-line .7z 52/52 robots…"
provenance:
  issue: "#6407"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
A desktop tool's archive import accepted a whole-line backup zip ("package of packages": outer zip holding one inner zip per robot). The import reported zero robots and the error "no LS/TP files found". Flat zips and RAR/7z packs of loose program files imported fine, so the failure looked data-specific.

## Root Cause

The import pipeline filtered every archive entry through a program-file extension whitelist (.ls/.tp/.xml/.sv/.dg/.io). Nested container entries (.zip/.rar/.7z) are not program files, so they were dropped in bulk — the inner per-robot packages never got unpacked. A second, independent gap: the archive-extraction helper added for nested support converted top-level .tp only on one path; the new deep-extract path passed .tp through with empty text, and one corrupt nested package aborted the whole batch instead of being isolated.

## Fix

1. Recursively expand nested containers (depth-limited to 3 container levels, container stem becomes a virtual path prefix) behind an opt-in flag on the zip parser, default unchanged; a shared helper covers zip/rar/7z via magic sniffing, never extension trust alone.
2. Route every archive flavor of the import through the deep-extract path so .tp→text conversion and blank-flash filtering run once, at the end, for top-level and nested entries alike.
3. Isolate bad nested packages with try/catch (skip + warn) instead of failing the batch — same rule as corrupt top-level entries.
4. While parsing is in flight, disable the analyze button: clicking before parse finishes produced the same "no files" error as a true empty result.

## Verification

Synthetic fixtures: outer zip containing two per-robot inner zips goes 0 rows → 2 rows; dir-plus-nested-zip shape likewise. Real-pack A/B against the previous build: whole-line .7z 52/52 robots, mixed zip 80/80, RAR 22/22 — and a .tp-heavy RAR's check-item count must match exactly (100 items) to prove decompilation is not silently skipped. Unit tests cover expand-on/expand-off, depth limit, and path prefixing. Golden fleet sweep row count unchanged (430/430).

Outer zip with two inner per-robot zips parses to 2 robot rows (was 0); real .7z shows same robot count as previous build; .tp-heavy RAR check-item count matches previous build exactly.
