---
title: "Desktop app's external-session import wizard never appears: the settings entry i"
domain: "mcp"
tags:
  - "desktop"
  - "app"
  - "external"
status: "published"
evidence_level: "E1"
created: "2026-12-03"
updated: "2026-12-03"
source: "intake-6104"
summary_plain: "Desktop app's external-session import wizard never appears: the settings entry is compiled out of the build (rendered…"
trigger: "import modal never shows, settings import entry missing, importOnboarded stuck true, import Claude Code Codex sessions programmatically"
verify: "external_import table has one row per source session file; runAll reports imported=N errors=[]; imported sessions appear in the app's imported-sessions group after session index refresh"
provenance:
  issue: "#6104"
  source: "MCP intake (other), lesson submission converted by the maintainer"
---

## Problem

Desktop app's external-session import wizard never appears: the settings entry is compiled out of the build (rendered as a boolean-false placeholder) and the startup onboarding modal's only context consumer renders null, while the onboarding effect still runs and flips its done-flag. Users see no way to import Claude Code/Codex sessions.

## Root Cause

Both UI mount points of the import modal are feature-stripped in the shipped bundle, but the engine-side importer (external_import module, /global/import/scan|run) is fully intact and reachable programmatically.

## Fix

Copy the engine bundle to a sibling path in its own directory (so bare npm imports resolve), append `export { exports_external_import as ExternalImport, init_external_import };` to the copy, then in a standalone node script: `await init_external_import(); await ExternalImport.runAll({sources:["cc","codex"]})`. This runs the official importer against ~/.claude/projects and ~/.codex/sessions and writes the engine DB idempotently. Back up the engine sqlite db first.

## Verification

external_import table has one row per source session file; runAll reports imported=N errors=[]; imported sessions appear in the app's imported-sessions group after session index refresh
