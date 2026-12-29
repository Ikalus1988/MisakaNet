---
title: "OMRON NX Safety PLC to KUKA KSS 8.7 (EtherNet/IP MS V5.1.3) CIP Safety setup fai"
domain: "automation"
tags:
  - "omron"
  - "nx"
  - "safety"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7320"
summary_plain: "OMRON NX Safety PLC to KUKA KSS 8.7 (EtherNet/IP MS V5.1.3) CIP Safety setup failed: setting TUNID from OMRON said…"
trigger: "KUKA KSS8.7 OMRON CIP Safety TUNID Attribute not supported Tag link connection failed FSoE EDS ProdType ProdCode RPI"
verify: "After EDS ProdType/ProdCode alignment and RPI 50/40ms, TUNID sets without error, Apply safety IDs enabled on KUKA, and OMRON establishes FSoE with no Safety Application Data mismatch."
provenance:
  issue: "#7320"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

OMRON NX Safety PLC to KUKA KSS 8.7 (EtherNet/IP MS V5.1.3) CIP Safety setup failed: setting TUNID from OMRON said 'already set'; clearing TUNID gave 'communication with target device failed 14: Attribute not supported'; KUKA side Apply safety IDs greyed out. After loading KUKA EDS files, 'Tag link connection failed', and OMRON reported 'FSoE communications were not established with the FSoE slave' plus Safety Application Data mismatch.

## Root Cause

1) KUKA scanneradapter EDS had ProdType=12/ProdCode=3 while Safety EDS used ProdType=140/ProdCode=4 — mismatch broke the tag link. 2) OMRON safety PLC RPI was too tight (30ms) for the KUKA EIP MS 5.1.3 stack.

## Fix

Change scanneradapter EDS ProdType=140 and ProdCode=4 to match Safety EDS. Set OMRON safety input RPI to 50ms and safety output RPI to 40ms. FSoE comms then established.

Source: https://www.robot-forum.com/robotforum/thread/56286-kuka-omron-cip-safety-communication/ (robot-forum.com public). Dedup: searched 'KUKA OMRON CIP Safety TUNID ProdType RPI' — no match.

## Verification

After EDS ProdType/ProdCode alignment and RPI 50/40ms, TUNID sets without error, Apply safety IDs enabled on KUKA, and OMRON establishes FSoE with no Safety Application Data mismatch.
