// Relevance-floor tests (#1527 orientation, 2026-09-12).
//
// Ranking without a floor means every query gets "the least bad" N lessons, so an
// external agent asking about something the corpus has never seen got unrelated
// hits instead of the honest no_match → intake path. That was measured on a real
// external failure surface: `misakanet_search("VISION_API_KEY env var not set")`
// answered with `user-agent-identify-bots`.
//
// These tests drive the BM25 path (worker-bm25) — the one production uses — by
// seeding a worker_search_index, and assert both directions: junk falls through to
// no_match, real queries still find their lesson.
//
// Run: node --test workers/mcp-search-relevance.test.mjs
import assert from 'node:assert/strict';
import test, { beforeEach } from 'node:test';
import worker, { resetFaqMemo, matchAnsweredQuestions } from './register-proxy-sw.js';

// The FAQ memo is module scope, so one test's answered questions would otherwise answer the
// next test's search. Reset it per test — the same reason `resetReadBurstMemo` exists.
beforeEach(() => { resetFaqMemo(); });
import { testToken } from './_test-token.mjs';

const TOKEN = testToken('relevance-floor');

// 24 synthetic docs. "hook"/"api" are corpus-ubiquitous (df 24 and 20 → not
// discriminating); "pip"/"timeout"/"dco"/"signoff" are distinctive (df ≤ 3).
function buildIndex() {
  const docs = [];
  const terms = new Map();
  const add = (term, doc, tf = 1) => {
    if (!terms.has(term)) terms.set(term, { idf: 1, docs: [] });
    terms.get(term).docs.push({ doc, tf, len: 20 });
  };
  const titles = [];
  for (let i = 0; i < 24; i++) {
    titles.push({ id: `filler-${i}`, title: `hook api error ${i}`, domain: 'ops', path: `lessons/contrib/filler-${i}.md` });
  }
  titles[0] = { id: 'pip-timeout-mirror', title: 'pip install timeout', domain: 'python', path: 'lessons/core/pip-timeout-mirror.md' };
  titles[20] = { id: 'dco-signoff', title: 'DCO sign-off failed', domain: 'git', path: 'lessons/core/dco-signoff.md' };
  titles[21] = { id: 'dco-signoff-fix', title: 'DCO signoff checklist', domain: 'git', path: 'lessons/core/dco-signoff-fix.md' };
  titles.forEach((doc, i) => docs.push(doc));

  // ubiquitous terms
  docs.forEach((_, i) => add('hook', i));
  docs.forEach((_, i) => { if (i !== 3 && i !== 7 && i !== 11 && i !== 15) add('api', i); });
  // distinctive terms
  add('pip', 0, 3); add('install', 0, 2); add('timeout', 0, 2);
  add('dco', 20); add('dco', 21); add('signoff', 20); add('signoff', 21);

  const termObject = {};
  for (const [term, data] of terms) termObject[term] = data;
  return { version: 1, docCount: docs.length, avgDocLen: 20, terms: termObject, docs };
}

// `plainFields` (#1783) is optional and defaults to null: with it, the D1-shaped
// `pip-timeout-mirror` record additionally carries the three optional structured
// fields, so a run with them differs from a run without them by exactly those keys.
function createEnv(plainFields = null) {
  const index = buildIndex();
  // The handler loads lessons before it ranks (FAQ, gap logging, fallback), so the
  // cache has to exist too — otherwise it returns "Failed to load lessons" and the
  // test would pass/fail for the wrong reason.
  const lessons = index.docs.map((doc, i) => ({
    ...doc,
    description: doc.title,
    tags: doc.domain === 'python' ? ['pip', 'network'] : ['git'],
    status: 'published',
  }));
  // The `pip-timeout-mirror` record is D1-shaped on purpose (issue #1675): D1 carries
  // the real Problem/Fix sections in `problem`/`solution`, stores `tags` as a JSON
  // *string*, has `updated` for freshness, and its rows carry the internal
  // `indexText`/`textMode` fields that must never reach a response.
  Object.assign(lessons.find(l => l.id === 'pip-timeout-mirror'), {
    problem: 'pip install times out behind a corporate proxy before the package is fetched',
    solution: 'Raise --default-timeout or use a mirror',
    tags: JSON.stringify(['pip', 'network']),
    updated: new Date().toISOString(),
    indexText: 'pip install timeout internal searchable body used to build the index',
    textMode: 'rich',
    ...(plainFields || {}),
  });
  const store = new Map([
    ['worker_search_index', JSON.stringify(index)],
    ['proxy:lessons', JSON.stringify({ ts: Date.now(), data: lessons })],
  ]);
  return {
    MCP_TOKEN: TOKEN,
    MCP_VERSION: 'relevance-floor-test',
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

function searchRequest(query, args = {}) {
  return new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      'CF-Connecting-IP': '198.51.100.' + (Math.floor(Math.random() * 200) + 1),
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_search', arguments: { query, ...args } },
    }),
  });
}

