---
domain: "automation"
title: "KUKA KRC4 Invalid Module Error Blocks Touch-Up and Statement Editing"
tags:
  - "kuka"
  - "krc4"
  - "smartpad"
  - "invalid-module"
  - "touch-up"
  - "kss"
status: "published"
evidence_level: "E2"
summary_plain: "KUKA KRC4 reports invalid module, blocking touch-up and new statements; fixed by cold start or header repair."
trigger: "KRC4 invalid module touch-up SmartPAD cannot edit"
verify: "After cold start and header repair, all modules show valid in KRC:\\WORK\\ and touch-up teaching works in T1 mode"
provenance:
  issue: "#7442"
  source_url: "https://www.robot-forum.com/robotforum/thread/51316-kuka-krc-4-controller-invalid-module-problem/"
  source_name: "robot-forum.com thread #51316"
  contributor: "zsxh1990"
  intake_dedup: "322fad69-cf4"
---

# KUKA KRC4 Invalid Module Error Blocks Touch-Up and Statement Editing

## Problem

A KUKA KRC4 controller with SmartPAD reports "invalid module" for one or more program modules. The operator cannot perform touch-up teaching (modifying point positions) and cannot add new PTP/motion statements to any program. All program modules in `KRC:\WORK\` appear invalid (marked with a red X overlay in the file explorer). Standard power cycling does not resolve the issue because the KRC4 uses hibernation mode rather than a true cold boot.

## Root Cause

Three primary root causes have been identified from the robot-forum thread #51316 and corroborated by KUKA technical documentation:

### 1. Module Header Corruption (Most Common)
A stray character inserted before the `DEF` keyword in `.SRC` files causes the KSS parser to fail. This commonly occurs in KSS 8.2.x and 8.3.x when editing modules directly on the SmartPAD. The corrupted file appears as:

```
; corrupted character before DEF
DEF  my_program()
```

Instead of the correct:

```
DEF  my_program()
```

### 2. File Structure Issues
- Missing `.DAT` file paired with a `.SRC` file
- Duplicate module names across `KRC:\WORK\`
- Cross-linked module references in `CELL.SRC` (program selector logic at `KRC:\SYSTEM\`) and `$CONFIG.DAT` (global configuration at `KRC:\SYSTEM\`)

### 3. KSS Version-Specific Bugs
| KSS Version | Known Issue | Resolution |
|-------------|-------------|------------|
| KSS 8.2.x / 8.3.x | Module header corruption during SmartPAD edit | Update to latest Z revision or HotFix |
| KSS 8.5.x early releases | DAT file sync issues with SRC | Apply KUKA patches via customer portal |
| KSS 8.6+ | Generally stable | Verify current Z revision |

Check your KSS version via `Main Menu → Status → Version` (e.g., "KSS 8.5.2 HF 3").

## Solution

### Step 1: Perform a Proper Cold Start
Standard power cycling is insufficient because the KRC4 hibernates.

1. Navigate to `Main Menu → Start-Up → Cold Start`
2. Follow on-screen prompts to complete initialization
3. If cold start fails, attempt `Main Menu → Start-Up → Activate Base Project` or `Activate Initial Project`

### Step 2: Identify the Corrupted Module
In the SmartPAD file browser, navigate to `KRC:\WORK\`. Modules marked with a red X overlay are the corrupted ones. Note the module name(s).

### Step 3: Force Recompile (Quick Test)
For each suspect module:
1. Open the module in the SmartPAD editor
2. Insert a single character (e.g., a space) anywhere in the file
3. Immediately delete that character
4. Save and close the file
This forces the KSS interpreter to reparse and recompile the module header.

### Step 4: Repair Module Header Corruption
If force recompile fails, the header is corrupted. Two repair approaches:

**Option A: Remove Stray Characters Before DEF**
1. Remove the HDD from the KRC4 cabinet (2.5" SATA) and connect to a PC
   - **Critical:** Create a full Archive backup via SmartPAD first (`Main Menu → Archive → Create Archive`) — failure to do so may cause irreversible data loss
2. Open the `.SRC` file in a hex editor or plain text editor
3. Remove any characters before the `DEF` keyword — the first byte of the `DEF` line must begin at file start or immediately after `&`-prefixed header lines
4. Transfer back via USB stick and copy to `KRC:\WORK\` using SmartPAD file manager

**Option B: Delete All Header Lines (Preserve DEF and Body)**
If corruption is in the `&`-prefixed header block:
```
&COMMENT User
&SMARTPAD
DEF  my_program( )
```
Delete all `&` lines, keeping only:
```
DEF  my_program( )
```
Save and verify.

### Step 5: Module Relocation Test
In SmartPAD file browser, move the suspect module from `KRC:\WORK\` to `D:\`. Observe any error messages during the move. Move it back to `KRC:\WORK\` and watch for recovery notifications.

### Step 6: Restore from Archive Backup
If a current Archive backup exists:
1. Copy the Archive to a FAT32-formatted USB stick
2. Insert into SmartPAD USB port
3. Navigate to `Main Menu → Start-Up → Restore → Restore All`
4. Select the Archive file
This restores all program modules without requiring HDD removal.

### Step 7: KUKA System Recovery (KSR) Stick (Last Resort)
For severe system corruption:
1. Obtain KSR media from KUKA customer support
2. Power off KRC4 completely
3. Insert KSR stick into controller USB port
4. Power on while holding the recovery boot sequence key combination (varies by KSS version)
5. Follow recovery wizard to restore system partition

## Verification

After applying any solution:

1. Perform a cold start of the controller (`Main Menu → Start-Up → Cold Start`)
2. Navigate to `KRC:\WORK\` and confirm red X markers are removed from all modules
3. Open each previously invalid module and verify `DEF`/`END` structure is intact
4. Execute a test program cycle in T1 mode at reduced speed
5. Confirm touch-up teaching functions are operational — modify a point position and save

**Pass criterion:** `verify` field — touch-up teaching works in T1 mode and all modules show valid in `KRC:\WORK\`.

## Notes

### Hardware-Related Recurrence
If the problem recurs after restoration, investigate:
- **Backup Battery Failure** — The KRC4 uses a lithium battery (CR2032 equivalent) to maintain SRAM. If voltage drops below 2.8V, data corruption occurs. Replace annually per maintenance schedule.
- **HDD Health** — Run SMART diagnostics. Mechanical failure indicates imminent replacement; consider SSD upgrade.
- **RAM Module Fault** — Rare on older KRC4 Series B controllers. Run controller self-test via diagnostics menu.

### Prevention
- Create Archive backups before any program modifications
- Avoid editing modules directly on the SmartPAD; use KUKA OfficeLite for offline development
- Replace backup battery annually or per maintenance schedule
- Keep KSS updated to current stable Z revision
- Implement version control for program modules on external storage

### Why Power Cycling Fails
The KRC4 uses hibernation mode rather than true power-off. A cold start (`Main Menu → Start-Up → Cold Start`) is required to clear cached module states and force re-initialization of the KSS interpreter.

### Minimum Backup Before Troubleshooting
Create a full Archive backup containing both `KRC:\WORK\` and `KRC:\SYSTEM\` directories. This preserves all program modules (SRC/DAT pairs), system configuration files, and safety parameters.

### Can One Corrupted Module Affect All Programs?
Yes. If the corrupted module is referenced by `CELL.SRC` or contains shared declarations used globally (like common variable definitions in `$CONFIG.DAT`), the KSS loader marks all dependent modules as invalid until the source module is corrected.

### Is PC-Based SRC Editing Safe?
Yes, provided you maintain exact file formatting. Use a plain text editor, preserve SRC/DAT pairing, verify `&`-prefixed header lines are intact, and ensure `DEF` declaration exactly matches the filename. Transfer via USB stick and use SmartPAD file manager to copy to `KRC:\WORK\`.
