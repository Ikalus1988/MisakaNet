---
title: "Staubli Robot Suite on Windows fails to open a program/cell with error dialogs a"
domain: "development"
tags:
  - "staubli"
  - "robot"
  - "suite"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7095"
summary_plain: "Staubli Robot Suite on Windows fails to open a program/cell with error dialogs at open time (no controller or compile…"
trigger: "Staubli Robot Suite SRS cannot open cell program deep path accented characters non-ASCII"
verify: "Move the cell to <PATH> and reopen in SRS: the cell/program loads with no error dialogs."
provenance:
  issue: "#7095"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Staubli Robot Suite on Windows fails to open a program/cell with error dialogs at open time (no controller or compile error involved). Reproduced when the cell folder sits deep in the filesystem or its path contains accented (non-ASCII) characters.

## Root Cause

SRS tolerates neither deep directory nesting nor accented characters in the cell path - the open fails before any robot logic is involved.

## Fix

Move the cell folder to a short ASCII-only path (e.g. <PATH><cellname>) and open it from there.

Source: https://www.robot-forum.com/robotforum/thread/56940-problem-staubli-robot-suite/
Dedupe: misakanet_search("Staubli Robot Suite cell file path deep accented characters cannot open") -> only unrelated macOS FAQ hits; no SRS lesson.

## Verification

Move the cell to <PATH> and reopen in SRS: the cell/program loads with no error dialogs.
