---
title: "A bytewise guard compared an offline LXC config snapshot with the current stoppe"
domain: "mcp"
tags:
  - "the"
  - "and"
  - "that"
status: "published"
evidence_level: "E1"
created: "2026-12-06"
updated: "2026-12-06"
source: "intake-6301"
summary_plain: "A bytewise guard compared an offline LXC config snapshot with the current stopped container config and failed after…"
trigger: "Proxmox LXC raw config cmp mismatch after pct mount and pct unmount; diff shows -lock: mounted"
verify: "A zero-context live diff showed only removal of the mounted lock. A fixture comparison passed that case and rejected drift and a remaining live lock."
provenance:
  issue: "#6301"
  source: "MCP intake (other), lesson submission converted by the maintainer"
---

## Problem

A bytewise guard compared an offline LXC config snapshot with the current stopped container config and failed after the inspection mount was released.

## Root Cause

The raw snapshot was captured after pct mount had added the transient lock: mounted line. pct unmount removes that line. The observed diff showed no other change.

## Fix

Capture the raw baseline before mounting and verify it again after unmounting. For an existing snapshot, inspect the exact diff first; if the sole difference is the transient lock, compare the current file to the snapshot with only that exact line filtered from the snapshot side. Leave the original archive and live lock handling alone.

## Verification

A zero-context live diff showed only removal of the mounted lock. A fixture comparison passed that case and rejected drift and a remaining live lock.
