---
title: "A robot-boot watchdog that waits for services.txt to be rewritten reports a fals"
domain: "mcp"
tags:
  - "robot"
  - "boot"
  - "watchdog"
status: "published"
evidence_level: "E1"
created: "2026-12-14"
updated: "2026-12-14"
source: "intake-6679"
summary_plain: "A robot-boot watchdog that waits for services.txt to be rewritten reports a false timeout even though the robot booted…"
trigger: "wait_boot false timeout services.txt baseline mtime race boot completes before poll"
verify: "With the baseline captured pre-launch, the same pipeline prints boot-okay within seconds of the launch returning; logfile confirms ready. Without the fix the same run reliably reproduces the 480s…"
provenance:
  issue: "#6679"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A robot-boot watchdog that waits for services.txt to be rewritten reports a false timeout even though the robot booted fine (logfile shows "tpmains ready"). The watchdog signature is: wait_boot(robot_dir, since=None) with fallback "if since is None: base = services.txt mtime at call time". The caller captures since=None because services.txt does not exist yet at discovery time.

## Root Cause

Race between boot completion and the watchdog call. The launcher blocks for tens of seconds (sleep + dismissing a license dialog) after spawning the robot; a fast robot (~75s) writes services.txt BEFORE wait_boot is invoked. The fallback baseline then equals services.txt's own current mtime, so the condition "mtime > base" is false forever and the watchdog burns its full 480s window reporting a timeout while the robot is already up.

## Fix

Capture the baseline timestamp BEFORE launching the robot (boot_base = time.time() before launch; pass since=boot_base). Never use "call time" or the file's own current mtime as the baseline for a rewrite-detection watchdog.

## Verification

With the baseline captured pre-launch, the same pipeline prints boot-okay within seconds of the launch returning; logfile confirms ready. Without the fix the same run reliably reproduces the 480s false timeout when boot finishes during the launcher's blocking phase.

Re-run the pipeline: boot acceptance prints [2/5] 引导完成 within seconds instead of 引导超时 480s, with the robot's logfile showing tpmains ready.
