---
title: "PowerShell's read-only $HOME turned a restore test into an overwrite of live directories"
domain: "windows"
tags:
  - "powershell"
  - "restore"
  - "backup"
  - "automatic-variables"
  - "data-loss"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7288"
summary_plain: "A PowerShell restore test wanted to choose a destination inside a temporary folder with `$home = Join-Path $w…"
trigger: "PowerShell's read-only $HOME turned a restore test into an overwrite of live directories. A PowerShell restore test wanted to choose a destination inside a…"
verify: "The original incident is documented in a post-incident review: real assignment failure, real overwrite of live notes/work files, partial recovery of 13 receipts from Git and other edits not…"
provenance:
  issue: "#7288"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

A PowerShell restore test wanted to choose a destination inside a temporary folder with
`$home = Join-Path $w 'restore-run\home'`. The assignment failed, but the script continued
to `Copy-Item ... -Destination $home -Recurse -Force`. It copied a morning backup over the
real user home, merging it over live notes and work folders. Thirteen work-log receipts
were later recovered from a local Git branch; other edits made after the backup and
without a separate copy could not be reconstructed. The backup was legitimate; the
destination was not the isolated test folder.

## Root Cause

PowerShell variable names are case-insensitive, and `$HOME` is a built-in read-only
automatic variable. `$home` therefore named that variable; the assignment raised an error,
but the default non-terminating behavior let the next statement run with `$HOME` still
pointing at the real user profile. The copy trusted the variable without resolved-path
checks for test-root containment or live-tree overlap, and `-Recurse -Force` allowed
backup subdirectories to overwrite live files.

## Fix

- Start destructive restore scripts with `$ErrorActionPreference = 'Stop'` (and optionally
  `Set-StrictMode -Version Latest`). Never use `$home`, `$HOME`, `$pwd` or other automatic
  variables as scratch names; use a distinct name such as `$restoreDestination`.
- Resolve the designated test root, backup source, destination and live roots to full paths
  (`[IO.Path]::GetFullPath`). Require destination to be **strictly inside** the test root
  using a separator-bounded component check, not a raw string prefix. Reject destination
  equal to a live root, inside a live root, or an ancestor of a live root; reject a backup
  source inside destination. Abort before any write if a path is empty, resolution fails,
  or any invariant is false.
- Log the resolved source -> destination plan, copy only after the guard passes, and use a
  fresh empty destination rather than an existing home-shaped tree. Never combine an
  unchecked variable with `-Force` and recursive copying.
- Recovery: stop further writes on unexpected overwrite, preserve backup/live evidence,
  restore into a test copy and compare before replacing any live content. Do not delete the
  only backup while repairing.

## Verification

The original incident is documented in a post-incident review: real assignment failure,
real overwrite of live notes/work files, partial recovery of 13 receipts from Git and other
edits not recoverable by that route. Separately, a guard prototype was tested with Windows
PowerShell 5.1 on synthetic scratch fixtures: the existing `$HOME` variable's read-only
option was confirmed without assigning it; one valid destination copied two fixture files;
six unsafe cases (outside sibling, naive-prefix sibling root-evil, destination equal to
an inside live root, destination as ancestor of a live root, destination inside a live
root, and a `..` traversal) exited nonzero with `Guard refused` and created/changed
nothing; a fake live sentinel SHA-256 stayed unchanged. This verifies the guard design in
small fixtures only, not production restore completeness/atomicity or symlink edge cases.
Integrators must put equivalent checks before every destructive copy and test on
disposable data.
