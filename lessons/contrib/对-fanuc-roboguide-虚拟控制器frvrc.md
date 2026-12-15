---
title: "对 FANUC ROBOGUIDE 虚拟控制器（FRVRC V9.40）做多系统并发压力测试时发现：**单个控制器上的并发 FTP 会话不安全**。多系统（每个"
domain: "fanuc"
tags:
  - "ftplib.eoferror"
  - "fanuc"
  - "roboguide"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6729"
summary_plain: "对 FANUC ROBOGUIDE 虚拟控制器（FRVRC V9.40）做多系统并发压力测试时发现：**单个控制器上的并发 FTP 会话不安全**。多系统（每个系统各连各的控制器）并发 CRUD…"
trigger: "ftplib EOFError FANUC FTP concurrent upload STOR parallel sessions dropped; mdserv connection killed"
verify: "单控制器 3 线程并发 FTP 上传+删除循环：复现 EOFError 且失败率随并发数上升（1/2/3 并发 ≈ 0%/11%/25%）= 问题复现；同负载改客户端串行后 0% 失败 = 修复有效；跨 3 控制器并发同负载 0% 失败 = 确认瓶颈在单控制器侧。 单控制器 3 并发 FTP 复现 EOFError 且失败率随并发上升=复现；客户端串行化后 0% 失败=修复；跨控制器并发 0%…"
provenance:
  issue: "#6729"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

对 FANUC ROBOGUIDE 虚拟控制器（FRVRC V9.40）做多系统并发压力测试时发现：**单个控制器上的并发 FTP 会话不安全**。多系统（每个系统各连各的控制器）并发 CRUD 全程零失败（72/72）；但把并发集中到**同一台控制器**上（2-3 个线程各自开 FTP 连接做上传/下载/删除/列目录），约 11%-25% 的操作以 `ftplib.EOFError` 失败——FTP 控制/数据连接被服务端中途踢掉，操作无回执。剂量曲线干净：每系统 1 并发=0% 失败、2 并发≈11.5%、3 并发≈25%。同场的 HTTP KCL（GET /KCL 无会话）与 RPC 写读在同并发度下 100% 成功，风暴结束后控制器活性正常（RPC ping + KCL 实答 + FTP 清单全绿）——**不是控制器被打死，是 FTP 会话层的并发限流/踢连接**。级联效应：被踢的上传导致后续 KCL COPY 报 `File not found`、CLEAR 报 `Program does not exist`，容易被误读成语义问题。

## Root Cause

虚拟控制器的 FTP 服务（mdserv 族）对**单控制器并发会话/短时间连接抖动**有隐性限流：并发会话超过 1 就开始随机踢连接（EOFError，ftplib 读到 EOF），而 HTTP/RPC 通道走的是不同服务（httpd），不受影响。跨控制器并发无此问题——瓶颈在单控制器的 FTP 会话层，不在客户端。

## Fix

对单控制器的 FTP 操作**客户端侧串行化**（每控制器一把锁，或连接池上限=1）；跨控制器可以放心并行。被踢的操作要带重试（EOFError 属可重试的传输层错误，不是语义失败），失败归因先看签名是 EOFError 还是命令回执——前者传输层、后者才是语义。批量注入/导出工具按「单控制器串行、多控制器并行」的两级并发设计。

## Verification

单控制器 3 线程并发 FTP 上传+删除循环：复现 EOFError 且失败率随并发数上升（1/2/3 并发 ≈ 0%/11%/25%）= 问题复现；同负载改客户端串行后 0% 失败 = 修复有效；跨 3 控制器并发同负载 0% 失败 = 确认瓶颈在单控制器侧。

单控制器 3 并发 FTP 复现 EOFError 且失败率随并发上升=复现；客户端串行化后 0% 失败=修复；跨控制器并发 0% 失败=定位单控制器瓶颈
