---
title: "KUKA KR120 R3100-2 with KSS 8.6.5: after jogging to premastering position and co"
domain: "automation"
tags:
  - "kuka"
  - "kr120"
  - "r3100"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7322"
summary_plain: "KUKA KR120 R3100-2 with KSS 8.6.5: after jogging to premastering position and connecting the EMD to X32, the pendant…"
trigger: "KUKA EMD not detected X32 RDC connector pulled in mastering KR120 KSS 8.6"
verify: "After reseating the X32 internal connector, pendant detects the EMD and mastering can run on all axes."
provenance:
  issue: "#7322"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KR120 R3100-2 with KSS 8.6.5: after jogging to premastering position and connecting the EMD to X32, the pendant does not detect the EMD. The same EMD works on other robots; the X32 connector face looks clean. A second user on a brand-new robot saw the same symptom (SEMD message).

## Root Cause

The EMD interface is a short cable from the RDC to the X32 box. The wires/contacts inside the X32 box were pulled in (connector fell inward), so the EMD was electrically not present despite a clean outer face.

## Fix

Open the X32 connection box and reseat/reterminate the pulled-in wires and connector. Both users recovered this way (thread Resolved).

Source: https://www.robot-forum.com/robotforum/thread/35345-can-t-connect-to-electronic-mastering-device-emd/ (robot-forum.com public). Dedup: searched 'KUKA EMD X32 connector RDC' — no match.

## Verification

After reseating the X32 internal connector, pendant detects the EMD and mastering can run on all axes.
