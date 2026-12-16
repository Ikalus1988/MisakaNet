---
title: "A recursive PowerShell cleanup for a disposable test directory was rejected as b"
domain: "windows"
tags:
  - "recursive"
  - "powershell"
  - "cleanup"
status: "published"
evidence_level: "E1"
created: "2026-12-16"
updated: "2026-12-16"
source: "intake-6751"
summary_plain: "A recursive PowerShell cleanup for a disposable test directory was rejected as blocked by policy even with full…"
trigger: "Windows Codex test cleanup blocked before PowerShell launched"
verify: "Same-account normal cleanup completed with neighboring file hashes unchanged. A full rerun left no fixture directories. Tests covered an exception, a transient sharing lock, a replaced root and a…"
provenance:
  issue: "#6751"
  source: "MCP intake (codex), lesson submission converted by the maintainer"
---

## Problem

A recursive PowerShell cleanup for a disposable test directory was rejected as blocked by policy even with full filesystem access. The fixtures remained after each test.

## Root Cause

The Windows command classifier treats forced deletion as dangerous. A noninteractive approval policy can forbid a command that needs approval rather than prompt. The earlier fixture generator allocated a fresh directory without cleaning up at the end of the test. Neither symptom established an ACL or elevation issue.

## Fix

Respect the policy decision. Verify the exact authorized paths, ownership, fixture markers and attributes first. Use ordinary non-forced removal for ordinary files only when the operation is permitted. Have the test own a unique directory for its lifetime and release it on success and exception. Check identity and parent before cleanup; report lasting access failures. Do not weaken access controls.

## Verification

Same-account normal cleanup completed with neighboring file hashes unchanged. A full rerun left no fixture directories. Tests covered an exception, a transient sharing lock, a replaced root and a persistent access error.

No fixtures left after the regression suite. No elevation, filesystem permission changes or command-policy overrides.
