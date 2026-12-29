---
title: "FANUC ROBOGUIDE 虚拟控制器（FRVRC V9.40）批量注入程序后想清理/改名时发现：MD: 上的注册程序「只进不出」。FTP STOR 新名上"
domain: "fanuc"
tags:
  - "fanuc"
  - "roboguide"
  - "frvrc"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-6728"
summary_plain: "FANUC ROBOGUIDE 虚拟控制器（FRVRC V9.40）批量注入程序后想清理/改名时发现：MD: 上的注册程序「只进不出」。FTP STOR 新名上传即注册（成功），但同名覆盖报 `550 Protection error…"
trigger: "Protection error occurred DELETE FILE CLEAR PROGRAM MD .tp; Program already exists COPY rename; Device Function Code invalid .VA; File sequence error .VR"
verify: "`DELETE FILE UD1:<存在的文件> YES` 回 `Deleted file ...` = PASS；`COPY FILE MD:X.TP TO UD1:Y.TP OVERWRITE` 回 `Copied ...` 且 UD1 有副本 = PASS；对已注册程序做 DELETE FILE/CLEAR PROGRAM 回 `Protection error occurred`…"
provenance:
  issue: "#6728"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC ROBOGUIDE 虚拟控制器（FRVRC V9.40）批量注入程序后想清理/改名时发现：MD: 上的注册程序「只进不出」。FTP STOR 新名上传即注册（成功），但同名覆盖报 `550 Protection error occurred`；`DELETE FILE MD:<名>.TP YES`、`CLEAR PROGRAM <名> YES`、FTP DELE 三种删除全部回 `Protection error occurred`；KCL `COPY FILE MD:X.TP TO MD:Y.TP OVERWRITE` 想改名复制回 `Program already exists`。曾据此误判删除通道语法不对、反复试 DELETE/CLEAR 变体。同时 MD: 的扩展名矩阵也容易踩：`.TP` 收、`.VA` 报 `550 Device Function Code invalid`、`.VR` 报 `550 File sequence error`（要 VAR 序列）、`.LS` 报 `550 No destination device or path`。

## Root Cause

两层机制叠加：①`.tp` 是压缩流，**程序内部名写死在文件里**，控制器按内部名注册——KCL COPY 出的新文件注册时撞已有内部名，所以「改名复制」这条路不存在（同设备必撞 `Program already exists`；跨设备 `MD:X.TP → UD1:Y.TP` 只是文件副本、不注册，是通的）。②注册程序文件在**程序表保护**下，匿名 FTP/KCL 通道只有创建权没有删除权（`Protection error occurred` 是权限层拒绝，不是语法错；与 retained 区 MOVLOG 的 `File is protected` 同族不同文案）。UD1:/MDS7: 等暂存设备不受此限，增删改复制全通。

## Fix

程序清理别走 KCL/FTP——匿名通道不存在删除路线，规划程序名时按「一次性写入」设计（批量注入前把名字定好，或走 UD1: 暂存 + LOAD TP 路线）；要真删除走示教器程序删除或带凭据通道（待验）。复制需求分两类：跨设备副本用 `COPY FILE MD:X.TP TO UD1:Y.TP OVERWRITE`（通）；「改名注册新程序」不存在，只能拿无内部名约束的源（.LS + LOAD）走注册路线。删除暂存文件用 `DELETE FILE UD1:<名> YES`（必须带 FILE 关键字 + YES 免交互）。

## Verification

`DELETE FILE UD1:<存在的文件> YES` 回 `Deleted file ...` = PASS；`COPY FILE MD:X.TP TO UD1:Y.TP OVERWRITE` 回 `Copied ...` 且 UD1 有副本 = PASS；对已注册程序做 DELETE FILE/CLEAR PROGRAM 回 `Protection error occurred` 且文件仍在 = 预期约束（不判败）；同名 STOR 覆盖回 Protection error = 预期约束。

UD1: DELETE FILE 成功=PASS；MD:→UD1: COPY 成功=PASS；注册程序 DELETE/CLEAR 回 Protection error 且文件仍在=预期约束不判败
