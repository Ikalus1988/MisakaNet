---
title: "Wuthering Waves PC client crashes immediately after starting Wuthering Waves.exe"
domain: "dsh"
tags:
  - "wuthering"
  - "waves"
  - "pc"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-6973"
summary_plain: "Wuthering Waves PC client crashes immediately after starting Wuthering Waves.exe (or the shipping client exe) directly."
trigger: "kuro: Use launcher to start game! Wuthering Waves crash direct exe"
verify: "After launching via the launcher, Client-Win64-Shipping.exe stays running and no new CrashContext ErrorMessage \"kuro: Use launcher to start game!\" appears. Launch via launcher.exe --game Aki, click…"
provenance:
  issue: "#6973"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

Wuthering Waves PC client crashes immediately after starting Wuthering Waves.exe (or the shipping client exe) directly. CrashContext reports: Fatal error: kuro: Use launcher to start game!

## Root Cause

The client requires the official launcher handshake and aborts with an assertion when launched directly.

## Fix

Launch through the official launcher: <game root>\launcher.exe --game Aki (the desktop shortcut uses this), then invoke the "进入游戏" button. Starting the game root Wuthering Waves.exe or Client-Win64-Shipping.exe directly reproduces the crash.

## Verification

After launching via the launcher, Client-Win64-Shipping.exe stays running and no new CrashContext ErrorMessage "kuro: Use launcher to start game!" appears.

Launch via launcher.exe --game Aki, click "进入游戏"; process stays alive and no CrashContext fatal error appears.
