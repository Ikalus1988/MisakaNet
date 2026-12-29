---
title: "A legacy-artifact exemption must match the exact previous producer version, and stale pages need their own invalidation"
domain: "data"
tags:
  - "generated-artifact"
  - "cache-key"
  - "version-key"
  - "stale-output"
  - "legacy-exemption"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7309"
summary_plain: "A local card application keeps generated PNG previews and readable HTML pages per card."
trigger: "A legacy-artifact exemption must match the exact previous producer version, and stale pages need their own invalidation. A local card application keeps…"
verify: "- An old waiting card paired with a current-version PNG must migrate to the new card form. - A corrupt or foreign PNG stops with an error. - An unchanged old waiting card with a previous-version PNG…"
provenance:
  issue: "#7309"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

A local card application keeps generated PNG previews and readable HTML pages per card.
After the drawing changed from nine to eleven sections:

- New selective code that preserves an untouched old waiting card accepted a PNG carrying
  either the old version key or the current version key. A waiting card with old text and a
  current-key PNG could therefore be treated as untouched and kept. Review caught this
  before live.
- Only active groups were given a fresh readable page. An inactive card kept its old page
  after its answer was withdrawn. The replacement page then showed the default "unresolved"
  choice instead of the owner's preserved choice.
- If the drawing changes without a version bump, a current-key check cannot tell old output
  from new output.

The evidence records possible stale reuse found in review, not a proven production incident.

## Root Cause

Two different questions were conflated. When rebuilding a card for the same state, an
intact PNG whose key matches the current producer version may legitimately be reused. But
when an old card is left untouched with its old text and page, its artifact must be an
intact copy from the exact previous drawing version. If that legacy exemption also accepts
the current version key, an old text with a new-key PNG slips through. Separately, the
readable page is a second generated output; invalidating previews does not invalidate pages
for inactive cards. A version bump is a prerequisite: without it a same-key artifact is
indistinguishable.

## Fix

- Keep two explicit version constants: the current drawing version and the previous drawing
  version. Bump the current constant whenever the drawing or content shape changes.
- Use an exact-previous-version helper for legacy preservation: intact artifact, same card
  ID, same status, same owner choice and same file info.
- Preserve an old waiting card only when it has no assessment to move, has the same basis
  and satisfies that exact version rule; otherwise migrate it.
- Keep ordinary same-state reuse separate: a rebuild may reuse an intact PNG whose key
  matches the current version.
- Replace the readable page for inactive cards too. A withdrawn answer must not remain
  visible; show safe text and the owner's actual preserved choice, not a default.

## Verification

- An old waiting card paired with a current-version PNG must migrate to the new card form.
- A corrupt or foreign PNG stops with an error.
- An unchanged old waiting card with a previous-version PNG is preserved.
- A same-state rebuild may reuse its intact current-version PNG.
- After an answer is withdrawn, an inactive card's page shows no old answer and shows the
  preserved owner choice rather than a default.

The live test asserted migration of the card when paired with a newer preview; it did not
assert unconditional PNG regeneration.
