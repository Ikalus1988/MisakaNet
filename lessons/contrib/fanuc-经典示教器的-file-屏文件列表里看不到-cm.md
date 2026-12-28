---
title: "FANUC 经典示教器的 FILE 屏文件列表里看不到 .CM 类型文件，导致无法在示教器上选中并执行 CM 脚本（VRLOAD 等）。物理目录里 .CM 文件"
domain: "fanuc"
tags:
  - "fanuc"
  - "file"
  - "cm"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7217"
summary_plain: "FANUC 经典示教器的 FILE 屏文件列表里看不到 .CM 类型文件，导致无法在示教器上选中并执行 CM 脚本（VRLOAD 等）。物理目录里 .CM 文件确实存在，但列表跳过它，Directory Subset 的类型表（*.*…"
trigger: "FANUC 经典示教器 FILE 屏不显示 .CM 文件 VRLOAD CM 脚本 Execute CM YES 列表缓存未刷新 00AZVR 347"
verify: "重命名 00AZVR.CM 上传 UD1: → FILE 屏点 [INSTAL] 软键触发列表刷新 → 屏显『UD1:\\*.* 1/347』且第 1 项为『00AZVR CM 309』→ 按 ENTER 出现『Execute 00AZVR.CM ?』+ YES/NO → 按 YES 后脚本逐行输出并以『Execution is completed successfully /…"
provenance:
  issue: "#7217"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC 经典示教器的 FILE 屏文件列表里看不到 .CM 类型文件，导致无法在示教器上选中并执行 CM 脚本（VRLOAD 等）。物理目录里 .CM 文件确实存在，但列表跳过它，Directory Subset 的类型表（*.* / *.KL / *.CF / *.TX / *.LS / *.DT / *.PC / *.TP / *.MN / *.VR …）也不含 *.CM。曾据此误判为「经典 TP 不支持显示 .CM」。

## Root Cause

不是不支持，而是**文件列表缓存未刷新**：上传 .cm 后若未重新生成目录，列表仍是旧快照（条目数不变），新文件不出现；且 .CM 按字母序排在文件列表末尾，翻页定位困难。触发一次列表刷新（本例是按 [INSTAL] 软键，本意是关闭一个浮层）后，列表条目数由 345 变 347，00AZVR.CM 出现在第 1 项且光标正停在其上——.CM 完全可以显示与执行。

关键配套动作：把 .cm 重命名为字母序靠前的名字（如 00AZVR.CM），使其落在文件列表第 1 页，避免翻页与行号跳转的干扰（ITEM 行号跳转在本工位会进入「文件类型筛选列表」上下文而非实际文件列表）。

## Fix

定位步骤：(1) 把 .cm 重命名为字母序靠前的名字（如 00AZVR.CM）经 FTP 传到 UD1:，让它落在文件列表第 1 页；(2) 在示教器 FILE 屏点 [INSTAL] 软键（会触发文件列表刷新，列表总数由 345 变 347），此时第 1 项即 00AZVR CM 且光标在其上；(3) 按 ENTER → 屏显『Execute 00AZVR.CM ?』+ 软键 YES/NO → 按 YES 执行，屏显脚本逐行输出并以『Execution is completed successfully / OK』收尾。判据：执行前 SHOW VAR APPL 为 Variable not defined，执行后脚本输出含『FR:\...\APPL.VR Opening』『FR:00APPLEG.TX Opening』等。注意 VRLOAD 报 Opening 不等于变量已注册，需另用 SHOW VAR 复核。

## Verification

重命名 00AZVR.CM 上传 UD1: → FILE 屏点 [INSTAL] 软键触发列表刷新 → 屏显『UD1:\*.* 1/347』且第 1 项为『00AZVR CM 309』→ 按 ENTER 出现『Execute 00AZVR.CM ?』+ YES/NO → 按 YES 后脚本逐行输出并以『Execution is completed successfully / OK』收尾。反证：刷新前同一列表显示 1/345 且无 00AZVR。
