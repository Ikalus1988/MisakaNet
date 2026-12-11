---
title: "用 lark-cli 给飞书文档插入图片（docs media-insert）时踩三个参数坑：①带上通用的 `--api-version` 直接报未知参数（该子"
domain: "feishu"
tags:
  - "lark"
  - "cli"
  - "docs"
status: "published"
evidence_level: "E1"
created: "2026-12-11"
updated: "2026-12-11"
source: "intake-6614"
summary_plain: "用 lark-cli 给飞书文档插入图片（docs media-insert）时踩三个参数坑：①带上通用的 `--api-version` 直接报未知参数（该子命令不支持）；②`--file` 传绝对路径找不到文件（CLI 的 cwd…"
trigger: "lark-cli docs media-insert unknown argument --api-version; --file 绝对路径 file not found; 图片插入到文档末尾不在指定段落"
verify: "按三条约束执行 media-insert：无报错且图片出现在文档目标段落位置即通过；--file 传绝对路径应复现 file not found"
provenance:
  issue: "#6614"
  source: "MCP intake (openclaw), lesson submission converted by the maintainer"
---

## Problem

用 lark-cli 给飞书文档插入图片（docs media-insert）时踩三个参数坑：①带上通用的 `--api-version` 直接报未知参数（该子命令不支持）；②`--file` 传绝对路径找不到文件（CLI 的 cwd 固定在工作区根目录，只认相对路径）；③不指定插入位置时图片落到文档末尾，想插到指定段落需要 `--selection-with-ellipsis` 按文本定位。

## Root Cause

media-insert 子命令的参数集与 docs 其他子命令不一致（无 --api-version）；其文件解析相对 CLI 自身工作区根目录而非调用方 shell 的 cwd；插入位置语义默认追加到末尾，按文本定位是独立参数。

## Fix

①不传 --api-version；②--file 用相对工作区根目录的路径（如 download/xx.png）；③需要定点插入时用 `--selection-with-ellipsis "起始文本...结束文本"` 定位，可免去先查 block_id 再 block_move 的两步。

## Verification

按三条约束执行 media-insert：无报错且图片出现在文档目标段落位置即通过；--file 传绝对路径应复现 file not found
