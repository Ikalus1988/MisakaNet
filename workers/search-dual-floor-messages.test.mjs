// A red must say which corpus it measured, and a rate must show its denominator (#6127).
//
// Two numbers went wrong on 2026-12-02 and both went wrong the same way:
//
//   * `the answer to a WSL2 filesystem-sandbox question is a windows lesson: [...]` — a query, some ids,
//     nothing about the corpus. The failing run read a branch's `data/lessons.json` (1,230 rows) while
//     every reader who checked against `main` read 1,200. Same path, two worlds, and the message named
//     neither, so the failure could not be reproduced without guessing which checkout to measure.
//   * "19 rows mention the term" was quoted three ways in one day — 1,238 files, 1,200 rows, and
//     `# pass 1252` from the test runner. A bare count cannot say which set it was counted from, and
//     `# tests 1254 / # pass 1252 / # fail 1 = 1` shows how a test count can *look* like a corpus count
//     because it happens to sit next to one in the same log.
//
// So `workers/_floor-message.mjs` refuses to produce a numerator without its denominator, and this file
// is the executable half of that promise: each assertion below was mutated once against the module and
// each mutation turned exactly this file red (see the cases in `describeRate`'s docstrings).
//
// Run: node --test workers/search-dual-floor-messages.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

import { describeCorpus, describeRate, dualFloorMessage, floorMessage } from './_floor-message.mjs';

const BENCH = new URL('./search-dual-floor.test.mjs', import.meta.url);

test('a rate is a numerator, a denominator and a percentage — never a bare count', () => {
  const text = describeRate(19, 1230);
  assert.equal(text, '19 of 1,230 = 1.54%');
  // Each third is checked separately: dropping any one of them is a different failure.
  assert.match(text, /\b19\b/, 'the numerator must survive');
  assert.match(text, /\b1,230\b/, 'the denominator must be printed, and thousands-separated');
  assert.match(text, /= 1\.54%$/, 'the percentage is what makes it a measurement');
});

test('the percentage keeps two decimals, so two branches cannot look identical', () => {
  // 18/1200 = 1.5000% and 19/1230 = 1.5447%: rounded to whole numbers both are "2%", and a reader
  // comparing `main` against a batch branch would see no difference where there is one.
  assert.match(describeRate(18, 1200), /1\.50%$/);
  assert.match(describeRate(19, 1230), /1\.54%$/);
  assert.notEqual(describeRate(18, 1200), describeRate(19, 1230));
});

test('a rate with no usable denominator is refused, not silently rendered', () => {
  for (const bad of [0, -1, 1.5, '1230', null, undefined, NaN]) {
    assert.throws(() => describeRate(1, bad), /denominator/, `describeRate(1, ${String(bad)}) must throw`);
  }
});

test('a numerator larger than its denominator is refused — that is the 18-of-1,238 error', () => {
  assert.throws(() => describeRate(1238, 1200), /different sets/);
});

test('the corpus description names the row count, and says rows rather than files or tests', () => {
  const text = describeCorpus(1230);
  assert.equal(text, 'corpus=1,230 rows');
  // `files` would be a different denominator (1,243 on 2026-12-02), and `tests` another (1,254).
  assert.doesNotMatch(text, /files|tests|pass/);
});

test('a floor message carries the hit rate, the floor, the measurement date and the corpus', () => {
  const text = floorMessage({
    language: 'CJK', label: 'top-3', got: 17, total: 22, want: 18,
    measuredOn: '2026-10-30, data/lessons.json at 657 rows', corpusRows: 1230,
    missed: [{ query: '公司代理' }, { query: 'two-char 沙箱' }],
  });
  assert.match(text, /CJK top-3 recall is 17\/22/, 'the hits and the size of the set, together');
  assert.match(text, /17 of 22 = 77\.27%/, 'and as a rate, because "17" alone is not a measurement');
  assert.match(text, /below the floor of 18/);
  assert.match(text, /corpus=1,230 rows/, 'the corpus the hits were measured on');
  assert.match(text, /"公司代理" \| "two-char 沙箱"/, 'the misses, so the reader can rerun them');
});

test('the #2358 message names the query, the corpus, the collision rate and the ids it got', () => {
  const common = {
    query: 'wsl2 landlock 文件系统沙箱', ids: ['某个-threejs', 'permission-denied-fix'],
    corpusRows: 1230, mentions: 19, topDomain: 'windows',
  };
  const text = dualFloorMessage({ ...common, kind: 'domain' });
  assert.match(text, /query "wsl2 landlock 文件系统沙箱"/);
  assert.match(text, /corpus=1,230 rows/);
  assert.match(text, /19 of 1,230 = 1\.54% rows mention its CJK term/,
    'the collision rate over the same corpus — the number that says whether this recurs');
  assert.match(text, /top domain="windows"/);
  assert.match(text, /"某个-threejs","permission-denied-fix"/);
  assert.match(text, /not the same file on a pull request branch as on `main`/,
    'points at the same-path-two-checkouts trap without quoting a number that goes stale');
});

