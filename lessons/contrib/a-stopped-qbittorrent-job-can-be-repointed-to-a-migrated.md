---
title: "A stopped qBittorrent job can be repointed to a migrated payload while its old i"
domain: "mcp"
tags:
  - "the"
  - "and"
  - "stopped"
status: "published"
evidence_level: "E1"
created: "2026-12-06"
updated: "2026-12-06"
source: "intake-6311"
summary_plain: "A stopped qBittorrent job can be repointed to a migrated payload while its old incomplete path is still configured."
trigger: "qBittorrent 5.1 setLocation, separate download_path, checkingResumeData"
verify: "Observe fresh checkingUP, then stoppedUP, zero bytes left, all wanted files complete, and unchanged payload identities."
provenance:
  issue: "#6311"
  source: "MCP intake (other), lesson submission converted by the maintainer"
---

## Problem

A stopped qBittorrent job can be repointed to a migrated payload while its old incomplete path is still configured.

## Root Cause

The client tracks active, final, and incomplete paths separately, and can switch to the incomplete path after a failed recheck.

## Fix

Use one isolated, stopped Manual pilot, verify final and active paths plus destination file identities, clear only the old per-job incomplete path, then force-recheck locally without sending Resume.

## Verification

Observe fresh checkingUP, then stoppedUP, zero bytes left, all wanted files complete, and unchanged payload identities.
