---
title: "KUKA KRC4 Compact KSS 8.3.42: after deleting the SIB SR Safety module to move sa"
domain: "automation"
tags:
  - "kuka"
  - "krc4"
  - "compact"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7324"
summary_plain: "KUKA KRC4 Compact KSS 8.3.42: after deleting the SIB SR Safety module to move safety from FSoE back to X11, the…"
trigger: "KUKA KRC4 SYS-X44 EtherCAT bus error EL6695 EK1100 FSoE X11 SIB SR Safety"
verify: "After removing EK1100/EL6695 from both the X44 cable and the project, the controller boots with no SYS-X44 error and X11 safety functions work."
provenance:
  issue: "#7324"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KRC4 Compact KSS 8.3.42: after deleting the SIB SR Safety module to move safety from FSoE back to X11, the controller reports SYS-X44 EtherCAT bus error. The project still contains EK1100 + EL6695-1001 (FSoE), which the user wants to keep wired for later use.

## Root Cause

Having EL6695 in the X44 configuration triggers internal overrides that disable X11 and force FSoE. X44 topology and project configuration must match exactly — a leftover EK1100/EL6695 node that is wired but 'unused' still counts on the bus.

## Fix

Physically bypass EK1100 (do not route the X44 EtherCAT cable through it) so the node is not on the bus, and remove EK1100/EL6695 from the project. X11 then works.

Source: https://www.robot-forum.com/robotforum/thread/55613-installing-a-16-16-io-board-on-a-krc4-compact/ (robot-forum.com public). Dedup: searched 'KUKA SYS-X44 EL6695 FSoE X11' — no match.

## Verification

After removing EK1100/EL6695 from both the X44 cable and the project, the controller boots with no SYS-X44 error and X11 safety functions work.
