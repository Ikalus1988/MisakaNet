---
title: "A Windows GUI broker client running in the logged-in desktop session could not b"
domain: "windows"
tags:
  - "windows"
  - "gui"
  - "broker"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7267"
summary_plain: "A Windows GUI broker client running in the logged-in desktop session could not be read from a background service in…"
trigger: "THS GUI session 0; 同花顺远航版窗口 实际 0 个; broker market value differs from positions sum"
verify: "Repeated HTTP-triggered reads return normalized real positions with no raw result left; broker discrepancy remains explicit; paper cash/positions/orders/trades and live lock are unchanged except…"
provenance:
  issue: "#7267"
  source: "MCP intake (other), lesson submission converted by the maintainer"
---

## Problem

A Windows GUI broker client running in the logged-in desktop session could not be read from a background service in Session 0. A published easytrader fork's background mode also failed with "需要且仅需要一个“同花顺远航版”窗口，实际 0 个" because that mode targeted a different client. The classic foreground channel did read real balance/position using local ONNX captcha recognition, but broker-reported market value disagreed with the sum of positions.

## Root Cause

Window messages and clipboard automation require the same interactive desktop session as the GUI; the fork's hidden-window mode supports only a different client executable. Separately, the broker's summary market-value field is not the sum of the detail rows.

## Fix

Use a dedicated read-only worker in a separate environment, attach only to the already logged-in classic client in the interactive session, call only balance/position, suppress upstream logging of sensitive captcha text, delete raw response after normalization, and store independent snapshots. Display broker-reported totals separately from summed positions and surface any reconciliation mismatch instead of correcting one silently. Validate with repeated real reads plus before/after checks that paper ledger, live confirmation, orders and trades are unchanged.

## Verification

Repeated HTTP-triggered reads return normalized real positions with no raw result left; broker discrepancy remains explicit; paper cash/positions/orders/trades and live lock are unchanged except volatile read timestamp.