async function search(query, args = {}) {
  const resp = await worker.fetch(searchRequest(query, args), createEnv());
  assert.equal(resp.status, 200);
  const body = await resp.json();
  assert.equal(body.error, undefined, JSON.stringify(body.error));
  return JSON.parse(body.result.content[0].text);
}

test('the BM25 index path is the one under test', async () => {
  const result = await search('pip install timeout');
  assert.equal(result.source, 'worker-bm25', 'test must exercise the production path');
});

test('a real query still finds its lesson', async () => {
  const result = await search('pip install timeout');
  assert.equal(result.no_match, undefined);
  assert.ok(result.results.length >= 1);
  assert.equal(result.results[0].id, 'pip-timeout-mirror');
});

test('a query of corpus-ubiquitous words returns no_match instead of the least-bad docs', async () => {
  // "hook api" appears in nearly every doc: matching it means nothing. Before the
  // floor this returned filler lessons; now it is an honest miss with intake guidance.
  const result = await search('hook api');
  assert.equal(result.no_match, true, JSON.stringify(result.results));
  assert.deepEqual(result.results, []);
  assert.match(result.suggestion, /misakanet_submit_intake/);
  assert.equal(result.intake.args.error, 'hook api');
});

test('a query whose distinctive words are absent returns no_match', async () => {
  // The measured external case: nothing in the corpus is about this, and the only
  // overlapping words are ubiquitous ones.
  const result = await search('visionkey hook api');
  assert.equal(result.no_match, true, JSON.stringify(result.results));
  assert.deepEqual(result.results, []);
});

test('a mixed query still reaches the distinctive lesson', async () => {
  // Two ubiquitous words plus two distinctive ones must not be thrown away with
  // the junk: the floor is "at least one informative term", not "all terms".
  const result = await search('hook api dco signoff');
  assert.equal(result.no_match, undefined);
  const ids = result.results.map(r => r.id);
  assert.ok(ids.includes('dco-signoff'), JSON.stringify(ids));
  assert.ok(!ids.some(id => id.startsWith('filler-')), `filler leaked in: ${JSON.stringify(ids)}`);
});

test('a single distinctive word is enough for a one-word query', async () => {
  const result = await search('timeout');
  assert.equal(result.no_match, undefined);
  assert.equal(result.results[0].id, 'pip-timeout-mirror');
});

test('a single ubiquitous word is not', async () => {
  const result = await search('hook');
  assert.equal(result.no_match, true, JSON.stringify(result.results));
});

// ── lesson hits must carry content, not just an id (issue #1675) ──────────────
// The BM25 branch projects hits from the index, which stores only
// {id, title, domain, path, len}. Before the enrichment step every lesson hit
// therefore arrived with an empty `problem`, `fix`, `tags`, `evidence_level` and
// `freshness` — 35 of 35 sampled hits on 2026-09-13 — so an agent could not tell
// whether a hit was relevant without calling misakanet_get_lesson for each one.

test('a lesson hit carries a non-empty problem at the default detail', async () => {
  const result = await search('pip install timeout');
  const hit = result.results[0];
  assert.equal(hit.id, 'pip-timeout-mirror');
  assert.ok(hit.problem && hit.problem.length > 0, `problem was empty: ${JSON.stringify(hit)}`);
  assert.match(hit.problem, /times out behind a corporate proxy/);
  assert.notEqual(hit.title, hit.id, 'title must be the human title, not the slug');
  assert.notEqual(hit.freshness, 'unknown', 'the record has `updated`, so freshness must resolve');
});

test('detail=summary carries fix and array tags from a D1-shaped record', async () => {
  const result = await search('pip install timeout', { detail: 'summary' });
  const hit = result.results[0];
  assert.equal(hit.domain, 'python');
  assert.equal(hit.fix, 'Raise --default-timeout or use a mirror', 'fix must come from D1 `solution`');
  assert.deepEqual(hit.tags, ['pip', 'network'], 'sqlite stores tags as a JSON string; results must not');
});

