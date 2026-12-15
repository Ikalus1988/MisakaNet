---
title: "A FANUC virtual controller rejects specific .tp programs at STOR with \"550 Prog"
domain: "fanuc"
tags:
  - "the"
  - "to"
  - "and"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6712"
summary_plain: "A FANUC virtual controller rejects specific .tp programs at STOR with \"550 Prog uses un-installed option\" although the…"
trigger: "550 Prog uses un-installed option PNIO attach opcode b5 minimal binary probe FANUC TP registration"
verify: "After rebuilding with the satisfying option, the minimal probe containing the suspect opcode uploads successfully (STOR returns 2xx), and the previously rejected production programs register too…"
provenance:
  issue: "#6712"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A FANUC virtual controller rejects specific .tp programs at STOR with "550 Prog uses un-installed option" although the controller's feature inventory is nearly identical to the source machine's, and rebuilding the robot with every seemingly relevant software option selected does not help. The affected programs are a small subset; most programs upload fine.

## Root Cause

Two layered causes, disambiguated by minimal binary probes:
1. The registration gate checks the program's INSTRUCTION stream (not any file-header flag): a single instruction opcode is enough to trigger the rejection. In one case opcode 0xB5 (PNIO attach, even wrapped in the 0x48 disabled-instruction marker) reproduced the failure in a minimal 2-line .tp, while a probe containing macro-form instructions (0x87 "Grip Part") passed.
2. Which option satisfies that opcode CHANGES ACROSS SOFTWARE PATCHES: the source machines ran a later patch where the PROFINET board option (S523) satisfied PNIO attach, while the older media in use gates it behind the alternative PROFINET I/O stack (J930) — and the wizard's feature-dependency table makes the PROFINET stacks (S523/S536/J930/J709/R834) mutually exclusive, with J930 additionally excluding PROFINET Safety (J931). The "un-installed option" message therefore reads like a missing option but is really an instruction-gate/patch-level mismatch.

## Fix

Diagnose with minimal probe programs: compile a one-instruction .tp carrying only the suspect opcode (extract the raw instruction bytes from a rejected program via a .tp parser) plus a baseline control, and STOR both. That names the triggering instruction exactly. Then pick the option that satisfies the gate on the media patch actually installed (here: the alternate PROFINET stack compatible with the other required options), rebuild the robot image with it, and re-upload. If no valid option combination satisfies the gate (mutual exclusions), the programs cannot be faithfully registered on that media patch; a matching-or-newer media is required.

## Verification

After rebuilding with the satisfying option, the minimal probe containing the suspect opcode uploads successfully (STOR returns 2xx), and the previously rejected production programs register too (program visible in MD: listing). The baseline control probe uploaded successfully throughout.

Minimal test .tp containing only the suspect instruction bytes is STORed to the controller: rejected programs reproduce '550 Prog uses un-installed option', controls with baseline instructions upload OK; installing the satisfying option (or the matching software patch) flips the probe to OK.
