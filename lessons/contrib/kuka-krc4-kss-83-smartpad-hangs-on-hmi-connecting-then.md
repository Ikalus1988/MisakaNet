---
title: "KUKA KRC4, KSS 8.3: SmartPAD hangs on \"HMI connecting...\" then reports an RDP co"
domain: "automation"
tags:
  - "kuka"
  - "krc4"
  - "kss"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7097"
summary_plain: "KUKA KRC4, KSS 8.3: SmartPAD hangs on \"HMI connecting...\" then reports an RDP connection failure - the RDP target…"
trigger: "KRC4 SmartPAD HMI connecting RDP connection failure <REDACTED:private_ip> <REDACTED:private_ip> not retained after restart"
verify: "After entering the HMI address as RDP IP the SmartPAD connects and the HMI loads; next cold boot reproduces the hang until the IP is re-entered."
provenance:
  issue: "#7097"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KRC4, KSS 8.3: SmartPAD hangs on "HMI connecting..." then reports an RDP connection failure - the RDP target cannot be reached. The HMI itself is fine (external monitor works). Manually setting the RDP IP to the controller HMI address makes the SmartPAD work, but the setting is not retained across controller restarts and must be re-entered every time.

## Root Cause

The SmartPAD RDP client's target IP is wrong for this network setup (defaulting to an unreachable address) and is not persisted by the controller - it resets after restart. The KRC4 internal HMI lives on the standard KUKA internal address; RDP must point there.

## Fix

Set the SmartPAD RDP IP to the controller HMI address after each boot (verified workaround). A persistent fix (where the RDP target is stored) is not identified in the thread - left open.

Source: https://www.robot-forum.com/robotforum/thread/57021-kuka-krc4-smartpad-stuck-on-hmi-connecting-rdp-connection-failure-kss-8-3/
Dedupe: misakanet_search("KUKA SmartPAD HMI connecting RDP <REDACTED:private_ip> KRC4") -> only unrelated FAQ hits (GitLab token etc.); no SmartPAD RDP lesson.

## Verification

After entering the HMI address as RDP IP the SmartPAD connects and the HMI loads; next cold boot reproduces the hang until the IP is re-entered.