test('enrichment never leaks the internal searchable body', async () => {
  for (const detail of ['compact', 'summary', 'full']) {
    const result = await search('pip install timeout', { detail });
    const hit = result.results[0];
    assert.equal(hit.indexText, undefined, `indexText leaked at detail=${detail}`);
    assert.equal(hit.textMode, undefined, `textMode leaked at detail=${detail}`);
  }
});

test('every returned lesson hit has a non-empty problem (the AC of #1675)', async () => {
  const queries = ['pip install timeout', 'hook api dco signoff', 'timeout'];
  for (const query of queries) {
    const result = await search(query, { detail: 'summary' });
    for (const hit of result.results) {
      assert.ok(hit.problem && hit.problem.length > 0,
        `empty problem for ${hit.id} on ${JSON.stringify(query)}: ${JSON.stringify(hit)}`);
    }
  }
});

// ── the D1 path, through the real row shaping ─────────────────────────────────
// Production reads D1 (the GitHub snapshot is only the fallback), and
// `fetchLessonsFromD1` deliberately builds a *public* row: `description` is the
// summary and `indexText` is the internal searchable body that must never leave the
// worker. The Problem/Fix sections therefore need their own bounded snippets — the
// shaping exposed neither, which is how lesson hits ended up with nothing to read
// (#1675) even though the columns were populated all along.
// `plainFields` (#1783): the raw `frontmatter` column (see workers/d1/schema.sql and
// scripts/sync_lessons_to_d1.py) is where the three optional structured fields come
// from on the D1 path, so the parameter seeds it on the one row the query hits.
function createD1Env(plainFields = null, questionRows = []) {
  const index = buildIndex();
  const rows = index.docs.map((doc) => ({
    ...doc,
    status: 'published',
    tags: JSON.stringify(['pip', 'network']), // sqlite: tags are a JSON *string*
    updated: '2026-09-15',
    created: '2026-09-01',
    summary: '',
    root_cause: '',
    verification: '',
    problem: doc.id === 'pip-timeout-mirror'
      ? 'pip install times out behind a corporate proxy before the package is fetched'
      : 'unrelated problem text',
    solution: doc.id === 'pip-timeout-mirror' ? 'Raise --default-timeout or use a mirror' : '',
    ...(plainFields && doc.id === 'pip-timeout-mirror'
      ? { frontmatter: JSON.stringify(plainFields) }
      : {}),
  }));
  const d1 = {
    prepare(sql = '') {
      const stmt = {
        _bound: null,
        bind(...args) { stmt._bound = args; return stmt; },
        async all() {
          if (String(sql).includes('questions')) return { results: questionRows };
          return { results: rows };
        },
        async run() { return { success: true }; },
      };
      return stmt;
    },
  };
  const store = new Map([['worker_search_index', JSON.stringify(index)]]);
  return {
    MCP_TOKEN: TOKEN,
    MISAKANET_D1: d1,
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

test('the D1 row shaping exposes problem and fix and still hides the searchable body', async () => {
  const resp = await worker.fetch(
    searchRequest('pip install timeout', { detail: 'summary' }), createD1Env());
  assert.equal(resp.status, 200);
  const body = await resp.json();
  const result = JSON.parse(body.result.content[0].text);
  const hit = result.results.find(r => r.id === 'pip-timeout-mirror');
  assert.ok(hit, `pip lesson missing from ${JSON.stringify(result.results.map(r => r.id))}`);
  assert.match(hit.problem, /times out behind a corporate proxy/,
    'the Problem section must reach the hit, not the summary prefix');
  assert.equal(hit.fix, 'Raise --default-timeout or use a mirror');
  assert.deepEqual(hit.tags, ['pip', 'network'], 'tags must be parsed from the sqlite JSON string');
  assert.equal(hit.indexText, undefined, 'indexText must never leave the worker');
  assert.notEqual(hit.title, hit.id, 'title must be the human title');
});

// ── optional structured fields: summary_plain / trigger / verify (#1783) ──────
// Three optional frontmatter fields (docs/maintainer/lesson-fields.md):
// `summary_plain` (one plain-language sentence a model can repeat verbatim),
// `trigger` (the short fragment an agent should search with) and `verify` (a
// checkable pass/fail criterion). Two properties matter, and both are about the
// projection this file already guards (`compactResult` / `summaryResult` /
// `applyDetailLevel`, reached through the BM25 path production uses):
//
//   1. a lesson that carries none of them must serialize *exactly* as before — same
//      keys, same order, same compact string: byte-identical, not merely compatible;
//   2. a lesson that carries them gets them back, from both corpus sources — the KV
//      snapshot and the D1 row shaping, where they come out of the raw `frontmatter`
//      column.

const PLAIN_FIELDS = {
  summary_plain: '公司网络里装不上 Python 包，是因为下载源要先换成公司内部的镜像。',
  trigger: 'pip install timeout behind proxy',
  verify: 'pip install -v httpie 退出码为 0',
};

async function searchIn(env, query, args = {}) {
  const resp = await worker.fetch(searchRequest(query, args), env);
  assert.equal(resp.status, 200);
  const body = await resp.json();
  assert.equal(body.error, undefined, JSON.stringify(body.error));
  return JSON.parse(body.result.content[0].text);
}

test('a lesson without the structured fields keeps the exact legacy search shape (#1783)', async () => {
  // Key order first: "additive" means appended when present, never reordered.
  const compact = await searchIn(createEnv(), 'pip install timeout', { detail: 'compact' });
  assert.deepEqual(Object.keys(compact.results[0]),
    ['id', 'title', 'problem', 'freshness', 'evidence_level', 'score', 'rank', 'rank_score', 'kind']);
  const summary = await searchIn(createEnv(), 'pip install timeout', { detail: 'summary' });
  assert.deepEqual(Object.keys(summary.results[0]),
    ['id', 'title', 'problem', 'freshness', 'evidence_level', 'score', 'rank', 'rank_score', 'domain', 'tags', 'fix', 'kind']);

  // Then bytes: this record's `updated` is "now", so `freshness` is stable and the
  // whole compact hit can be compared as the exact string it produced pre-#1783.
  //
  // Changed 2026-10-04 (#2790): the compact shape now carries `score`, so the byte string includes
  // `"score":4.52` between `evidence_level` and `kind`. Deliberate and additive — `MCP_TOOLS` already
  // described every result as carrying a score, and compact, the default tier, was the one that did
  // not. The property this test exists to protect is #1783's: the *structured* fields do not grow on
  // a record that lacks them, and the key order is still append-only. Both still hold; a future silent
  // field addition is what the byte string is there to catch.
  assert.equal(
    JSON.stringify(compact.results[0]),
    '{"id":"pip-timeout-mirror","title":"pip install timeout",'
    + '"problem":"pip install times out behind a corporate proxy before the package is fetched",'
    + '"freshness":"recent","evidence_level":"","score":4.52,"rank":1,"rank_score":4.52381,"kind":"lessons"}',
  );

  // Same property on the D1 path (the shaping production actually serves), and for
  // every detail level: no key appears that was not there before.
  for (const detail of ['compact', 'summary', 'full']) {
    const result = await searchIn(createD1Env(), 'pip install timeout', { detail });
    const hit = result.results.find(r => r.id === 'pip-timeout-mirror');
    assert.ok(hit, `pip lesson missing at detail=${detail}`);
    for (const field of Object.keys(PLAIN_FIELDS)) {
      assert.equal(hit[field], undefined,
        `detail=${detail} grew a ${field} key on a lesson that does not carry it`);
    }
  }
});

test('a lesson with the structured fields carries them through the projection (#1783)', async () => {
  // KV snapshot: compact is the ~80-token tier, so it carries `summary_plain` only —
  // the one field the rules block tells the model to repeat to the user verbatim.
  const compact = await searchIn(createEnv(PLAIN_FIELDS), 'pip install timeout', { detail: 'compact' });
  assert.equal(compact.results[0].summary_plain, PLAIN_FIELDS.summary_plain);
  assert.equal(compact.results[0].trigger, undefined, 'compact must stay the small tier');
  assert.deepEqual(Object.keys(compact.results[0]),
    ['id', 'title', 'problem', 'freshness', 'evidence_level', 'score', 'rank', 'rank_score', 'summary_plain', 'kind']);

  const summary = await searchIn(createEnv(PLAIN_FIELDS), 'pip install timeout', { detail: 'summary' });
  const summaryHit = summary.results[0];
  assert.equal(summaryHit.summary_plain, PLAIN_FIELDS.summary_plain);
  assert.equal(summaryHit.trigger, PLAIN_FIELDS.trigger);
  assert.equal(summaryHit.verify, PLAIN_FIELDS.verify);
  assert.deepEqual(Object.keys(summaryHit),
    ['id', 'title', 'problem', 'freshness', 'evidence_level', 'score', 'rank', 'rank_score', 'summary_plain',
      'domain', 'tags', 'fix', 'trigger', 'verify', 'kind']);

  const full = await searchIn(createEnv(PLAIN_FIELDS), 'pip install timeout', { detail: 'full' });
  const fullHit = full.results[0];
  for (const [field, value] of Object.entries(PLAIN_FIELDS)) {
    assert.equal(fullHit[field], value, `detail=full lost ${field}`);
  }

  // D1 path: the fields come out of the raw `frontmatter` column.
  const d1 = await searchIn(createD1Env(PLAIN_FIELDS), 'pip install timeout', { detail: 'summary' });
  const d1Hit = d1.results.find(r => r.id === 'pip-timeout-mirror');
  assert.equal(d1Hit.summary_plain, PLAIN_FIELDS.summary_plain);
  assert.equal(d1Hit.trigger, PLAIN_FIELDS.trigger);
  assert.equal(d1Hit.verify, PLAIN_FIELDS.verify);
  // …and the internal blob those fields are extracted from still never leaves.
  assert.equal(d1Hit.frontmatter, undefined, 'the raw frontmatter column must not be echoed');
});


// ── FAQ domain filtering (#1743) ──────────────────────────────────────────────
// Domain narrowing in misakanet_search must filter FAQ entries as well as lessons:
// a query with domain=ops or domain=contrib (retired/absent domains) or domain=meta
// must not return FAQ items whose domain is 'faq' (or an unrelated domain).

test('matchAnsweredQuestions respects domain filtering (#1743)', () => {
  const faqRows = [
    { issue_number: 1362, problem: 'how to handle GitHub rate limits on runners', answer: 'Use auth tokens', domain: 'faq' },
    { issue_number: 1364, problem: 'how to handle GitHub rate limits on runners in python', answer: 'Use tenacity', domain: 'python' },
  ];

  // No domain filter: both match
  const all = matchAnsweredQuestions(faqRows, 'how to handle GitHub rate limits on runners', 'compact', 10);
  assert.equal(all.length, 2);
  // FAQ scores must stay in the lesson band; the 80-sample audit found FAQ
  // values of 40-60 pushing real lessons out when a client sorted by score.
  assert.ok(all.every((hit) => hit.score <= 20), JSON.stringify(all.map((hit) => hit.score)));

  // domain=faq: only the faq domain row matches
  const faqOnly = matchAnsweredQuestions(faqRows, 'how to handle GitHub rate limits on runners', 'compact', 10, 'faq');
  assert.equal(faqOnly.length, 1);
  assert.equal(faqOnly[0].id, 'faq-issue-1362');

  // domain=python: only the python domain row matches
  const pythonOnly = matchAnsweredQuestions(faqRows, 'how to handle GitHub rate limits on runners', 'compact', 10, 'python');
  assert.equal(pythonOnly.length, 1);
  assert.equal(pythonOnly[0].id, 'faq-issue-1364');

  // domain=ops or domain=contrib: neither row matches
  const ops = matchAnsweredQuestions(faqRows, 'how to handle GitHub rate limits on runners', 'compact', 10, 'ops');
  assert.equal(ops.length, 0);
  const contrib = matchAnsweredQuestions(faqRows, 'how to handle GitHub rate limits on runners', 'compact', 10, 'contrib');
  assert.equal(contrib.length, 0);
});

test('misakanet_search does not return domain-mismatched FAQ entries (#1743)', async () => {
  const faqRows = [{
    issue_number: 1362,
    problem: 'docker exit code 137 out of memory container crash',
    answer: 'Increase container memory limit or decrease heap allocation.',
    issue_url: 'https://github.com/x/issues/1362',
    domain: 'faq',
  }];
  const env = createD1Env(null, faqRows);

  // Without domain filter, FAQ hit is present
  const noDomain = await searchIn(env, 'docker exit code 137');
  const foundInAll = (noDomain.results || []).find((r) => r.id === 'faq-issue-1362');
  assert.ok(foundInAll, 'FAQ hit should be returned when no domain filter is provided');

  // With domain=ops (retired domain, mismatched), FAQ hit is NOT returned
  const withOps = await searchIn(env, 'docker exit code 137', { domain: 'ops' });
  const foundInOps = (withOps.results || []).find((r) => r.id === 'faq-issue-1362');
  assert.equal(foundInOps, undefined, 'FAQ entry must not be returned when query domain does not match');

  // With domain=contrib (retired domain, mismatched), FAQ hit is NOT returned
  const withContrib = await searchIn(env, 'docker exit code 137', { domain: 'contrib' });
  const foundInContrib = (withContrib.results || []).find((r) => r.id === 'faq-issue-1362');
  assert.equal(foundInContrib, undefined, 'FAQ entry must not be returned for domain=contrib');

  // With domain=faq (matching), FAQ hit IS returned
  const withFaq = await searchIn(env, 'docker exit code 137', { domain: 'faq' });
  const foundInFaq = (withFaq.results || []).find((r) => r.id === 'faq-issue-1362');
  assert.ok(foundInFaq, 'FAQ hit should be returned when domain=faq matches');
});

// ── hosted evidence_label + E0/E1 auto_apply guardrail (#6768, aligned with #6780) ──
// The hosted response appends `evidence_label` and `auto_apply` to results that carry an evidence
// level, using the same labels and E2 floor as the local FTS5/hook payloads. Existing fields stay
// untouched and a row without an evidence level keeps the exact legacy shape above.

test('hosted search appends evidence_label and auto_apply:false for E0/E1 (#6768)', async () => {
  const cases = [
    ['E0', 'Contributor self-reported', false],
    ['E1', 'Maintainer reviewed', false],
    ['e2', 'Local smoke reproduced', true],
    ['E3', 'Sandbox / CI verified recovery', true],
    ['E4', 'Reused by distinct clients (observed)', true],
    ['bogus', 'Contributor self-reported', false],
  ];
  const legacy = await searchIn(createEnv(), 'pip install timeout', { detail: 'compact' });
  for (const [level, label, autoApply] of cases) {
    const result = await searchIn(createEnv({ evidence_level: level }), 'pip install timeout', {
      detail: 'compact',
    });
    const hit = result.results[0];
    assert.equal(hit.evidence_level, level, 'the existing evidence_level field must stay untouched');
    assert.equal(hit.evidence_label, label, level);
    assert.equal(hit.auto_apply, autoApply, level);
    assert.deepEqual(Object.keys(hit), [
      'id', 'title', 'problem', 'freshness', 'evidence_level', 'score', 'rank', 'rank_score', 'kind',
      'evidence_label', 'auto_apply',
    ]);
    // The pre-existing fields keep their values byte-for-byte; only the two new keys are appended.
    // `evidence_level` itself is the input fixture's declared level, and `kind` is the existing
    // evidence-intent classifier's output (`E2`+ routes to `evidence`, `E0`/`E1` to `lessons`).
    for (const key of ['id', 'title', 'problem', 'freshness', 'score']) {
      assert.equal(hit[key], legacy.results[0][key], `${level} changed legacy field ${key}`);
    }
    assert.equal(hit.kind, autoApply ? 'evidence' : 'lessons', `${level} kind`);
  }
  assert.equal(
    JSON.stringify((await searchIn(createEnv(), 'pip install timeout', { detail: 'summary' })).results[0]),
    JSON.stringify({
      id: 'pip-timeout-mirror',
      title: 'pip install timeout',
      problem: 'pip install times out behind a corporate proxy before the package is fetched',
      freshness: 'recent',
      evidence_level: '',
      score: 4.52,
      rank: 1,
      rank_score: 4.52381,
      domain: 'python',
      tags: ['pip', 'network'],
      fix: 'Raise --default-timeout or use a mirror',
      kind: 'related',
    }),
    'a row with no evidence level keeps the exact legacy projection',
  );
});

test('hosted search evidence fields survive summary, full and the D1 path (#6768)', async () => {
  for (const detail of ['summary', 'full']) {
    const result = await searchIn(createEnv({ evidence_level: 'E1' }), 'pip install timeout', { detail });
    const hit = result.results[0];
    assert.equal(hit.evidence_label, 'Maintainer reviewed', detail);
    assert.equal(hit.auto_apply, false, detail);
  }
  const d1 = await searchIn(createD1Env({ evidence_level: 'E2' }), 'pip install timeout', {
    detail: 'summary',
  });
  const d1Hit = d1.results.find((r) => r.id === 'pip-timeout-mirror');
  assert.ok(d1Hit, 'pip lesson missing from the D1 path');
  assert.equal(d1Hit.evidence_level, 'E2');
  assert.equal(d1Hit.evidence_label, 'Local smoke reproduced');
  assert.equal(d1Hit.auto_apply, true);
});
