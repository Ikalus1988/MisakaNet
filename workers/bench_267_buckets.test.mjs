// `scripts/benchmarks/bench_267_buckets.mjs` — the bucketed half of the L1-267 replay, tested without a network.
//
// The 2026-10-27 report split its R@1 by overlap bucket because the 267 queries are *synthetic*
// (generated from each lesson's own text): `high` rows are near-paraphrases, `low` rows are the only
// ones that speak to real phrasing. The 2026-12-02 replay dropped that split, which turned the
// headline into an average of two very different populations (#6139).
//
// Restoring it is easy; restoring it *correctly* is what this file is for, because each rule below
// has a failure mode that looks like a plausible number:
//
//   1. a transport failure scored as a miss (a reset connection and a real `no_match` both have
//      zero results — `bench_zh_crosslingual.py` once read 20 resets as a 31% recall collapse);
//   2. an empty bucket rendered as `0.000` (reads as "measured, nothing worked" instead of
//      "there was nothing to measure");
//   3. a rate quoted without its `n`.
//
// Every assertion was mutated once; the measured table is at the bottom of this file.
import assert from 'node:assert/strict';
import test from 'node:test';

import { bucketRates, BUCKET_KEYS, renderBuckets } from '../scripts/benchmarks/bench_267_buckets.mjs';

/** `h(...)` is a hit at `rank`; `m(...)` a miss; `x()` a transport failure. */
const h = (lang, overlap, rank = 1) => ({ lang, overlap_bucket: overlap, rank, no_match: false, ok: true, ids: ['hit'] });
const m = (lang, overlap, withResults = true) => ({
  lang, overlap_bucket: overlap, rank: null, no_match: !withResults, ok: true, ids: withResults ? ['wrong'] : [],
});
const x = (lang, overlap) => ({ lang, overlap_bucket: overlap, rank: null, no_match: false, ok: false, ids: [] });

test('a bucket reports its n next to every rate', () => {
  const s = bucketRates([h('en', 'high'), m('en', 'high'), h('en', 'low')]);
  const high = s.buckets['lang/en'];
  assert.equal(high.n, 3);
  assert.equal(high['R@1'], 0.667);
  assert.equal(high.no_match, 0);
});

test('a transport failure never enters a denominator', () => {
  // Two rows answer and one does not: R@1 is 1/2, not 1/3, and the failure is counted separately.
  const s = bucketRates([h('en', 'high'), m('en', 'high'), x('en', 'high')]);
  assert.equal(s.transport_failures, 1);
  assert.equal(s.buckets['lang/en'].n, 2);
  assert.equal(s.buckets['lang/en']['R@1'], 0.5);
});

test('an empty bucket is absent rather than present-with-zero', () => {
  // `zh/low` exists in the key space but has no successful row here.
  const s = bucketRates([h('en', 'high'), x('zh', 'low')]);
  assert.ok(!('lang/zh' in s.buckets), 'a bucket with only failures must not appear');
  assert.ok(!('zh/low' in s.buckets), 'a pair with only failures must not appear');
  assert.ok('en/high' in s.buckets);
});

test('the pair split is per (lang, overlap), not a re-average of the two axes', () => {
  const s = bucketRates([h('zh', 'high'), h('zh', 'high'), m('zh', 'low'), h('en', 'low')]);
  assert.equal(s.buckets['zh/high'].n, 2);
  assert.equal(s.buckets['zh/high']['R@1'], 1.0);
  assert.equal(s.buckets['zh/low']['R@1'], 0.0);
  assert.equal(s.buckets['en/low']['R@1'], 1.0);
});

test('a miss that returned something is separated from one that returned nothing', () => {
  const s = bucketRates([m('en', 'high', true), m('en', 'high', false)]);
  const b = s.buckets['en/high'];
  assert.equal(b.miss_with_results, 1);
  assert.equal(b.miss_with_no_results, 1);
  assert.equal(b.no_match, 0.5);
});

test('R@3 and R@5 count rank windows, and null never leaks into a comparison', () => {
  const s = bucketRates([h('en', 'high', 1), h('en', 'high', 3), h('en', 'high', 5), m('en', 'high')]);
  const b = s.buckets['en/high'];
  assert.equal(b['R@3'], 0.5, 'rank 1 and rank 3 are inside top-3; rank 5 is not');
  assert.equal(b['R@5'], 0.75);
});

test('the two axes are the two the 2026-10-27 report published on', () => {
  assert.deepEqual(BUCKET_KEYS, ['lang', 'overlap_bucket']);
});

test('the rendered table carries n and never a rate without it', () => {
  const s = bucketRates([h('zh', 'high'), m('zh', 'high')]);
  const text = renderBuckets(s);
  assert.match(text, /zh\/high\s+2\s+0\.500/, 'n then the rate, on one line');
  assert.match(text, /transport failures \(excluded from every denominator\): 0\/2/);
});

// ── the mutation table ──────────────────────────────────────────────────────────────────────────────
//
// Each rule was mutated once on 2026-12-02; these are the measured results, not expectations.
//
// | mutation | reddened |
// |---|---|
// | count a transport failure as a miss (`const ok = rows`) | 2 |
// | enumerate bucket keys over the survivors, not over every row | 0 at first — the guard became dead code, and the fix was to enumerate over `rows` so "absent, not zero" is reachable |
// | drop the empty-bucket guard | 1 |
// | drop `n` from the rendered row | 1 |
// | let `null` rank compare as 0 in R@5 | 1 |
// | drop the (lang x overlap) pair split | 5 |
//
// The second row is the one worth keeping in mind: a mutation that changes nothing is evidence the
// code has a branch nothing reaches, and this implementation had exactly that until the key space
// started coming from every row.