test('the decoy failure says the case has NOT expired, and the domain failure says it has', () => {
  // These are opposite advice and share one assertion site, so one sentence for both is a bug: on
  // 2026-12-02 the domain half reddened and the message told readers to go read #6127, which is right;
  // if the decoy ever returns, the same sentence would bury the one failure that needs no reading.
  const base = { query: 'q', ids: ['chrome-relay-browser-automation'], corpusRows: 1200, mentions: 18 };
  const decoy = dualFloorMessage({ ...base, kind: 'decoy' });
  assert.match(decoy, /does not|has not expired/);
  assert.match(decoy, /2026-09-27/);
  assert.doesNotMatch(decoy, /proxy that has expired/);

  const domain = dualFloorMessage({ ...base, ids: ['x'], kind: 'domain', topDomain: 'windows' });
  assert.match(domain, /proxy that has expired/);
  assert.doesNotMatch(domain, /has not expired/);
});

test('an unknown kind is refused instead of falling through to a domain message', () => {
  assert.throws(() => dualFloorMessage({ query: 'q', ids: [], corpusRows: 1200, mentions: 1, kind: 'oops' }),
    /'decoy' \| 'missing' \| 'domain'/);
});

test('the bench actually uses these messages — a helper nobody calls guards nothing', () => {
  const source = readFileSync(BENCH, 'utf8');
  assert.match(source, /from '\.\/_floor-message\.mjs'/, 'the bench must import the helpers');
  assert.match(source, /dualFloorMessage\(\{/, 'the #2358 case must build its red from it');
  assert.match(source, /floorMessage\(\{/, 'the floor cases must build their red from it');
  assert.match(source, /describeCorpus\(CORPUS\.length\)/, 'the run header must print it too');
});

test('every corpus size in the bench is read from the corpus, never written as a literal', () => {
  const source = readFileSync(BENCH, 'utf8');
  // The bug this guards is not "no corpus in the message" but "the wrong corpus in the message": a
  // literal `1200` copies `main`'s row count into a run that is measuring a branch's 1,230. Checking
  // one call site is not enough — an earlier version of this test did exactly that and survived a
  // mutation that hardcoded the other one.
  const supplied = [...source.matchAll(/corpusRows:\s*([^,\n]+)/g)].map((m) => m[1].trim());
  assert.ok(supplied.length >= 2, `expected both message helpers to be fed a corpus, found ${supplied.length}`);
  for (const value of supplied) {
    assert.equal(value, 'CORPUS.length',
      `a corpus size is hardcoded as ${JSON.stringify(value)} — read it from CORPUS, which is the `
      + 'set the search actually answered from; the row count differs between `main` and a batch branch');
  }
});

test('the bare messages that caused the confusion are gone from the bench', () => {
  const source = readFileSync(BENCH, 'utf8');
  // The exact sentences that shipped without a denominator. Re-introducing one is the regression this
  // file exists to catch, and it is checkable because each was a literal in the source.
  assert.doesNotMatch(source, /the answer to a WSL2 filesystem-sandbox question is a \$\{top\.domain\} lesson/,
    'the old domain message named no corpus');
  assert.doesNotMatch(source, /recall is \$\{got\}, below the floor/,
    'the old floor message printed a bare hit count');
  assert.doesNotMatch(source, /is a windows lesson: \$\{JSON\.stringify\(ids\)\}/);
});

test('no message states a corpus row count as a literal', () => {
  // Found the hard way. The `domain` message said "1,200 on `main` and 1,230 on the batch branch",
  // and the next batch made the branch 1,231 — so one red printed `corpus=1,231` and then, two lines
  // later, "1,230 on the batch branch". The module exists so that a count travels with the set it was
  // counted from; a literal inside a message cannot be re-measured, while `corpus=` can.
  //
  // `describeRate`'s own examples are exempt on purpose: they are arguments, not statements about the
  // corpus this run measured. The rule is about the messages.
  const base = { query: 'q', ids: ['x'], corpusRows: 1231, mentions: 19, topDomain: 'windows' };
  for (const kind of ['decoy', 'missing', 'domain']) {
    const text = dualFloorMessage({ ...base, kind });
    // Every standalone row count in the text must be the one we passed in, formatted.
    // Only comma-formatted numbers, because `describeCorpus` always formats with separators: a
    // comma-formatted number in a message is therefore a corpus claim by its shape. A bare
    // `1231` would slip through, and that is the rule's stated limit rather than a hidden gap —
    // plain 4-digit tokens are also years (`2026-09-27`) and issue numbers (`#2358`), and a rule
    // that reddens on a citation teaches people to ignore it.
    //
    // Known limit, measured: a literal that happens to equal this run's count passes (mutation 2
    // in the table below). Catching that needs the corpus size to be the *only* count the message
    // is allowed to contain, which is a different rule and a much stricter one.
    const counts = [...text.matchAll(/(\d{1,3}(?:,\d{3})+)/g)].map((m) => m[1]);
    for (const count of counts) {
      assert.equal(count, '1,231',
        `${kind} message quotes ${count}, which is not this run's corpus — a stale literal reads as a `
        + 'measurement (see the 1,230-in-a-1,231-corpus case this rule was written from)');
    }
  }
});

// Mutation table for the literal rule, measured 2026-12-02:
//
// | mutation | result |
// |---|---|
// | put "1,200 on `main` and 1,230 on the branch that reddened" back into the domain message | 1 failed |
// | put back a literal that equals this run's count ("1,231 rows, the same as `main`") | **passes** — the rule's stated limit |
// | an earlier version matching any 4-digit token | reddened on `#2358` and `2026-09-27` in the same message, i.e. on citations |
// | an earlier version whose regex was written through a Python heredoc and lost its `` to backspace characters | passed everything, permanently — a test that could not fail |
//
// The third row is why the rule only looks at comma-formatted numbers; the fourth is why the file
// prints the regex it uses rather than describing it.
