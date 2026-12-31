// One bench, two floors: English 20 and CJK 22, and no change ships if either drops (issue #2357).
//
// WHY ONE FILE. Every previous attempt at CJK recall was judged on the Chinese side alone, and the
// parent issue (#2250) is a record of what that cost: four designs were built and all four *regressed
// English*, the worst taking the Chinese top-3 from 9/20 to 2/20 while English positives fell 13/15 →
// 4/15. A CJK-only bench cannot see that trade, and a CJK-only gate cannot stop it. So the two sets
// live here together and are asserted against one corpus in one run, which makes "the English floor
// did not move" a property of this file rather than a promise in a PR description.
//
// The floors below are what `data/lessons.json` at **418 rows** answers today (2026-09-28),
// through the real MCP handler, with alias expansion on (the production default):
//
//   language   rows   top-1   top-3
//   English     20    16/20   19/20   (unchanged by the CJK channel, #2356 — the floor is the same)
//   CJK         22    11/22   15/22   (was 6/22 and 11/22; the bigram channel and its fusion, #2355/#2356)
//
// Both are *floors*, not equalities: the corpus grows, and a row that moves reds this gate only when
// recall actually drops. Raising a floor is how an improvement is recorded — the CJK pair was raised
// from 6/22 and 11/22 on 2026-09-28, when the bigram channel (#2355) and its fusion (#2356) landed and
// the English pair did not move at all. That is the property this file exists for. Lowering one
// means accepting less than the code did on 2026-09-28, so it needs a reason in the commit message.
//
// Re-measured 2026-10-03 at 457 rows (#2762 merged 19 lessons since): English 16/20 · 19/20, CJK
// 11/22 · 16/22. The CJK top-3 is one above its floor, and the floor was deliberately NOT raised to
// meet it: that extra hit came from 19 unrelated lessons shifting the ranking, not from search getting
// better, and pinning a floor to a corpus size would hand the gate to unrelated churn. The top-1 sits
// exactly on its floor, so there is no headroom to record either way.
//
// Re-measured 2026-10-30 at 657 rows, after two changes that are deliberately counted differently:
//
//   * **a code fix moves the floor.** For a CJK query the tokenizer sees only the Latin fragment, and
//     the per-term ordering score was built from that fragment: "公司代理导致 SSL 证书校验失败" arrived
//     as the single term `ssl`, so a HuBERT lesson that merely says "SSL" ranked above the
//     corporate-proxy lessons the alias table matched. Ranking now uses the expanded terms for a CJK
//     query, which took the CJK top-3 from 16/22 to **18/22** with the old expectations and left both
//     English numbers untouched. The floor moves 15 → 18 to record that.
//   * **a corrected expectation does not.** Five rows were widened to name a second acceptable answer
//     that already ranks first (the DCO pair, docker exit 137 ×2, and `pip install 卡住不动`); that
//     takes the measured row to 20/22 while the floor stays at the 18 the *code* reached. A floor is a
//     promise about what search does, not about how many answers a fixture will accept.
//
// The CJK set is `scripts/eval_query_aliases.py`'s twenty questions (the corpus's own measure of the
// Chinese gap, and the set `workers/search-cjk-recall.test.mjs` already pins) plus two bare
// two-character words, which #2357 asks for by name. "The corpus answers this query" is the property
// under test, not which of two good lessons ranks first, so `expected` lists every acceptable lesson
// and a hit is "any of them in the top 3".
//
// The English set is `data/regression_queries.json` (minus its one row with no expected lesson — see
// `tests/test_search_floor_queries_schema.py`), the four positives from
// `workers/relevance-floor-calibration.test.mjs`, and six added here, three of which are **body-only**:
// their distinguishing token appears in the lesson *body* and in no title anywhere, so an
// implementation that matches titles only fails on them.
//
// The floors here are measured over the *repository* corpus. Production is a different corpus (426 rows
// in D1's `rich` projection when these floors were last raised, against `data/lessons.json`'s 418), so
// the live numbers legitimately differ: measured 2026-09-28 they were 13/20 · 18/20 and 11/22 · 14/22.
// `scripts/benchmarks/bench_production_recall.py` prints both sides at once. Never move these floors to match it —
// that deletes the measurement instead of the gap.
//
// The corpus here is the WHOLE file, drafts included, and that is deliberate (#2766). The search path
// does not filter on `status`: a draft lesson is served like any other, carrying a `status` marker
// because whether a draft should be retrievable at all is still open (#2270, see `lessonStatusMarker` in
// `register-proxy-sw.js`). Filtering this bench down to `published` would therefore measure a system
// that does not exist — measured 2026-10-03 it reads CJK 10/22 · 15/22 instead of 11/22 · 16/22, which
// is a number about a hypothetical, not about production. One row (zh-18) does depend on a draft
// lesson, and the guard below makes that dependency a recorded decision instead of an accident.
//
// One trap for anyone adding a second corpus-based bench to this file: the worker memoises the BM25
// index at MODULE scope (`_bm25Index` / `_bm25IndexExpiry` in `register-proxy-sw.js`). Two `env`s with
// two different corpora in one process do NOT get two measurements — the second silently reuses the
// first index, so a comparison like "full corpus vs published-only" reports the full corpus twice and
// the delta looks like zero. Measure one corpus per process.
//
// Run: node --test workers/search-dual-floor.test.mjs
//
// A red states its denominators (#6127). Every message they build lives in `_floor-message.mjs`, which
// refuses to render a numerator without the set it was counted from, and every corpus size it prints is
// `CORPUS.length` — never a literal. Two separate failures on 2026-12-02 were both that mistake:
//
//   * the `#2358` red said `the answer … is a windows lesson: [...]` and named no corpus. It was measured
//     on a batch branch whose `data/lessons.json` holds 1,230 rows while `main`'s holds 1,200 — so a
//     reader checking against `main` could not reproduce it and concluded the case was wrong.
//   * "18 rows contain 沙箱" was quoted three ways in one day (1,238 files, 1,200 rows, and `# pass 1252`
//     from the test log). `# tests 1254 / # pass 1252 / # fail 1 = 1` is the fingerprint of a *test*
//     count; corpus rows do not balance that way. Two numbers in one output are not one total.
//
// `workers/search-dual-floor-messages.test.mjs` mutates each helper and expects exactly this file to say
// so, so the denominators cannot be dropped by a later edit.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import worker, { buildBM25Index, BM25_INDEX_KEY } from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';
import { describeCorpus, describeRate, dualFloorMessage, floorMessage } from './_floor-message.mjs';
import { LIVE_CORPUS, LIVE_SKIP, liveCorpus } from './_live-corpus.mjs';

