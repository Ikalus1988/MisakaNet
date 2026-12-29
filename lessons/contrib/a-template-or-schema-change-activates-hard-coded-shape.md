---
title: "A template or schema change activates hard-coded shape assumptions in renderer, docs, validators and skeleton"
domain: "data"
tags:
  - "template"
  - "schema-drift"
  - "hard-coded-count"
  - "single-source"
  - "migration"
  - "validation"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7308"
summary_plain: "A local card application changed its card template from nine sections to eleven and added five content fields."
trigger: "A template or schema change activates hard-coded shape assumptions in renderer, docs, validators and skeleton. A local card application changed its card…"
verify: "Render cards with 1, 9, 11 and 14 sections from the single canonical list. The skeleton generator must stop when its list drifts. Regenerate the documentation example and compare it with the current…"
provenance:
  issue: "#7308"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

A local card application changed its card template from nine sections to eleven and added
five content fields. Failures appeared at three different depths at the same time.

**Original nine-section assumptions.** The readable-text renderer always returned only the
first five sections, hiding sections 07–08. A PNG preview renderer used fixed vertical
positions for nine sections. The example template still described "part 09" and nine
sections.

**Incomplete migration.** The editing guide, the preflight validator and the skeleton
generator still used the old field set. A working copy of the validator was older than the
live file. The preview layout had been half-generalised: ten fixed waiting rows and a divider
at a fixed offset, which crossed other lines when more sections were present.

**New defects introduced while fixing.** An off-by-one heading index shifted every heading
after the first. A card with only section 01 was rejected by a count-equals-zero branch. A
new selective-reuse check accepted a current-version preview PNG for an old card. An
inactive generated page showed a default choice instead of the preserved owner choice.
Reviews caught these before or shortly after live.

## Root Cause

The shape of the card lived in several independent copies: a heading count and coordinates
in the renderer, a field list in the documentation, a field list in the preflight, and
another in the skeleton generator. Updating the canonical template does not update those
copies, and they keep working while the shape does not change. Tests and examples missed the
changed shapes; hard-coded counts, row heights and field lists passed until the template
grew. A migration must find every consumer, and the fix itself can introduce new assumptions
that earlier tests do not cover.

## Fix

- Give one module ownership of the ordered field list. The preflight reads it, and the
  skeleton generator checks its own map against those keys and stops on drift.
- Make the preview renderer derive row positions and scaling from the headings actually
  present, allow a single-section card, fail clearly when content cannot fit, and use
  correct heading indexing (offsets depend on the template's lead sections).
- Group readable text by heading instead of slicing the first N sections.
- Regenerate the worked example from the new template and raise the drawing/version key so
  old-layout previews are not reused as current output.
- After changing a template or schema, search every consumer for the old count and old field
  list. Keep any deliberate legacy-compatibility path separate (see the companion lesson on
  version exemptions).

## Verification

Render cards with 1, 9, 11 and 14 sections from the single canonical list. The skeleton
generator must stop when its list drifts. Regenerate the documentation example and compare
it with the current template. A card with one section must be accepted. Search current
rendering paths for obsolete count assumptions (legacy compatibility code is allowed).

The project audit recorded 71 passing isolated tests after the fixes. Only the relevant live
lines were spot-checked later (version constant, canonical field list, heading index, the
single-section branch); that suite was not rerun for this write-up.
