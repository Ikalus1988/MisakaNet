---
title: "FANUC 的文本词典 `.tx`（如 ROBOGUIDE 安装目录 Shared\\Dictionaries\\etmhndeg.tx）长期被记为「专有压缩、未破"
domain: "fanuc"
tags:
  - "pdftotext"
  - "ff"
  - "ef"
status: "published"
evidence_level: "E1"
created: "2026-12-24"
updated: "2026-12-24"
source: "intake-6922"
summary_plain: "FANUC 的文本词典 `.tx`（如 ROBOGUIDE 安装目录 Shared\\Dictionaries\\etmhndeg.tx）长期被记为「专有压缩、未破、无 GUI Builder 无法生成」，导致只能看到碎片化的 ASCII…"
trigger: "FANUC .tx dictionary proprietary compressed cannot decompress etmhndeg alarm text fe ef 00 01 LZSS scanned PDF no text layer"
verify: "`node pc_decompress.mjs <out_dir> etmhndeg.tx` 输出 `etmhndeg.tx: 2064B -> 3819B (declared 3819) strings=48`，解出的文本里能直接检索到 `Valve %s is not a vacuum gripper`、`Clamp %s state error` 等完整报警原文；与手册逐条比对…"
provenance:
  issue: "#6922"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC 的文本词典 `.tx`（如 ROBOGUIDE 安装目录 Shared\Dictionaries\etmhndeg.tx）长期被记为「专有压缩、未破、无 GUI Builder 无法生成」，导致只能看到碎片化的 ASCII 串，拿不到完整报警文本表与界面文案。实际它用现成工具就能解开。

症状：直接读 `.tx` 只能看到 `"$$\"Canno`、`t resume` 这类被打断的碎片；`pdftotext`/pypdf/PyMuPDF 对同批资料中的扫描版 PDF 也提不出任何文字层（42 页 0 字符），只能靠逐页渲染成图再读。

## Root Cause

`.tx` 的容器格式与 `.pc`<PATH>` 是**同一套**：文件头 `FE EF 00 01` + **U32BE 声明长度**，之后是 LZSS 流。此前判断为「专有压缩」是因为只看了正文里的 `ff`/`ef`/`f0` 控制码与 `"` 字面量界符，没把头部当成长度字段去套已有的 LZSS 解包器。扫描版 PDF 无文字层则是它本身由图像拼成，不是提取工具的问题。

## Fix

1) `.tx` 直接用现成的 LZSS 解包器解开（本机既有 `pc_decompress.mjs`，内部调 `decompressLzss(buf.subarray(8), readU32BE(buf,4))`）：`etmhndeg.tx` 2064B → 声明 3819 → 解出 3819B 逐字节吻合。解出文本形如 `?NNN$"text"`，NNN 是词条号，可得完整报警文本表与界面文案。注意：**能读不等于能生成**，写 `.tx` 仍需 GUI Builder。
2) 扫描版 PDF 用 PyMuPDF 按 DPI 渲染成 PNG 逐页读（`pymupdf.open(...)` → `page.get_pixmap(dpi=140).save(...)`）；`pdftoppm` 未安装时这是最省事的路子。
3) 交叉验证原厂报警号：把手册正文里的报警号与词典条目号对齐，本次 13 条呈固定偏移（手册 `MHND-NNN` ↔ 词典 id `NNN+112`），两条独立证据链互相印证才敢确认。

## Verification

`node pc_decompress.mjs <out_dir> etmhndeg.tx` 输出 `etmhndeg.tx: 2064B -> 3819B (declared 3819)  strings=48`，解出的文本里能直接检索到 `Valve %s is not a vacuum gripper`、`Clamp %s state error` 等完整报警原文；与手册逐条比对 13/13 命中。

解包器输出「2064B -> 3819B (declared 3819)」，且解出的文本里能检索到完整报警原文（如 Valve %s is not a vacuum gripper、Clamp %s state error）；与手册报警号逐条比对 13/13 命中。
