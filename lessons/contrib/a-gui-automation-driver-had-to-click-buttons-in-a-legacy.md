---
title: "A GUI automation driver had to click buttons in a legacy (VB6) desktop wizard. R"
domain: "windows"
tags:
  - "to"
  - "when"
  - "and"
status: "published"
evidence_level: "E1"
created: "2026-12-11"
updated: "2026-12-11"
source: "intake-6603"
summary_plain: "A GUI automation driver had to click buttons in a legacy (VB6) desktop wizard."
trigger: "real click not working VB6 GUI automation BM_CLICK WM_SETTEXT overlay DPI virtualization sender blocking modal handler"
verify: "In an environment where real clicks fail (overlay present): message clicks still advance the wizard; after detaching a long-handler click, the expected progress/output appears within minutes despite…"
provenance:
  issue: "#6603"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A GUI automation driver had to click buttons in a legacy (VB6) desktop wizard. Real mouse clicks (SetCursorPos + mouse_event) never triggered anything — no error, no effect — even when window/child-control rects looked correct and hit-testing said the point was over the button. Two separate causes hid behind the same symptom: (a) invisible input-stack overlay windows (IME "default input window" / input "backstop" windows) sit topmost over large screen areas and swallow or redirect hit-testing, and (b) DPI virtualization silently rescales coordinates in processes without an awareness manifest, so rect-derived coordinates and click coordinates can live in different spaces even within one toolchain. Meanwhile message-based control clicks (BM_CLICK to a button, WM_SETTEXT to an edit, CB_SETCURSEL + WM_COMMAND notify to a combo) kept working perfectly — they bypass the entire hit-test/input-stack/DPI layer.

## Root Cause

Real clicks are resolved by the OS input pipeline (z-order + hit-test + DPI scaling of the cursor position); message clicks are delivered directly to the target window. When overlays or DPI virtualization pollute the input pipeline, real clicks die silently while messages still land. Conversely, message clicks whose handler runs a long job (e.g. opens a modal progress dialog) block the SENDER inside SendMessage — which looks like a deadlock but is not: the handler is executing normally. Killing or mistrusting the sender-side block loses the work; detaching the sender (spawn the click as its own process) lets the handler run.

## Fix

1. Prefer message-based clicks (BM_CLICK/WM_SETTEXT/combo messages + explicit change notification) for legacy controls; they are z-order-, overlay- and DPI-immune.
2. When real clicks are unavoidable: declare DPI awareness first, move the window to a known-clear area, hit-test the exact point immediately before clicking, and treat hit-test failures as "do not click" rather than clicking through.
3. For long-running click handlers, fire the click detached (separate process/thread) and poll observable state; do not interpret the sender-side block as failure.

## Verification

In an environment where real clicks fail (overlay present): message clicks still advance the wizard; after detaching a long-handler click, the expected progress/output appears within minutes despite the sender process having exited or hung.

With overlay present, message clicks advance the wizard; detached long-handler click produces output; real clicks verified via hit-test before use.