// Exported so the schema test and this file cannot disagree about which corpus these numbers describe.
export const MEASURED_ON = '2026-10-30, data/lessons.json at 657 rows';
export const EN_FLOOR = { hit1: 16, hit3: 19 };
export const ZH_FLOOR = { hit1: 11, hit3: 18 };

export const QUERIES = readFileSync(new URL('../data/search-floor-queries.jsonl', import.meta.url), 'utf8')
  .split('\n')
  .filter((line) => line.trim())
  .map((line) => JSON.parse(line));

const CORPUS = (LIVE_CORPUS ? liveCorpus() : [])
  .map((l) => ({
    id: l.id, title: l.title || '', domain: l.domain || '', tags: l.tags || [], path: l.url || '',
    description: (l.summary || '').slice(0, 400),
    indexText: `${l.summary || ''} ${l.preview || ''}`.slice(0, 6000),
  }));

function createEnv() {
  const store = new Map([
    [BM25_INDEX_KEY, JSON.stringify(buildBM25Index(CORPUS))],
    ['proxy:lessons', JSON.stringify({ ts: Date.now(), data: CORPUS })],
  ]);
  return {
    MCP_TOKEN: 'mcp_' + testToken('dual-floor'),
    MISAKANET_KV: {
      async get(key, type) {
        if (!store.has(key)) return null;
        const raw = store.get(key);
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) { store.set(key, value); },
      async delete(key) { store.delete(key); },
    },
  };
}

const env = createEnv();
let ip = 0;

