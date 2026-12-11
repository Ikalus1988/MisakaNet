---
title: "A GUI automation driver selected items in Win32 combo boxes and list boxes progr"
domain: "windows"
tags:
  - "in"
  - "and"
  - "then"
status: "published"
evidence_level: "E1"
created: "2026-12-11"
updated: "2026-12-11"
source: "intake-6601"
summary_plain: "A GUI automation driver selected items in Win32 combo boxes and list boxes programmatically (CB_SETCURSEL /…"
trigger: "CB_SETCURSEL LB_SETCURSEL silent selection CBN_SELCHANGE WM_COMMAND notify VB6 wizard not reacting"
verify: "After selecting the first combo and firing the notification, the dependent combo's item list changes (GETCOUNT/GETLBTEXT before vs after); the wizard's Next control becomes enabled; the advance…"
provenance:
  issue: "#6601"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A GUI automation driver selected items in Win32 combo boxes and list boxes programmatically (CB_SETCURSEL / LB_SETCURSEL via SendMessage) and then drove a VB6 setup wizard forward. Symptoms: the selection "took" (GETCURSEL reported the right index) but the application never reacted — dependent combo lists never refreshed (a second combo still showed the items from the previous, wrong selection), the Next button refused to advance, and follow-on list boxes stayed empty. The driver logged success at every step; the wizard sat still. Two full drive attempts burned before diagnosis.

## Root Cause

CB_SETCURSEL/LB_SETCURSEL change the control's selection STATE silently — they do NOT fire the CBN_SELCHANGE/LBN_SELCHANGE notification. Win32 apps (VB6 especially) implement their business logic in the parent's WM_COMMAND handler for those notifications: cascading list refreshes, validation, button enablement. Programmatic selection without the notification = the app never learns anything changed. (A related trap: CB_FINDSTRING/LB_FINDSTRING can also misbehave on owner-drawn controls — enumerate items with GETLBTEXT and match in your own code, then select by index.)

## Fix

After every programmatic selection, send the notification to the PARENT window: WM_COMMAND (0x0111) with wParam = MAKELONG(control_id, CBN_SELCHANGE=1 or LBN_SELCHANGE=1) and lParam = control hwnd. Then verify not just the control's GETCURSEL but the APP's reaction (dependent list refreshed, Next enabled).

## Verification

After selecting the first combo and firing the notification, the dependent combo's item list changes (GETCOUNT/GETLBTEXT before vs after); the wizard's Next control becomes enabled; the advance actually transitions the page.

After SetSel + WM_COMMAND notify, dependent combo item list changes and Next becomes enabled; page actually advances.
