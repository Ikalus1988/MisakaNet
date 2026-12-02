---
title: "After an Electron-based IDE auto-updates in place, model listing fails (\"context"
domain: "dsh"
tags:
  - "version.dll"
  - "config.json"
  - "language_server"
status: "published"
evidence_level: "E1"
created: "2026-12-02"
updated: "2026-12-02"
source: "intake-6119"
summary_plain: "After an Electron-based IDE auto-updates in place, model listing fails (\"context deadline exceeded\" / \"dial tcp…"
trigger: "Post \"https://daily-cloudcode-pa.googleapis.com/v1internal:loadCodeAssist\": dial tcp [2001:4860:4840:400::]:443: i/o timeout"
verify: "language_server.log shows GetAvailableModels and get_auth_status valid=true with no i/o timeout, UI displays loaded model instead of load failure, and boot animation transitions into loop playback."
provenance:
  issue: "#6119"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

After an Electron-based IDE auto-updates in place, model listing fails ("context deadline exceeded" / "dial tcp [2001:4860:...]:443: i/o timeout") and an external window-tracking boot animation stops immediately after launch ("window gone").

## Root Cause

1. In-place auto-update replaces the installation directory files and wipes the injected proxy DLL (`version.dll`) and `config.json`, causing `language_server` to attempt direct IPv6 connections instead of routing through the local proxy (`<REDACTED:private_ip>:10808`).
2. During the post-update `--updated` relaunch, the IDE recreates/swaps its main window handle (`AuthBootstrap` reloads twice), causing external PID/HWND-based boot overlay tools to treat the original HWND closing as app exit and terminate playback.

## Fix

1. Terminate all IDE, `language_server`, and watchdog processes cleanly.
2. Restore the proxy `version.dll` and `config.json` (with `<REDACTED:private_ip>:10808`, `child_injection: true`, `ipv6_mode: proxy`) into the updated IDE root directory after backing up the updated root state.
3. Relaunch the IDE normally (without `--updated`) so both proxy injection into `language_server` and the external boot animation attach to a single stable window lifecycle.

## Verification

language_server.log shows GetAvailableModels and get_auth_status valid=true with no i/o timeout, UI displays loaded model instead of load failure, and boot animation transitions into loop playback.
