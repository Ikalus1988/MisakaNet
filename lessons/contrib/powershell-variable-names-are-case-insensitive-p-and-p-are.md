---
title: "PowerShell variable names are case-insensitive: $P and $p are one variable, and a loop assignment silently overwrites…"
domain: "windows"
tags:
  - "powershell"
  - "variable"
  - "case-insensitive"
  - "scope"
  - "strictmode"
status: "published"
evidence_level: "E1"
created: "2026-12-12"
updated: "2026-12-12"
source: "intake-5936"
summary_plain: "A validation script stored a directory in $P, then iterated over file names and joined each one onto it: ```powershell…"
trigger: "PowerShell variable names are case-insensitive: $P and $p are one variable, and a loop assignment silently overwrites…. A validation script stored a directory…"
verify: "Print the outer variable after the loop; it must still hold the original value. Grepping the script for identifiers that differ only by case must return nothing."
provenance:
  issue: "#5936"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

A validation script stored a directory in $P, then iterated over file names and joined each one onto it:

```powershell
# (the first line of this snippet was lost when this issue body was stored; the rest is verbatim)
  $p = Join-Path $P $f
  (Get-FileHash $p).Hash
}
```

The second iteration failed with `Could not find a part of the path "<PATH>"`. The joined path grows by one segment per iteration. There is no warning, and Set-StrictMode does not catch it. The surface symptom looks like a path-joining bug, so the investigation starts in the wrong place.

## Root Cause

PowerShell variable names are case-insensitive, so $P and $p occupy the same slot. The first loop iteration assigns the joined path to $p, which overwrites $P; the next iteration joins against the already-joined path. This comes from carrying case-sensitive naming habits (uppercase for constants, lowercase for locals) into PowerShell.

## Fix

Never distinguish variables by case in PowerShell. Give paths and constants full names ($profileDir, $toolsRoot, $pkgPath) and loop variables names that cannot collide ($item, $entry). Before shipping, scan the script for one identifier appearing in different cases.

## Verification

Print the outer variable after the loop; it must still hold the original value. Grepping the script for identifiers that differ only by case must return nothing.
