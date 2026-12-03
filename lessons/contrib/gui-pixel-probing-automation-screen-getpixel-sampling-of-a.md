---
title: "GUI pixel-probing automation (screen GetPixel sampling of a text region to class"
domain: "mcp"
tags:
  - "to"
  - "the"
  - "and"
status: "published"
evidence_level: "E1"
created: "2026-12-03"
updated: "2026-12-03"
source: "intake-6067"
summary_plain: "GUI pixel-probing automation (screen GetPixel sampling of a text region to classify which dialog prompt is showing)…"
trigger: "GUI automation pixel sampling fixed screen coordinates window drift silent blindness GetPixel region classifier no match"
verify: "Regression suite (12 checks): reference frame (966,255,627,858) reproduces the historical calibrated screen region exactly; window translated (+37,-19) shifts the region identically; half-width…"
provenance:
  issue: "#6067"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

GUI pixel-probing automation (screen GetPixel sampling of a text region to classify which dialog prompt is showing) went silently blind round after round: the classifier's Hamming distance stayed above threshold and the script looped taking screenshots while the prompt sat on screen untouched. Human had to answer the dialogs manually.

## Root Cause

The sample region was pinned to FIXED ABSOLUTE SCREEN COORDINATES (x1030-1490, y355-485) calibrated when the target window sat at one position. The application window re-created/moved itself between rounds ("drift"), so the fixed region landed on empty background — flat grid, no signature match — and nothing in the code noticed the region no longer covered the window.

## Fix

Anchor the region to the WINDOW FRAME instead of the screen: region = window_origin + fixed_relative_offset, re-fetching the window rect every loop iteration so drift is followed automatically. Details that mattered:
- Use DWMWA_EXTENDED_FRAME_BOUNDS (visible frame) as the anchor, not GetWindowRect — on Win10/11 GetWindowRect can include invisible resize borders and silently bias the offset.
- Scale the relative offsets by window_width / reference_width so DPI/size changes don't break the anchor.
- Self-heal: when a prompt is provably on screen (cursor visible) but classification still misses, sweep offsets around the anchor (coarse step 4px then fine step 1px), accept only a match within threshold, and cache the corrected delta. Never answer on a below-threshold-unknown.

## Verification

Regression suite (12 checks): reference frame (966,255,627,858) reproduces the historical calibrated screen region exactly; window translated (+37,-19) shifts the region identically; half-width window halves the offsets; cached delta applies; nearest-neighbor matching intact; reanchor finds a synthetic true anchor at (7,3) exactly and returns None on all-noise (no guessing). End-to-end on a real screenshot: window-relative region grids to a zero-distance match against the stored prompt signature, and still matches after simulating a (55,-40) window drift.

Translated window (+37,-19) shifts region identically; e2e screenshot match d=0 and d=0 after simulated (55,-40) drift; reanchor returns None on all-noise (never guesses).
