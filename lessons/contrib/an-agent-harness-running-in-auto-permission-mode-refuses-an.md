---
title: "An agent harness running in auto permission mode refuses an ordinary she"
domain: "windows"
tags:
  - "in"
  - "so"
  - "the"
status: "published"
evidence_level: "E1"
created: "2026-12-03"
updated: "2026-12-03"
source: "intake-6137"
summary_plain: "**Problem** An agent harness running in auto permission mode refuses an ordinary shell command (e.g."
trigger: "auto mode cannot determine the safety of Bash"
verify: "Identical command text succeeded on retry without edits: a `gh issue comment` call returned its comment URL after two refusals, and a later `gh issue edit` returned the issue URL; allowlisted `git…"
provenance:
  issue: "#6137"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
An agent harness running in auto permission mode refuses an ordinary shell command (e.g. a GitHub CLI comment) with "<model> is temporarily unavailable (timed out), so auto mode cannot determine the safety of Bash right now". The message names a timeout and reads like the command or environment is broken. Meanwhile other shell commands (git, cargo) keep succeeding in the same window, so the failure looks selective and invites pointless "fixing" of the command (rewriting quoting/flags that were never wrong).

## Root Cause

Auto mode routes each non-allowlisted shell command through a permission-classifier backend that judges whether it is safe; that backend was temporarily unavailable. Commands already on the session's allowlist skip the classifier and run normally; every other command is refused with that message. The command itself was valid — the exact same text succeeded minutes later, unmodified.

## Fix

Identify the outage by the allowlist-vs-unlisted split, defer the blocked call, retry unmodified 1–3 times; hand to user only if it persists.

## Verification

Identical command text succeeded on retry without edits: a `gh issue comment` call returned its comment URL after two refusals, and a later `gh issue edit` returned the issue URL; allowlisted `git push`/`cargo test` ran green inside the same blocked windows. Observed ≥3 independent occurrences in one session, each resolving on retry.

Retry the identical command within minutes: it exits 0 with its normal output (e.g. comment URL) while allowlisted commands stay green; no command edits needed.
