---
title: "PowerShell ReadKey blocks forever when stdin is redirected, even though Environment::UserInteractive returns True"
domain: "windows"
tags:
  - "powershell"
  - "readkey"
  - "stdin"
  - "redirect"
  - "non-interactive"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-5937"
summary_plain: "A script ended with \"press any key to close\", guarded by `if (-not [Environment]::UserInteractive)`."
trigger: "PowerShell ReadKey blocks forever when stdin is redirected, even though Environment::UserInteractive returns True. A script ended with \"press any key to…"
verify: "Run the script both ways: from a real console it pauses; with output piped it returns immediately with the correct exit code."
provenance:
  issue: "#5937"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

A script ended with "press any key to close", guarded by `if (-not [Environment]::UserInteractive)`. When the same script was invoked from a parent process that captured its output, the call never returned: no stdout, no stderr, no exit code. After five minutes it was assumed to be slow or looping.

## Root Cause

UserInteractive reports whether a desktop session exists, not whether stdin is readable. A child process inherits the desktop session, so it returns True, but the parent already redirected stdin. ReadKey then waits forever for input that cannot arrive, with no error and no timeout.

## Fix

Gate a pause on two independent conditions: an explicit opt-out switch, and [Console]::IsInputRedirected being false. Also split "wait for a key" and "auto-close after N seconds" into separate paths, and skip the pause entirely when non-interactive rather than waiting for a timeout.

```powershell
param([switch]$NoPause)
if ($NoPause -or [Console]::IsInputRedirected) { return }   # non-interactive: never wait for a key
```

## Verification

Run the script both ways: from a real console it pauses; with output piped it returns immediately with the correct exit code.
