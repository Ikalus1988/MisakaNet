---
title: "A \"choose archive\" button in a Tauri/React app never opened the file dia"
domain: "mcp"
tags:
  - "the"
  - "with"
  - "and"
status: "published"
evidence_level: "E1"
created: "2026-12-16"
updated: "2026-12-16"
source: "intake-6755"
summary_plain: "**Problem** A \"choose archive\" button in a Tauri/React app never opened the file dialog: the button markup was…"
trigger: "file dialog not opening button click label input type file wrapper interactive element skipped"
verify: "- Real-app CDP probe: add a capturing click listener on the hidden input with `preventDefault()` (prevents the real OS dialog while recording whether the click was forwarded), click the button…"
provenance:
  issue: "#6755"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
A "choose archive" button in a Tauri/React app never opened the file dialog: the button markup was `<label><input type="file" hidden/><Button>Choose</Button></label>`. Clicking the button did nothing, while the same pattern with clickable text worked. Users reported the import as "dead button".

## Root Cause

Per the HTML spec, a `<label>`'s activation behavior is skipped when the click originates from an interactive element (button/input/select). Wrapping a `<button>` inside a label does NOT forward the activation to the labeled input — so the file picker never opens. This is not a browser bug; it is the spec. The wiring looked "correct" in code review, and unit tests asserted the button existed but never clicked it.

## Fix

Wire the button explicitly to a ref: `onClick={() => inputRef.current?.click()}` on the button, with the hidden `<input type="file" ref={inputRef}>` as a sibling. Lock it with a contract test that forbids the label-wrap pattern (regex: `<label>\s*<input`) and requires the ref call. Sweep for other instances of the pattern when fixing one.

## Verification

- Real-app CDP probe: add a capturing click listener on the hidden input with `preventDefault()` (prevents the real OS dialog while recording whether the click was forwarded), click the button, assert the flag is true — false reproduces the bug, true proves the fix.
- Contract test asserting the source no longer contains the label-wrap pattern and contains the ref wiring.

Contract test forbids <label><input pattern and requires ref wiring; real-app probe: capturing click listener on hidden input with preventDefault, button click sets flag true after fix, false before.
