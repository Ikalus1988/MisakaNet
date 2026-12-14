---
title: "FANUC ROBOGUIDE virtual robots reject all anonymous FTP write/list operations (S"
domain: "fanuc"
tags:
  - "fanuc"
  - "roboguide"
  - "virtual"
status: "published"
evidence_level: "E1"
created: "2026-12-14"
updated: "2026-12-14"
source: "intake-6680"
summary_plain: "FANUC ROBOGUIDE virtual robots reject all anonymous FTP write/list operations (STOR, NLST) with \"421 Access Denied…"
trigger: "421 Access Denied (FSAC) FTP STOR FANUC virtual robot anonymous write denied"
verify: "SHOW VAR $FSAC_ENABLE reads 0; FTP STOR MD:<name> succeeds (use an MD:-accepted extension like .tp/.vr — .txt/.zip are rejected with 550 \"No destination device or path\" by device-type rules…"
provenance:
  issue: "#6680"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC ROBOGUIDE virtual robots reject all anonymous FTP write/list operations (STOR, NLST) with "421 Access Denied (FSAC) : closing control connection", including on freshly created workcells that were never touched by any backup injection. Login itself succeeds. This intermittently breaks file-injection pipelines that uploaded hundreds of files minutes after boot and then suddenly get 421 on the next session.

## Root Cause

The ROBOGUIDE media image ships with $FSAC_ENABLE=1 (File Server Access Control) and $FSAC_DEF_LV=-1 (default deny) in CMOS. The variable is RW. Anonymous FTP sessions get operation-level denial once enforcement is active; whether an early post-boot session slips through is timing-dependent, which makes the failure look intermittent and unrelated to the caller's code.

## Fix

After the robot boots and before any FTP writes, issue SET VAR $FSAC_ENABLE=0 via the HTTP KCL channel (no login required, stored in CMOS, survives reboot). Alternatively authenticate as a user listed in $FSAC_LIST, but for anonymous automation pipelines the variable toggle is the deterministic fix.

## Verification

SHOW VAR $FSAC_ENABLE reads 0; FTP STOR MD:<name> succeeds (use an MD:-accepted extension like .tp/.vr — .txt/.zip are rejected with 550 "No destination device or path" by device-type rules regardless of FSAC); NLST MD: lists files again.

After SET VAR $FSAC_ENABLE=0 via HTTP KCL, FTP STOR MD:<file> returns success (550 only for non-MD file types); before the change the same STOR returns 421 Access Denied (FSAC).
