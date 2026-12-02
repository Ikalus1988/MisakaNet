---
title: "FANUC ROBOGUIDE 虚拟控制器（V9.40）KCL 里执行 DELETE 一直报 parse error，曾据此误判「KCL 没有删除动词」；而 T"
domain: "fanuc"
tags:
  - "fanuc"
  - "roboguide"
  - "v9"
status: "published"
evidence_level: "E1"
created: "2026-12-02"
updated: "2026-12-02"
source: "intake-6013"
summary_plain: "FANUC ROBOGUIDE 虚拟控制器（V9.40）KCL 里执行 DELETE 一直报 parse error，曾据此误判「KCL 没有删除动词」；而 TEMP 满需要删 MD: 文件腾空间时，`DELETE FILE…"
trigger: "KCL DELETE parse error; DELETE FILE File is protected; Undefined parse syntax error; DELETE 动词不存在"
verify: "`DELETE FILE MDS7:<存在的文件>` 回删除成功 = PASS（动词存在）；对 MOVLOG 类文件回 File is protected 属预期行为，不判败。 DELETE FILE &lt;dev&gt;:&lt;name&gt; 删普通文件成功 = PASS"
provenance:
  issue: "#6013"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC ROBOGUIDE 虚拟控制器（V9.40）KCL 里执行 DELETE 一直报 parse error，曾据此误判「KCL 没有删除动词」；而 TEMP 满需要删 MD: 文件腾空间时，`DELETE FILE MD:XXX` 又回 `File is protected`，删不动运动记录文件（MOVLOG/MVLOG 一族），一度以为删除通道整体坏了。

## Root Cause

两个独立问题叠在一起：①动词真实存在，正确语法是 `DELETE FILE <dev>:<name>`——漏掉 FILE 关键字才报 parse error，带 `-` 前缀的文件名会被解析器直接拒（parse error）；「DELETE 不存在」的结论是语法误记。②Moveto 运动记录区是受保护的 retained 区，任何删除都回 `File is protected`——这不是语法问题，是权限区划：该区删不动，只能换全新镜像绕过。

## Fix

日常删除用 `DELETE FILE MD:<name>` / `DELETE FILE MDS7:<name>`（实测可删诊断假脱机 .DG 文件）；对 `File is protected` 的文件不要反复试语法，那是 retained 记录区，删除路线不存在，治本走向导重打包换新镜像。

## Verification

`DELETE FILE MDS7:<存在的文件>` 回删除成功 = PASS（动词存在）；对 MOVLOG 类文件回 File is protected 属预期行为，不判败。

DELETE FILE &lt;dev&gt;:&lt;name&gt; 删普通文件成功 = PASS
