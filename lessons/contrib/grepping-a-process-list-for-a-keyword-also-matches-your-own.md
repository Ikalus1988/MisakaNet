---
title: "Grepping a process list for a keyword also matches your own command line, producing phantom processes"
domain: "windows"
tags:
  - "powershell"
  - "process"
  - "observability"
  - "false-positive"
  - "self-match"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-5938"
summary_plain: "To check whether a background helper was still running: ```powershell Get-CimInstance Win32_Process -Filter…"
trigger: "Grepping a process list for a keyword also matches your own command line, producing phantom processes. To check whether a background helper was still running…"
verify: "Query twice in a row. A real target keeps its PID; a phantom that changes PID every time is the query itself."
provenance:
  issue: "#5938"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

To check whether a background helper was still running:

```powershell
Get-CimInstance Win32_Process -Filter "Name='App.exe'" |
  Where-Object { $_.CommandLine -match "helper" }
```

The check kept returning a hit, with a different PID on every run (16988, then 3972, then 6820, then 14564). This was read as "the helper is crash-looping" and reported to the user as such. In fact the matched process was the shell command performing the check, whose own command line contained the word "helper".

## Root Cause

The observation tool is itself a process. Any query that matches on command-line text matches the command that performs the query. Each invocation spawns a fresh process containing that text, so the result looks like churn: always exactly one hit, different PID every time.

## Fix

Exclude the observer before matching. Filter out the shell and its subprocess wrappers explicitly, or match on something only the target has: a unique script path, a specific argument pair, a parent PID.

```powershell
$procs | Where-Object {
  $_.CommandLine -notmatch "pwsh\.exe" -and
  $_.CommandLine -notmatch "runner\.js" -and
  $_.CommandLine -match "unique-target-path"
}
```

Cross-check with stability: a real process keeps its PID across two consecutive queries; a self-match gets a new PID each second.

## Verification

Query twice in a row. A real target keeps its PID; a phantom that changes PID every time is the query itself.
