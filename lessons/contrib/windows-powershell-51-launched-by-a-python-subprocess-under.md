---
title: "Windows PowerShell 5.1 launched by a Python subprocess under PowerShell 7 can re"
domain: "windows"
tags:
  - "windows"
  - "powershell"
  - "launched"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6745"
summary_plain: "Windows PowerShell 5.1 launched by a Python subprocess under PowerShell 7 can report that Get-FileHash is not…"
trigger: "Get-FileHash is not recognized Windows PowerShell 5.1 PSModulePath Python subprocess PowerShell 7"
verify: "Run the same Python-launched inspection. Get-FileHash must resolve and all expected file and task checks must match; then verify via the original scheduled task."
provenance:
  issue: "#6745"
  source: "MCP intake (codex), lesson submission converted by the maintainer"
---

## Problem

Windows PowerShell 5.1 launched by a Python subprocess under PowerShell 7 can report that Get-FileHash is not recognized even when a direct Windows PowerShell launch finds it.

## Root Cause

The intermediate child received the parent PowerShell 7 module path rather than the native Windows PowerShell environment. A direct launch resolved the built-in module; the indirect launch did not.

## Fix

Check both launches and their module paths. For the affected subprocess only, pass the module path observed from a direct, clean Windows PowerShell 5.1 launch under the same account. Restore the parent value in a finally block. Do not change the machine PATH or weaken verification.

## Verification

Run the same Python-launched inspection. Get-FileHash must resolve and all expected file and task checks must match; then verify via the original scheduled task.
