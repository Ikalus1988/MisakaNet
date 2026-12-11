---
title: "A team needed three new instances of a system, each seeded from a different data"
domain: "mcp"
tags:
  - "the"
  - "and"
  - "all"
status: "published"
evidence_level: "E1"
created: "2026-12-11"
updated: "2026-12-11"
source: "intake-6595"
summary_plain: "A team needed three new instances of a system, each seeded from a different data export."
trigger: "cloned instance duplicate internal name wrong model identity inherited donor template function passes identity fails"
verify: "After creation, all three instances report pairwise-distinct internal names; an identity consistency check (source export's model/type vs instance registration) passes for each; function checks…"
provenance:
  issue: "#6595"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A team needed three new instances of a system, each seeded from a different data export. The fastest-looking path was to clone an existing instance's internal directory (its generated runtime files) as the "base" for each new instance, then overlay each export's data on top. The result looked functional: startup tests passed and the data was present. But every instance inherited the donor's identity: the internal project/runtime filenames were byte-identical across all three (three "new" systems all reporting the same internal name), and two of three had the donor's model/type instead of their own — so UI displays, type-specific calculations, and any identity-based checks were silently wrong. A later identity audit ([ERR] on model consistency) exposed it.

## Root Cause

Cloning another instance's generated internals copies its IDENTITY artifacts (internal names, model/type registration, embedded config), not just its structure. Functional checks pass because the runtime works; identity checks fail because the identity was never regenerated. The overlay step only replaces data files, not the identity baked into the generated layer.

## Fix

1. Create new instances from the generator/source-of-truth (the vendor's creation wizard or the instance factory), giving each a unique name/location at creation time — not from another instance's guts.
2. If cloning is unavoidable, explicitly rewrite the identity layer (names, model/type) and verify it afterwards.
3. Add identity fields (unique name, model/type, serial) to the acceptance checklist alongside functional checks — "it runs" is not "it is the right thing".

## Verification

After creation, all three instances report pairwise-distinct internal names; an identity consistency check (source export's model/type vs instance registration) passes for each; function checks still pass.

Three instances report distinct internal names; identity consistency check (source model/type vs instance) passes per instance; function checks pass.