async function search(query) {
  ip += 1;
  const response = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${env.MCP_TOKEN}`, 'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18', 'Origin': 'https://misakanet.org',
      'CF-Connecting-IP': `198.51.${Math.floor(ip / 200)}.${(ip % 200) + 1}`,
    },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_search', arguments: { query, top: 5 } } }),
  }), env);
  const body = await response.json();
  const payload = JSON.parse(body.result.content[0].text);
  return { ids: (payload.results || []).map((r) => r.id), noMatch: !!payload.no_match };
}

const RESULTS = [];
if (LIVE_CORPUS) for (const row of QUERIES) {
  const { ids, noMatch } = await search(row.query);
  const rank = ids.findIndex((id) => row.expected.includes(id));
  RESULTS.push({ ...row, ids, noMatch, hit1: rank === 0, hit3: rank >= 0 && rank < 3, rank: rank === -1 ? null : rank + 1 });
}

function tally(language) {
  const rows = RESULTS.filter((r) => r.language === language);
  return {
    rows,
    total: rows.length,
    hit1: rows.filter((r) => r.hit1).length,
    hit3: rows.filter((r) => r.hit3).length,
    missed: rows.filter((r) => !r.hit3),
  };
}

// How many corpus rows carry the CJK term of the `#2358` query — reported as a rate, never as a bare
// count (#6127). Counted here, over `CORPUS`, because that IS the set the search answered from: a
// number taken from `ls lessons/` or from a CI log would be a different denominator.
const SANDBOX_TERM = '\u6c99\u7bb1';
const SANDBOX_MENTIONS = CORPUS.filter((l) => `${l.title} ${l.description} ${l.indexText}`.includes(SANDBOX_TERM)).length;
const EN = tally('en');
const ZH = tally('zh');

// Printed on every run: the pair is the point, and a number nobody sees is a number nobody checks.
// Each line names its denominator, including the corpus size — the bench measures against whatever
// `data/lessons.json` its own branch carries, which is not the same file as `main`'s (#6127).
if (LIVE_CORPUS) {
  console.log('search floor bench — ' + MEASURED_ON);
  console.log(`  ${describeCorpus(CORPUS.length)} (this run's working tree, not main's)`);
  console.log(`  English  hit1 ${EN.hit1}/${EN.total}  hit3 ${EN.hit3}/${EN.total}  (floors ${EN_FLOOR.hit1}/${EN_FLOOR.hit3})`);
  console.log(`  CJK      hit1 ${ZH.hit1}/${ZH.total}  hit3 ${ZH.hit3}/${ZH.total}  (floors ${ZH_FLOOR.hit1}/${ZH_FLOOR.hit3})`);
  for (const row of RESULTS) {
    if (row.hit1) continue;
    console.log(`  ${row.hit3 ? 'top3 ' : row.noMatch ? 'NONE ' : 'MISS '} [${row.language}/${row.shape}] ${row.query}`);
    console.log(`         got ${JSON.stringify(row.ids.slice(0, 3))} want ${JSON.stringify(row.expected)}`);
  }
}

function corpusAwareFloorMessage(language, label, got, total, want, missed) {
  return floorMessage({ language, label, got, total, want, measuredOn: MEASURED_ON, corpusRows: CORPUS.length, missed });
}

test('the English floor does not drop', { skip: LIVE_SKIP }, () => {
  assert.ok(EN.hit1 >= EN_FLOOR.hit1, corpusAwareFloorMessage('English', 'top-1', EN.hit1, EN.total, EN_FLOOR.hit1, EN.rows.filter((r) => !r.hit1)));
  assert.ok(EN.hit3 >= EN_FLOOR.hit3, corpusAwareFloorMessage('English', 'top-3', EN.hit3, EN.total, EN_FLOOR.hit3, EN.missed));
});

test('the CJK floor does not drop', { skip: LIVE_SKIP }, () => {
  assert.ok(ZH.hit1 >= ZH_FLOOR.hit1, corpusAwareFloorMessage('CJK', 'top-1', ZH.hit1, ZH.total, ZH_FLOOR.hit1, ZH.rows.filter((r) => !r.hit1)));
  assert.ok(ZH.hit3 >= ZH_FLOOR.hit3, corpusAwareFloorMessage('CJK', 'top-3', ZH.hit3, ZH.total, ZH_FLOOR.hit3, ZH.missed));
});

test('every expected answer names a real lesson, and none is listed twice', { skip: LIVE_SKIP }, () => {
  // A guard on this data file, not on the ranking. `expected` is the set of answers the bench
  // will accept, which makes it the one place where "make the number go up" is available to
  // anyone editing a query. Three of the mechanical ways to do that are checkable: citing a slug
  // that does not exist, citing the same lesson twice so one answer looks like two, and parking
  // the only acceptable answer on a lesson the repository has not published.
  //
  // What this deliberately does NOT check is whether a real lesson actually answers the question.
  // That part is judgement, and no assertion can supply it. Read `note` on the row before
  // adding to `expected` — the one widening done here (zh-05, 2026-10-03) argues in its note why
  // the second lesson is a better answer to a generic query than the one it displaced.
  const rows = JSON.parse(
    readFileSync(new URL('../data/lessons.json', import.meta.url), 'utf8'));
  const ids = new Set(rows.map((l) => l.id));
  const statusById = new Map(rows.map((l) => [l.id, l.status]));
  for (const row of QUERIES) {
    assert.ok(row.expected.length > 0, `${row.id} lists no expected answer at all`);
    assert.equal(new Set(row.expected).size, row.expected.length,
      `${row.id} lists the same lesson more than once: ${row.expected.join(', ')}`);
    for (const id of row.expected) {
      assert.ok(ids.has(id), `${row.id} expects "${id}", which is not in the corpus`);
      // The third mechanical way to move the number (#2766). A draft lesson IS served by the
      // search path — it comes back with a `status` marker, because whether a draft should be
      // retrievable at all is still an open product question (#2270) and the worker makes the
      // fact visible rather than deciding it. So a non-published `expected` is legitimate, and
      // the danger is not the row but its *unrecorded* state: a draft can be published, renamed
      // or dropped by an editorial decision, and the quiet failure is somebody deleting the
      // query row to get the suite green. `ZH.total >= 20` below does not catch 22 becoming 21,
      // so the coverage would shrink with every test still passing. Requiring the note to name
      // the status turns that accident into a recorded decision: if you delete the lesson, this
      // failure now says which row lost its answer instead of leaving a smaller bench behind.
      const status = statusById.get(id);
      if (status && status !== 'published') {
        assert.ok(new RegExp(status, 'i').test(row.note || ''),
          `${row.id} expects "${id}", whose status is "${status}", but the row's note never says so. `
          + 'A non-published expected answer is allowed and is deliberate — the search path serves it, '
          + 'marked — but it must be written down: name the status in `note` and say what to do if the '
          + 'lesson is later published or removed.');
      }
    }
  }
});

test('both sets were actually run — a floor over an empty set cannot fail', { skip: LIVE_SKIP }, () => {
  assert.ok(EN.total >= 20, `the English set has ${EN.total} rows, expected 20`);
  assert.ok(ZH.total >= 20, `the CJK set has ${ZH.total} rows, expected 20`);
  const shapes = new Set(QUERIES.map((r) => r.shape));
  for (const shape of ['latin', 'body-only', 'cjk', 'mixed', 'two-char']) {
    assert.ok(shapes.has(shape), `the bench no longer covers the "${shape}" shape (#2357 asks for it)`);
  }
});

test('the production-measured confidently-wrong answer is gone (#2358)', { skip: LIVE_SKIP }, async () => {
  // The query #2358 records from production: on 2026-09-27 the MCP endpoint answered it with
  // `chrome-relay-browser-automation` — a lesson about driving a headless browser — because the two
  // Latin tokens decided it (the CJK half contributed no statistics). The corpus still has no landlock
  // lesson, so `no_match` is an honest answer here; an unrelated lesson is not. This is the case on the
  // *real* corpus, which the fixture in `workers/search-floor-term-space.test.mjs` cannot cover: there
  // the shape is reproduced in isolation, here it is pinned where it was measured.
  //
  // Every red carries three things it used to omit (#6127): the corpus row count, the ids returned, and
  // the collision rate of the query's CJK term *over that same corpus*. Without them a reader replays
  // the failure against their own checkout's `data/lessons.json` and gets a different answer — which is
  // what happened on 2026-12-02, when this red was measured on a branch whose file holds 1,230 rows
  // while `main`'s holds 1,200.
  const QUERY = 'wsl2 landlock 文件系统沙箱';
  const { ids, noMatch } = await search(QUERY);
  const message = (kind, topDomain) => dualFloorMessage({
    kind, query: QUERY, ids, corpusRows: CORPUS.length, mentions: SANDBOX_MENTIONS, topDomain,
  });
  assert.ok(!ids.includes('chrome-relay-browser-automation'), message('decoy', null));
  if (noMatch) return;
  const top = CORPUS.find((l) => l.id === ids[0]);
  assert.ok(top, message('missing', null));
  assert.ok(['wsl', 'linux'].includes(top.domain), message('domain', top.domain));
});

test('a body-only query is answered from the body, not the title', { skip: LIVE_SKIP }, () => {
  // The three `body-only` rows are the reason a title-only matcher cannot pass this bench: their
  // distinguishing token occurs in the lesson's body and in no title anywhere. The schema test proves
  // that about the corpus; this asserts the search actually uses it.
  for (const row of RESULTS.filter((r) => r.shape === 'body-only')) {
    assert.ok(row.hit3, `"${row.query}" (token ${JSON.stringify(row.body_only_token)}) is not found: `
      + `got ${JSON.stringify(row.ids.slice(0, 3))}, want ${JSON.stringify(row.expected)}`);
  }
});
