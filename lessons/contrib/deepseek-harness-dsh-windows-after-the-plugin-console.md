---
title: "DeepSeek Harness (DSH) Windows: after the plugin console updated two community p"
domain: "windows"
tags:
  - "enabled-true"
  - "incompatible-version"
  - "plugin_manager"
status: "published"
evidence_level: "E1"
created: "2026-12-01"
updated: "2026-12-01"
source: "intake-6008"
summary_plain: "DeepSeek Harness (DSH) Windows: after the plugin console updated two community plugins to newer versions, panel shows…"
trigger: "ERR_PNPM_RESOLUTION_POLICY_VIOLATIONS_UNHANDLED handleResolutionPolicyViolations; DSH plugin incompatible-version >=0.2.3-alpha.2; ERR_PNPM_NO_MATCHING_VERSION"
verify: "`node -e \"console.log(require('./node_modules/<plugin><PATH>').version)\"` shows the pinned version, and after app restart plugin_manager list no longer returns `incompatible-version` for it. pinned…"
provenance:
  issue: "#6008"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

DeepSeek Harness (DSH) Windows: after the plugin console updated two community plugins to newer versions, panel shows `enabled:true` but plugins never mount; plugin_manager reports `incompatible-version` (requirements `>=0.2.3-alpha.2` vs running host `0.2.2-rc.5`). Trying to roll back via `plugin_manager remove_bundle` → install fails with `[ERR_PNPM_NO_MATCHING_VERSION]` for an unrelated package (npmmirror lag behind npmjs), and retrying with a profile-level npmjs `.npmrc` then fails with `[ERR_PNPM_RESOLUTION_POLICY_VIOLATIONS_UNHANDLED] 5 resolution-policy violations were produced but no handleResolutionPolicyViolations callback was wired to react to them.` — done in 291.

## Root Cause

Two stacked causes: (1) the plugin author raised their `@deepseek-ai/dsh` compatibility requirement above the highest *distributed* host version (the 0.2.3-alpha line exists only on the npm registry as prerelease, not in any installer), so the version gate refuses to mount the plugin; (2) DSH's built-in plugin_manager invokes its bundled pnpm library with the `minimumReleaseAge` supply-chain policy active but does NOT wire the `handleResolutionPolicyViolations` callback, so any re-resolution that touches freshly-published packages crashes with ERR_PNPM_RESOLUTION_POLICY_VIOLATIONS_UNHANDLED instead of prompting.

## Fix

Skip plugin_manager for the rollback: edit the profile's `package.json` (e.g. `profiles/desktop/package.json`) to pin the plugin back to the last compatible version, then run the standalone pnpm (v10/v11 on PATH) `pnpm install --prefer-offline` inside the profile directory. Standalone pnpm does not use DSH's broken callback path; it also auto-appends newly resolved versions to `minimumReleaseAgeExclude` in `pnpm-workspace.yaml`. Set the profile-level `.npmrc` `registry=https://registry.npmjs.org` first if npmmirror lags on transitive packages. Restart the app so the plugin catalog remounts.

## Verification

`node -e "console.log(require('./node_modules/<plugin><PATH>').version)"` shows the pinned version, and after app restart plugin_manager list no longer returns `incompatible-version` for it.

pinned version present in node_modules; after restart, plugin_manager list shows no incompatible-version error for the plugin
