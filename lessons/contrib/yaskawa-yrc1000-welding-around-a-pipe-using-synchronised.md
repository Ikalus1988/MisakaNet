---
title: "Yaskawa YRC1000: welding around a pipe using synchronised (interpolated) motion."
domain: "automation"
tags:
  - "yaskawa"
  - "yrc1000"
  - "welding"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7240"
summary_plain: "Yaskawa YRC1000: welding around a pipe using synchronised (interpolated) motion."
trigger: "Yaskawa YRC1000 synchronised motion searched PVAR shift-to pipe weld seam following"
verify: "Reproduce on YRC1000: search storing to PVAR then shift-to synchronised motion. Pass = seam follows pipe as intended; Fail = PVAR offset lost/ignored after shift-to."
provenance:
  issue: "#7240"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Yaskawa YRC1000: welding around a pipe using synchronised (interpolated) motion. A search result is stored in a PVAR; when shifting to the synchronised/relative motion the stored PVAR value does not behave as expected (19-post discussion with workarounds). Newish Yaskawa user, pipe-weld seam following use case.

## Root Cause

Not conclusively summarized in-thread; discussion covers how searched PVAR interacts with synchronised motion and shift-to commands.

## Fix

Thread contains a workaround / discussion (see source). Not a single canonical fix.

Source: https://www.robot-forum.com/robotforum/thread/53527-synchronised-welding-using-a-searched-pvar/ (Yaskawa YRC1000, 19 replies). Dedup: no existing lesson for YRC1000 PVAR synchronised welding.

## Verification

Reproduce on YRC1000: search storing to PVAR then shift-to synchronised motion. Pass = seam follows pipe as intended; Fail = PVAR offset lost/ignored after shift-to.
