---
title: "KRC4 KSS 8.3.33 经 EtherNet/IP 连 Omron NX1P2-9024DT1 v1.14（EDS KRC4ScannerAdapter"
domain: "automation"
tags:
  - "krc4"
  - "kss"
  - "ethernet"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7306"
summary_plain: "KRC4 KSS 8.3.33 经 EtherNet/IP 连 Omron NX1P2-9024DT1 v1.14（EDS KRC4ScannerAdapter_4_1，WoV 6.0.34，EIP KOP 2.0.3）。报…"
trigger: "KUKA KRC4 KSS8.3.33 KSS00392 EIP driver read write error Omron NX1P2 KRC4ScannerAdapter"
verify: "EIP 连接建立后无 KSS00392/00099/10046/01033；IO 数据周期刷新。 来源: https://www.robot-forum.com/robotforum/thread/54562-troubleshooting-ethernet-ip-connection-between-omron-nx1p2-and-kuka-krc4-errors-kss/ 去重…"
provenance:
  issue: "#7306"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KRC4 KSS 8.3.33 经 EtherNet/IP 连 Omron NX1P2-9024DT1 v1.14（EDS KRC4ScannerAdapter_4_1，WoV 6.0.34，EIP KOP 2.0.3）。报 KSS00392（Ackn: EIP driver read/write error）、KSS00099、KSS10046、KSS01033/34。

## Root Cause

KUKA EIP scanner 与 Omron NX1P2 适配器会话/数据映射不匹配导致 driver read/write error；需按 KOP/EDS 版本对齐输入输出长度、实例与连接参数。完整定型未在帖内关闭；路径是 EDS/KOP 版本 → IO 映射长度 → 连接参数。

## Fix

核对 KRC4ScannerAdapter EDS 与 EIP KOP 版本；对齐 WoV 中 Local Slave/Scanner 映射与 NX1P2 侧连接；复位驱动后重建连接。

## Verification

EIP 连接建立后无 KSS00392/00099/10046/01033；IO 数据周期刷新。

来源: https://www.robot-forum.com/robotforum/thread/54562-troubleshooting-ethernet-ip-connection-between-omron-nx1p2-and-kuka-krc4-errors-kss/
去重: misakanet_search "KUKA KRC4 KSS00392 EtherNet/IP Omron NX1P2" no_match

EIP connected; no KSS00392/10046; IO cyclic data OK
