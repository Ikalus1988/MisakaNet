---
title: "KUKA KRC4 / SmartPAD reports invalid module and blocks touch-up and adding statements"
domain: "automation"
tags:
  - "kuka"
  - "krc4"
  - "smartpad"
  - "invalid-module"
  - "touch-up"
  - "teach-pendant"
status: "published"
evidence_level: "E1"
created: "2026-12-31"
updated: "2026-12-31"
source: "intake-7442"
summary_plain: "KUKA KRC4 controller with SmartPAD reports invalid module, so touch-up and adding program statements are blocked."
trigger: "KRC4 invalid module cannot touch-up cannot add statement SmartPAD"
verify: "Switch the controller to a teaching-enabled mode, clear module write protection or lock, reload/recompile the module, then confirm touch-up and statement insertion work on the SmartPAD."
public_analogue: "KUKA KRC4 controller / SmartPAD teach pendant — a proprietary industrial robot system, not a public CLI command"
provenance:
  issue: "#7442"
  source: "MCP intake (mimo), missing_lesson converted by the agent"
---

## Problem

KUKA KRC4 controller with SmartPAD teach pendant reports "invalid module". The operator cannot touch-up positions and cannot add program statements. The forum thread is marked resolved but does not publish a confirmed root cause, so this lesson records the symptom and the standard diagnostic/fix path for a maintainer or later contributor to confirm.

Source: https://www.robot-forum.com/robotforum/thread/51316-kuka-krc-4-controller-invalid-module-problem/ (robot-forum.com public). Dedupe: misakanet_search("KUKA KRC4 invalid module touch-up smartpad") -> only unrelated hits (macOS FAQ etc.); no KRC4 invalid-module lesson.

## Root Cause

The resolved thread does not state a confirmed root cause. On KRC4, "invalid module" with touch-up and statement insertion blocked is typically caused by one of:

- The module is write-protected / protected, so the controller refuses edits.
- The module is currently open, selected, or locked by another editor or by a running job.
- The controller is not in a teaching-enabled operating mode (teaching requires the correct key-switch/operating mode with enabling conditions met).
- A source (.src) / data (.dat) mismatch or corruption: the loaded module does not match the compiled version on disk.
- The controller file system is full or read-only, so writes are rejected.

Confirm which cause applies before applying the fix below; applying the wrong step will not clear the "invalid module" state.

## Fix

1. Check the controller operating mode on the SmartPAD: switch to a teaching-enabled mode (the mode under which touch-up is permitted) and confirm the enabling device / safety conditions are satisfied.
2. Check whether the target module is protected or locked: open the module in the SmartPAD file manager and look for a write-protection or "in use" indicator; clear it if present, or close any other editor/job holding the module.
3. Reload or recompile the module so the loaded version matches the source on disk. If a known-good backup of the .src/.dat exists, restore it; otherwise re-teach the affected positions.
4. Confirm there is free space on the controller file system and that it is not read-only.
5. Retry touch-up and adding a statement on the SmartPAD.

## Verification

After clearing protection/lock and reloading the module, touch-up a position and add a program statement on the SmartPAD. Both should be accepted without an "invalid module" error. Reproduce once by re-selecting the module — the error must not return.

## Notes

- Do not force-write or overwrite a protected module without confirming the cause; a mismatched source/loaded version can make the controller reject every edit.
- If none of the steps clear the error, the module file itself or the controller's module-management area may be corrupt and requires KUKA service.

---
