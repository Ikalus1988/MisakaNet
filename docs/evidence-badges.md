# Evidence Level Badges

MisakaNet uses an E0-E4 evidence level system to indicate how reliable a lesson is.

**The scale is not defined here.** `misakanet/evidence.py` is the code, and
[`docs/trust-semantics.md`](trust-semantics.md) is the prose; this page is the **artwork's** half —
which colour a level is painted, and what the badge may claim. If this table and the module ever
disagree, the module wins and this table is the bug (it was, once: see the note at the bottom).

## The ladder

| Level | Badge | Color | Meaning | How it is achieved | Weight |
|-------|-------|-------|---------|--------------------|--------|
| E0 | ![E0](assets/badges/evidence-e0.svg) | Gray | Contributor self-reported | Default on intake | 0.00 |
| E1 | ![E1](assets/badges/evidence-e1.svg) | Red | Maintainer reviewed | A maintainer accepted the intake | 0.25 |
| E2 | ![E2](assets/badges/evidence-e2.svg) | Orange | Local smoke reproduced | Maintainer or CI reproduced the fix | 0.50 |
| E3 | ![E3](assets/badges/evidence-e3.svg) | Blue | Sandbox / CI verified recovery | Automated verification in CI | 0.75 |
| E4 | ![E4](assets/badges/evidence-e4.svg) | Green | Reused by distinct clients (observed) | Two or more distinct clients retrieved the lesson, counted from `search_signals` | 1.00 |

Anything missing, empty, malformed or unknown reads as **E0**: the claim is never upgraded by
accident, and one step at a time is the rule (E0 → E1 → E2 → E3 → E4).

## Usage in Lessons

Add the evidence level to your lesson's frontmatter:

```yaml
---
evidence_level: E2
---
```

## Badge Rendering

Badges are automatically rendered in the lesson search results and detail pages.

## Accessibility

- All badges include `<title>` elements for screen readers, carrying the level's canonical label
- `role="img"` and `aria-labelledby` attributes are included
- Color is not the only indicator — the visible text names the level, and the meaning is always
  written next to it

## Design Rationale

- **The colours are a ramp, not a second vocabulary.** Gray → red → orange → blue → green is
  ordinal: the further along the hue path, the further up the ladder. The search chips
  (`docs/search/index.html`) are painted from the same five colours so a chip and a badge never
  disagree.
- **The badge does not restate the meaning.** Its visible text is the level (`E0`…`E4`); the
  canonical label lives in the `<title>` and in the table above. An image has room for a level
  name, not for a claim — which is exactly how this page drifted once.
- **E4 is observed, never self-declared.** A helpful vote and a lesson's own `verified by:` line
  are recorded as hints below the top rung at every count, because a vote is one person's opinion
  and a body line is the lesson describing itself.

> **2026-10-16 — what the top rung means.** `E4` rests on **observed** reuse: a helpful vote is
> capped below it at every count (`workers/register-proxy-sw.js`, `misakanet_me_events`), because a
> vote is one person's opinion, recorded as a hint.

> **2026-10-17 — which observation.** The `me_events` half of the sentence above is now pinned to a
> named producer: `E4` is conferred by `lesson_retrieved_by_distinct_clients` — two or more distinct
> `search_signals.client_hint` values actually retrieved the lesson. A lesson's own
> `verified by:` / `contributors:` line used to reach `E4` as "cross-node confirmation"; it is a
> declaration parsed out of the lesson body, so it is demoted to an `E3` hint
> (`lesson_confirmed_by`) and no longer touches the rung. Anonymous callers write no `client_hint`
> and therefore do not count: the signal under-counts rather than over-counts. Measured that day,
> **0 of 483 lessons** had two distinct observed clients — the honest answer is "nothing is at `E4`",
> not a number to soften.

> **2026-12-01 — the table was the outlier (#2747).** For two months this page described a *different*
> ladder: E1 as "self-reported", E2 as "verified fix", E3 as "peer-reviewed", E4 as
> "maintainer-verified" — five cells, all wrong, and self-consistent enough to read as deliberate.
> The lesson pages, `misakanet/evidence.py` and `trust-semantics.md` were right the whole time, and
> the `assets/badges/evidence-e*.svg` files carried a *third* set of labels (their E4 said
> "Maintainer-verified" while the row above them said "Reused"). Three copies, three vocabularies,
> nothing comparing them.
>
> Now the table is the module's table, the badges carry the level only, and
> `tests/test_evidence_badges_are_the_scale.py` fails if either drifts again.
