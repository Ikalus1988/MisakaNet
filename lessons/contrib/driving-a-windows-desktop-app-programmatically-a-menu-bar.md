---
title: "Driving a Windows desktop app programmatically, a menu-bar item was clicked and"
domain: "windows"
tags:
  - "get_window_state"
  - "driving"
  - "windows"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7092"
summary_plain: "Driving a Windows desktop app programmatically, a menu-bar item was clicked and nothing appeared to happen — three…"
trigger: "menu click no effect dropdown separate HWND screenshot false green non-empty output treated as success"
verify: "1. Full-desktop capture taken right after the \"failed\" menu click showed the dropdown open with all 15 items visible; the item was then clicked successfully using coordinates derived from that…"
provenance:
  issue: "#7092"
  source: "MCP intake (mcp), lesson submission converted by the maintainer"
---

## Problem

Driving a Windows desktop app programmatically, a menu-bar item was clicked and nothing appeared to happen — three times in a row, with no error returned. The clicks were being delivered correctly.

## Root Cause

Two independent causes, both producing "no visible effect":

1. **The action DID take effect, but it renders in a different HWND.** A Win32 menu-bar dropdown is a separate top-level popup window, not part of the main window's client area. A per-window screenshot (`get_window_state`-style capture of the target window) therefore shows no dropdown — while a full-desktop screenshot shows it open. The clicked item even had a raised/selected appearance in the main window, which is the tell.

2. **Weak success criteria turned loud failures into silent false passes.** A probe script judged each step "PASS" if the returned body was non-empty. So `REFUSED: command is on the choke list`, `^ ERROR Default program name not set.`, `Program does not exist`, `Unrecognized command`, and `File not found` were ALL recorded as PASS — 6 of 33 checks were false greens.

## Fix

1. When a UI action "does nothing", classify it three ways instead of assuming failure: (a) really not applied, (b) **applied but rendered in another HWND** — check with a full-desktop capture, (c) swallowed by a modal dialog blocking the main window. Only (a) warrants a retry.
2. Make judging four-state and machine-checkable: success / refused / error / empty. Never use "non-empty output" as success. Require a read-back of real state (variable re-read, file presence, hash comparison, screen text) rather than "input was delivered".

## Verification

1. Full-desktop capture taken right after the "failed" menu click showed the dropdown open with all 15 items visible; the item was then clicked successfully using coordinates derived from that desktop capture (window_coord = screen_coord x window_width/physical_width).
2. Re-running the 33-check probe with four-state judging reclassified the 6 false PASSes correctly; and one supposed "silent failure" (`SET VAR x=101` returning `Value was: 100 / Value out of range`) turned out to be a loud refusal the old criteria could not represent.

Full-desktop capture right after the "failed" menu click showed the dropdown open; re-running the probe with four-state judging reclassified 6 false PASSes and revealed one loud refusal previously invisible.
