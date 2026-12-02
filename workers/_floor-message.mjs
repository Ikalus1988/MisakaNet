// The words a red says — kept in one place so every one of them carries its denominator.
//
// Two failures on 2026-12-02 made this a module rather than an inline template string (#6127):
//
//   * The `#2358` assertion fired with `the answer … is a windows lesson: ["…"]` — a query, some ids,
//     and no statement of **which corpus** answered. A reader then goes and measures the corpus
//     themselves, and measures it on the wrong branch: `data/lessons.json` is regenerated on every
//     pull request branch, so the same path holds different row counts in different checkouts (1,200
//     on `main` and 1,230/1,231 on the batch branch, minutes apart). Same path, two different worlds,
//     and the red named neither.
//   * Three different numbers were quoted for "how big is the corpus" in one day — 1,238 files,
//     1,200 rows, and `# pass 1252` from the test runner — because a bare count cannot say which set
//     it was counted from. `# tests 1254 / # pass 1252 / # fail 1` balances (1254 − 1252 − 1 = 1), which
//     is the fingerprint of a *test* count; corpus row counts do not balance that way. Two numbers
//     appearing in one log is not evidence that they are subtractable.
//
// So: a red states `corpus=<rows>`, and any rate states `numerator of denominator = percentage`. Both
// are enforced here rather than by convention — `describeRate` throws instead of returning a bare
// count, so a message cannot lose its denominator by accident. `search-dual-floor-messages.test.mjs`
// mutates each of these and expects exactly that.

/** Thousands separators, so `1230` reads as `1,230` and cannot be mistaken for another run's number. */
function pretty(value) {
  return String(value).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

function checkDenominator(denominator, label) {
  if (!Number.isInteger(denominator) || denominator <= 0) {
    throw new TypeError(
      `${label} needs a positive integer denominator, got ${JSON.stringify(denominator)}. `
      + 'A rate without a denominator is the bug this module exists for (#6127).');
  }
}

/**
 * `19 of 1,230 = 1.54%` — a numerator is never returned on its own.
 *
 * `percent` is fixed to two decimals on purpose: rounding to a whole number turns 1.54% into "2%",
 * and a reader comparing two branches then sees two identical numbers where the measurement differs.
 */
export function describeRate(numerator, denominator) {
  checkDenominator(denominator, 'describeRate');
  if (!Number.isInteger(numerator) || numerator < 0) {
    throw new TypeError(`describeRate needs a non-negative integer numerator, got ${JSON.stringify(numerator)}`);
  }
  if (numerator > denominator) {
    throw new RangeError(
      `describeRate got ${numerator} of ${denominator} — a numerator larger than its denominator means `
      + 'the two were counted from different sets (this is exactly the 18-of-1,238 error, #6127)');
  }
  const percent = (numerator / denominator) * 100;
  return `${pretty(numerator)} of ${pretty(denominator)} = ${percent.toFixed(2)}%`;
}

/** The corpus a red was measured on. Every message below puts this next to its numbers. */
export function describeCorpus(rows) {
  checkDenominator(rows, 'describeCorpus');
  return `corpus=${pretty(rows)} rows`;
}

/**
 * A floor that dropped. `got` is hits out of `total` queries, measured on `corpusRows` rows — three
 * quantities, and the message names all three. `total` is passed rather than derived from `missed`:
 * the two missed-lists a caller has are `!hit1` and `!hit3`, so a derived denominator would be right
 * for both by accident and wrong the first time someone passes the other one.
 */
export function floorMessage({ language, label, got, total, want, measuredOn, corpusRows, missed }) {
  checkDenominator(corpusRows, 'floorMessage');
  checkDenominator(total, 'floorMessage');
  const missing = (missed || []).map((row) => `"${row.query}"`).join(' | ');
  return `${language} ${label} recall is ${got}/${total} (${describeRate(got, total)} of the query set), `
    + `below the floor of `
    + `${want} measured on ${measuredOn}, ${describeCorpus(corpusRows)}. `
    + 'A drop is the whole reason this file carries both languages: a CJK change that buys Chinese '
    + 'recall with English recall fails here by construction (#2250 records four designs that did '
    + `exactly that). Still missing: ${missing}`
    + (language === 'English'
      ? '. `encoding bug Python` has missed at every threshold since the set was written, so it is a '
        + 'known corpus/ranking gap: raise this floor only with a measurement, and never lower it to '
        + 'make a change green.'
      : '.');
}

/**
 * The `#2358` case failed, and the message says **which half** failed.
 *
 * The two assertions there prove different properties and have different lifetimes: the decoy
 * (`chrome-relay-browser-automation` must not answer this query) is the incident itself and is still
 * true; the domain proxy (the top hit must be `wsl`/`linux`) was exact against the 418-row corpus of
 * 2026-09-27 and has since expired — an on-topic sandbox lesson can now rank first (#6127). Reporting
 * both with one sentence told a reader to "see #6127 before changing this case" even when the decoy
 * itself was back, which is the one failure that needs no reading at all.
 *
 * All three variants carry the corpus row count, the collision rate over that same corpus, and the ids
 * returned: the three things needed to reproduce the red without measuring anything yourself.
 */
export function dualFloorMessage({ kind, query, ids, corpusRows, mentions, topDomain }) {
  checkDenominator(corpusRows, 'dualFloorMessage');
  const returned = JSON.stringify((ids || []).slice(0, 5));
  const shared = `query ${JSON.stringify(query)} on ${describeCorpus(corpusRows)}: `
    + `${describeRate(mentions, corpusRows)} rows mention its CJK term, `
    + `ids=${returned}. `;
  if (kind === 'decoy') {
    return shared + 'The top hit is `chrome-relay-browser-automation`, which is the incident #2358 '
      + 'exists for: production answered this query with a browser-automation lesson on 2026-09-27. '
      + 'This half of the case has not expired — a relevant lesson ranking first is fine (#6127), a '
      + 'headless-browser lesson answering a filesystem question is not.';
  }
  if (kind === 'missing') {
    return shared + `The top hit ${JSON.stringify(ids && ids[0])} is not in the corpus this run `
      + 'measured — the index and `data/lessons.json` disagree, which is a corpus problem rather than '
      + 'a ranking one.';
  }
  if (kind === 'domain') {
    return shared + `top domain=${JSON.stringify(topDomain)}. That domain assertion is a proxy that `
      + 'has expired: it was exact against the corpus of 2026-09-27, and an on-topic sandbox lesson '
      + 'now ranks first. Read `corpus=` above before changing it, and measure the same case on '
      + '`main` too — `data/lessons.json` is not the same file on a pull request branch as on `main`, '
      + 'so the two runs can disagree about how many rows exist while agreeing about the ranking '
      + '(#6127).';
  }
  throw new TypeError(
    `dualFloorMessage needs kind of 'decoy' | 'missing' | 'domain', got ${JSON.stringify(kind)}: the `
    + 'three failures have different causes and one sentence cannot describe them all');
}
