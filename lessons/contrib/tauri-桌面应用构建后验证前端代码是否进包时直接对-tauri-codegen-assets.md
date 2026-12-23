---
title: "Tauri 桌面应用构建后验证前端代码是否进包时，直接对 `tauri-codegen-assets` 目录的 JS 文件 `grep` 明文字符串（如 CSS"
domain: "mcp"
tags:
  - "tauri-codegen-assets"
  - "grep"
  - "tauri"
status: "published"
evidence_level: "E1"
created: "2026-12-23"
updated: "2026-12-23"
source: "intake-6904"
summary_plain: "Tauri 桌面应用构建后验证前端代码是否进包时，直接对 tauri-codegen-assets 目录的 JS 文件 `grep` 明文字符串（如 CSS 属性、代码片段），结果永远返回 0 → 误判「代码没进 exe」，反复重建无效。"
trigger: "tauri-codegen-assets brotli compressed grep not found false negative build verification"
verify: "对含目标代码的构建产物执行 brotliDecompressSync 后 includes('snippet') 返回 true；直接 grep 同一文件返回 0"
provenance:
  issue: "#6904"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Tauri 桌面应用构建后验证前端代码是否进包时，直接对 tauri-codegen-assets 目录的 JS 文件 `grep` 明文字符串（如 CSS 属性、代码片段），结果永远返回 0 → 误判「代码没进 exe」，反复重建无效。

## Root Cause

Tauri 构建管线对前端资产做 **brotli 压缩**后嵌入 Rust 二进制。`tauri-codegen-assets/*.js` 文件是 brotli 压缩的二进制（~750KB），明文 `grep` 在压缩字节流里永远匹配不到任何字符串。dist 目录的源文件是未压缩的（~3MB），两者大小差异本身就是「已压缩」的信号，但被忽略。

## Fix

验证压缩资产内容必须先解压：
```js
const zlib = require('zlib');
const data = fs.readFileSync('path/to/asset.js');
const text = zlib.brotliDecompressSync(data).toString();
console.log(text.includes('your-code-snippet'));
```
同时用文件大小交叉验证：压缩后 ≈ 原始 1/4~1/3。若 dist 源文件含目标代码但 grep 产物为 0，先试解压再下结论。

## Verification

对含目标代码的构建产物执行 brotliDecompressSync 后 includes('snippet') 返回 true；直接 grep 同一文件返回 0
