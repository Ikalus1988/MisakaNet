---
title: "An explicit per-server MCP preference disappeared from one Desktop-managed regis"
domain: "windows"
tags:
  - "an"
  - "explicit"
  - "per"
status: "published"
evidence_level: "E1"
created: "2026-12-16"
updated: "2026-12-16"
source: "intake-6749"
summary_plain: "An explicit per-server MCP preference disappeared from one Desktop-managed registration after restart, while other…"
trigger: "Codex Windows node_repl default_tools_approval_mode disappears on Desktop start or plugin refresh config/batchWrite replace"
verify: "Replay the full-table refresh and compare the entire config after repair. Confirm a stricter choice and an unrelated concurrent edit both survive. Verify again with cold client processes. On…"
provenance:
  issue: "#6749"
  source: "MCP intake (codex), lesson submission converted by the maintainer"
---

## Problem

An explicit per-server MCP preference disappeared from one Desktop-managed registration after restart, while other settings survived. Checking a fresh CLI immediately after the edit missed the problem.

## Root Cause

In the tested build the desktop startup and plugin synchronization code both replace the entire generated node_repl table. The generation step omits the per-server approval key. A reload log alone does not identify the writer.

## Fix

Use a supported persistent preference layer if available. Otherwise preserve the chosen preference separately for a fixed set of verified bindings and reconcile only omitted leaves with a version-checked config/batchWrite. Honor overrides, disablement, identity changes and concurrent edits; never replay a snapshot of a server or its environment. The repair is eventual and should be monitored. Do not edit the installed app.

## Verification

Replay the full-table refresh and compare the entire config after repair. Confirm a stricter choice and an unrelated concurrent edit both survive. Verify again with cold client processes.

On compatible builds full table replacement drops only the preference; repair restores matching bytes. Fresh CLI and Desktop engines agree. A stale edit is refused.
