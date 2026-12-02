// Per-bucket rates for the L1-267 replay — the part that has to be pure so it can be tested.
//
// Why this exists (#6139, from the handoff's §4 item 8)
// ----------------------------------------------------
// The 2026-10-27 report published its R@1 **split by overlap bucket** and the 2026-12-02 replay
// published only the aggregate, because neither script computed the split. That is a loss of the
// same information the original split existed for: the 267 queries are synthetic (generated from
// each lesson's own text), so `high`-overlap rows are near-paraphrases and `low`-overlap rows are
// the only ones that say anything about a real user's phrasing. One number averages the two and
// reads as if the whole set were realistic.
//
// The rules below are the ones the repository already paid for elsewhere:
//
//   * **a transport failure never enters a denominator** — a dropped connection and a genuine
//     `no_match` both have zero results, and `bench_zh_crosslingual.py`'s first run scored 20
//     resets as misses, which read as a 31% recall disaster;
//   * **an empty bucket is absent, not present-with-zero** — a zero reads as "measured, nothing
//     worked", which is the opposite of "there was nothing to measure";
//   * **every rate travels with its `n`** — see `_floor-message.mjs` for the same rule on the
//     failure path (#6127).
//
// `bench_267_buckets.test.mjs` mutates each rule; the measured mutation table is in that file.

/** The two keys the original report split on. `lang` is the query's language, as recorded. */
export const BUCKET_KEYS = ['lang', 'overlap_bucket'];

function rate(part, whole) {
  return whole === 0 ? 0 : Math.round((part / whole) * 1000) / 1000;
}

/**
 * Rates per value of each bucket key, and per (lang × overlap) pair.
 *
 * `rows` are per-query results: `{ lang, overlap_bucket, rank, no_match, ok }`, where `rank` is the
 * target's 1-based rank or `null`, and `ok: false` means the call never answered.
 */
export function bucketRates(rows) {
  const ok = rows.filter((r) => r.ok !== false);
  const out = {
    n_total: rows.length,
    transport_failures: rows.length - ok.length,
    buckets: {},
  };
  const add = (name, sub) => {
    if (!sub.length) return; // absent, not zero — see the header
    const n = sub.length;
    out.buckets[name] = {
      n,
      'R@1': rate(sub.filter((r) => r.rank === 1).length, n),
      'R@3': rate(sub.filter((r) => r.rank !== null && r.rank <= 3).length, n),
      'R@5': rate(sub.filter((r) => r.rank !== null && r.rank <= 5).length, n),
      no_match: rate(sub.filter((r) => r.no_match).length, n),
      // A miss that returned *something* never reaches the semantic fallback: it is gated on an
      // empty result set (`register-proxy-sw.js`, "a hit is never re-ranked"). Splitting the two
      // is what makes that visible per bucket instead of only in the aggregate.
      miss_with_results: sub.filter((r) => r.rank === null && r.ids && r.ids.length).length,
      miss_with_no_results: sub.filter((r) => r.rank === null && !(r.ids && r.ids.length)).length,
    };
  };
  // The key space comes from **every** row, failures included, and the guard in `add` then drops the
  // buckets that ended up with nothing measured. Enumerating over the survivors instead would look
  // equivalent and quietly make the guard dead code: a bucket whose every query failed would never be
  // named at all, so the "absent, not zero" rule would be untestable and would rot unnoticed.
  for (const key of BUCKET_KEYS) {
    const values = [...new Set(rows.map((r) => r[key]))].sort();
    for (const value of values) add(`${key}/${value}`, ok.filter((r) => r[key] === value));
  }
  const langs = [...new Set(rows.map((r) => r.lang))].sort();
  for (const lang of langs) {
    for (const overlap of ['high', 'low']) {
      add(`${lang}/${overlap}`, ok.filter((r) => r.lang === lang && r.overlap_bucket === overlap));
    }
  }
  return out;
}

/** The table the scripts print, so both arms say the same thing in the same shape. */
export function renderBuckets(summary) {
  const lines = [
    `  transport failures (excluded from every denominator): `
      + `${summary.transport_failures}/${summary.n_total}`,
    '',
    '  bucket                n    R@1    R@3    R@5   no_match  miss+results  miss+empty',
  ];
  for (const [name, b] of Object.entries(summary.buckets)) {
    lines.push(
      `  ${name.padEnd(18)} ${String(b.n).padStart(3)}  ${b['R@1'].toFixed(3)}  ${b['R@3'].toFixed(3)}`
      + `  ${b['R@5'].toFixed(3)}   ${b.no_match.toFixed(3)}  `
      + `${String(b.miss_with_results).padStart(11)}  ${String(b.miss_with_no_results).padStart(10)}`,
    );
  }
  return lines.join('\n');
}
