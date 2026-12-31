// The BM25 index must be maintained without a human or a secret (#1622 follow-up,
// 2026-09-12).
//
// Production reported `GET /api/search-index` → {"available": false}: the index was
// supposed to arrive via scripts/build_worker_index.py + POST /api/search-index with
// an X-Sync-Token, but no workflow ran either script and the repo has no SYNC_TOKEN
// secret — so every search fell back to the naive matcher, which is why external
// queries got unrelated lessons. These tests pin the replacement: the worker builds
// the index itself in its cron, and once it exists, search actually uses it.
//
// Run: node --test workers/bm25-index-refresh.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { LIVE_SKIP } from './_live-corpus.mjs';
import worker, {
  buildBM25Index,
  refreshSearchIndex,
  BM25_INDEX_KEY,
  storeGet,
  readStoredIndex,
  TERM_POSTINGS_META_KEY,
  createD1TermPostingsStore,
  loadTermPostingsIndexFromStore,
  unpackTermPostingsMeta,
} from './register-proxy-sw.js';
import { withKvStore } from './_test-kv-store.mjs';
import { testToken } from './_test-token.mjs';

// One token for the file: createEnv() hands it to the worker, the requests below
// send it back in the Authorization header.
const TOKEN = testToken('bm25-refresh');

const LESSONS = [
  { id: 'pip-timeout-mirror', title: 'pip install timeout', domain: 'python', tags: ['pip', 'network'],
    path: 'lessons/core/pip-timeout-mirror.md',
    summary: 'pip install times out on slow networks; use a mirror.',
    preview: 'Set index-url to a mirror and raise the timeout when the corporate proxy is slow.' },
  { id: 'dco-signoff', title: 'DCO sign-off failed', domain: 'git', tags: ['github', 'dco'],
    path: 'lessons/core/dco-signoff.md',
    summary: 'GitHub requires DCO sign-off on commits.',
    preview: 'A missing Signed-off-by trailer makes the DCO check fail and block the merge.' },
  { id: 'k8s-137', title: 'Kubernetes CrashLoopBackOff debugging', domain: 'ops', tags: ['k8s'],
    path: 'lessons/contrib/k8s-137.md',
    summary: 'Container terminates with exit code 137 under memory pressure.',
    preview: 'kubectl describe shows OOMKilled; raise the memory limit or fix the leak.' },
];


// The index is stored gzipped+base64 in one row (see INDEX_ENCODING in the worker), so "what is in
// storage" and "what search reads" are no longer the same bytes. Tests read it the way production
// does — through the worker's own reader — and only reach for the raw row when asserting the format
// itself.
async function storedIndex(env) {
  return await readStoredIndex(env);
}

function createEnv(lessons = LESSONS) {
  const store = new Map([
    ['proxy:lessons', JSON.stringify({ ts: Date.now(), data: lessons })],
  ]);
  return {
    MCP_TOKEN: TOKEN,
    MISAKANET_KV: {
      async get(key, type) {
        if (!store.has(key)) return null;
        const raw = store.get(key);
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) { store.set(key, value); },
      async delete(key) { store.delete(key); },
    },
    _store: store,
  };
}

function searchRequest(query) {
  return new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      'CF-Connecting-IP': '198.51.100.' + (Math.floor(Math.random() * 200) + 1),
    },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_search', arguments: { query, top: 3 } } }),
  });
}

async function search(env, query) {
  const resp = await worker.fetch(searchRequest(query), env);
  const body = await resp.json();
  assert.equal(body.error, undefined, JSON.stringify(body.error));
  return JSON.parse(body.result.content[0].text);
}

test('production starts without an index — the state this fixes', async () => {
  const env = createEnv();
  const result = await search(env, 'pip install timeout');
  assert.equal(result.source, 'worker-search', 'the naive fallback is the pre-cron state');
  assert.equal(await storeGet(env, BM25_INDEX_KEY, 'json'), null);
});

test('the refresh builds and stores a usable index', async () => {
  const env = createEnv();
  const first = await refreshSearchIndex(env);
  assert.equal(first.refreshed, true, JSON.stringify(first));
  assert.equal(first.docCount, LESSONS.length);

  const stored = await storedIndex(env);
  assert.equal(stored.version, 1);
  assert.equal(stored.docCount, LESSONS.length);
  assert.ok(stored.built_at, 'built_at makes the next refresh a no-op until it is old');
  assert.equal(stored.docs.length, LESSONS.length);
  // The search contract: terms carry df/idf and per-doc postings.
  const timeout = stored.terms.timeout;
  assert.ok(timeout && timeout.df >= 1 && typeof timeout.idf === 'number');
  assert.ok(timeout.docs[0].doc >= 0 && timeout.docs[0].tf >= 1 && timeout.docs[0].len > 0);
});

// The published index is the only place `b` comes from — the ranker reads it off the index, so a
// change here silently re-scores every query. Pinned because it WAS changed on a measurement
// (2026-11-06, b 0.75 → 0.5: benchmark hit@1 128 → 134, hit@3 154 → 158; the two named queries the
// handoff listed moved from rank 2 to rank 1), and an unpinned constant is how it drifts back.
test('the index carries the measured length-normalisation parameter', () => {
  const index = buildBM25Index(LESSONS);
  assert.equal(index.b, 0.5);
  assert.equal(index.k1, 1.5);
});

// The ranker reads k1/b off the *stored* index, and none of the other freshness signals can see a
// parameter change: docCount, textMode and textVersion are all equal across it. Without this check
// the new value idles for up to BM25_INDEX_MAX_AGE_MS (20h) — the same trap INDEX_TEXT_VERSION
// documents for the text shape.
test('an index built with the old b is rebuilt, not trusted for 20 hours', async () => {
  const env = createEnv();
  env._store.set(BM25_INDEX_KEY, JSON.stringify(buildBM25Index(LESSONS, { b: 0.75 })));
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  const stored = await storedIndex(env);
  assert.equal(stored.b, 0.5);
});

test('once built, search uses the BM25 path', async () => {
  const env = createEnv();
  await refreshSearchIndex(env);

  const result = await search(env, 'pip install timeout');
  assert.equal(result.source, 'worker-bm25', 'the cron-built index must be what search uses');
  assert.equal(result.results[0].id, 'pip-timeout-mirror');

  const bodyQuery = await search(env, 'kubectl oomkilled memory limit');
  assert.equal(bodyQuery.source, 'worker-bm25');
  assert.ok(bodyQuery.results.some(r => r.id === 'k8s-137'),
    `body-only text must be findable: ${JSON.stringify(bodyQuery.results)}`);
});

// Regression (2026-09-12): the internal lesson load called fetchLessonsFromD1()
// with no filters, so its `parseInt(filters.limit, 10) || 100` fallback applied
// and search only ever saw the 100 most recently updated lessons. Production's
// own index reported docCount 100 against a 384-lesson corpus, and lessons
// outside that window were unfindable over MCP while a local search over the
// full corpus found them. These two tests fail if the limit comes back.
function createLimitedD1(rows) {
  const ordered = [...rows].sort((a, b) => String(b.updated).localeCompare(String(a.updated)));
  return {
    prepare(sql) {
      const limit = Number(/LIMIT (\d+)/.exec(sql)?.[1] || 100);
      const stmt = {
        bind() { return stmt; },
        async all() {
          return {
            results: ordered.slice(0, limit).map(r => ({ ...r, tags: JSON.stringify(r.tags || []) })),
          };
        },
        async run() { return { success: true }; },
      };
      return stmt;
    },
  };
}

// 150 lessons: the newest 100 are filler, the 3 oldest carry unique vocabulary
// that only exists below the old 100-row cut.
const NEWEST = 'zulu';
const OLDEST = 'quokka';
const MANY = [
  ...Array.from({ length: 147 }, (_, i) => ({
    id: `filler-${i}`, title: `filler lesson ${i}`, domain: 'python', status: 'published',
    tags: ['filler'], path: `lessons/core/filler-${i}.md`,
    summary: `filler body ${NEWEST}`, updated: `2026-08-${String((i % 28) + 1).padStart(2, '0')}`,
    created: 'c', synced_at: '2026-09-12 15:38:00',
  })),
  {
    id: 'old-quokka-lesson', title: 'obscure quokka failure', domain: 'ops', status: 'published',
    tags: ['obscure'], path: 'lessons/contrib/old-quokka-lesson.md',
    summary: `the ${OLDEST} symptom only appears in this ancient note`,
    updated: '2024-01-01', created: 'c', synced_at: '2026-09-12 15:38:00',
  },
];

function createD1Env(rows, d1 = createLimitedD1(rows)) {
  const env = createEnv([]);
  // The durable store is D1-first since #2116, so the stub has to be able to hold `kv_store`
  // rows: a permissive stub answered `SELECT value FROM kv_store` with lesson rows, which made the
  // index look published while nothing was stored (7 tests failed on exactly that).
  env.MISAKANET_D1 = withKvStore(d1);
  env._store.clear(); // start with a cold proxy cache so the D1 path is exercised
  return env;
}

// D1 stand-in that only accepts the columns it really has and only returns the
// columns a query asked for — the same way the deployed table behaves, so a lean
// SELECT cannot accidentally leak the body text a rich test depends on.
const D1_COLUMNS = ['id', 'title', 'domain', 'status', 'tags', 'path', 'summary',
                    'problem', 'root_cause', 'solution', 'verification', 'updated', 'created'];
function createColumnAwareD1(rows, { columns = D1_COLUMNS } = {}) {
  const ordered = [...rows].sort((a, b) => String(b.updated || '').localeCompare(String(a.updated || '')));
  return {
    prepare(sql) {
      const selected = (/^SELECT (.+?)\s+FROM/s.exec(sql)?.[1] || '')
        .split(',').map(c => c.trim()).filter(Boolean);
      const missing = selected.filter(c => !columns.includes(c));
      const isSyncStamp = /MAX\(synced_at\)/i.test(sql);
      const stmt = {
        bind() { return stmt; },
        async all() {
          if (isSyncStamp) {
            const stamps = ordered.map(r => r.synced_at).filter(Boolean).sort();
            return { results: [{ last: stamps[stamps.length - 1] || null }] };
          }
          if (missing.length) throw new Error(`D1_ERROR: no such column: ${missing[0]}`);
          const limit = Number(/LIMIT (\d+)/.exec(sql)?.[1] || 100);
          return {
            results: ordered.slice(0, limit).map(r => {
              const out = {};
              for (const c of selected) {
                out[c] = c === 'tags' ? JSON.stringify(r.tags || []) : (r[c] ?? '');
              }
              return out;
            }),
          };
        },
        async run() { return { success: true }; },
      };
      return stmt;
    },
  };
}

// The body text lives in the D1 sections the lean projection never selected.
const BODY_ONLY = 'OOMKilled';
const RICH = [
  { id: 'rich-k8s', title: 'pod keeps restarting', domain: 'ops', status: 'published',
    tags: ['k8s'], path: 'lessons/contrib/rich-k8s.md', summary: 'a container restarts over and over',
    problem: 'the pod shows CrashLoopBackOff within a minute of starting',
    root_cause: `the container is killed as ${BODY_ONLY}; the limit is too low`,
    solution: 'raise resources.limits.memory or fix the leak', verification: 'watch the pod for an hour',
    updated: '2026-09-01', created: 'c' },
  { id: 'rich-other', title: 'unrelated lesson', domain: 'git', status: 'published',
    tags: ['git'], path: 'lessons/core/rich-other.md', summary: 'about rebasing',
    problem: 'rebase conflicts', root_cause: 'diverged branches', solution: 'rebase onto the upstream',
    verification: 'push again', updated: '2026-09-02', created: 'c' },
];

test('the internal load asks D1 for the lesson body, not just the summary', async () => {
  const env = createD1Env(RICH, createColumnAwareD1(RICH));
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.equal(result.textMode, 'rich',
    'the index is built from summary-only text without the rich projection');

  const stored = await storedIndex(env);
  assert.equal(stored.textMode, 'rich');

  const hit = await search(env, `${BODY_ONLY} memory limit too low`);
  assert.ok(hit.results.some(r => r.id === 'rich-k8s'),
    `root_cause text must be searchable: ${JSON.stringify(hit.results)}`);
});

test('the public lesson list keeps the lean projection', async () => {
  const env = createD1Env(RICH, createColumnAwareD1(RICH));
  const resp = await worker.fetch(new Request('https://misakanet.org/api/lessons'), env);
  assert.equal(resp.status, 200);
  const payload = await resp.json();
  const body = JSON.stringify(payload);
  assert.ok(!body.includes(BODY_ONLY),
    'the public API must not start shipping whole lesson bodies to anonymous callers');
  assert.ok(!body.includes('indexText'),
    'indexText is internal: it feeds the index and the matcher, not responses');
  const row = payload.find(r => r.id === 'rich-k8s');
  assert.equal(row.description, String(RICH[0].summary).slice(0, 400),
    'the listing keeps the summary even when the body is loaded for search');
});

test('a lean index is rebuilt once body text is available', async () => {
  const env = createD1Env(RICH, createColumnAwareD1(RICH));
  const leanIndex = buildBM25Index(RICH.map(l => ({
    id: l.id, title: l.title, domain: l.domain, tags: l.tags,
    description: String(l.summary || '').slice(0, 400),
  })), { textMode: 'lean' });
  await env.MISAKANET_KV.put(BM25_INDEX_KEY, JSON.stringify({
    ...leanIndex, built_at: new Date().toISOString(),
  }));

  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true,
    `a lean-text index must not be trusted once the body is available: ${JSON.stringify(result)}`);
  assert.equal(result.textMode, 'rich');
});

test('a D1 deployment without the body columns still builds an index', async () => {
  const leanColumns = D1_COLUMNS.filter(c => !['root_cause', 'solution', 'verification'].includes(c));
  const env = createD1Env(RICH, createColumnAwareD1(RICH, { columns: leanColumns }));
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true,
    `the rich query must degrade instead of failing the build: ${JSON.stringify(result)}`);
  assert.equal(result.docCount, RICH.length);
  assert.equal(result.textMode, 'lean');
});

test('GET /api/search-index reports the text mode it built with', async () => {
  const env = createD1Env(RICH, createColumnAwareD1(RICH));
  await refreshSearchIndex(env);
  const resp = await worker.fetch(new Request('https://misakanet.org/api/search-index'), env);
  const data = await resp.json();
  assert.equal(data.available, true);
  assert.equal(data.textMode, 'rich');
  assert.equal(data.docCount, RICH.length);
});


test('the internal lesson load asks D1 for the whole corpus, not one page', async () => {
  const env = createD1Env(MANY);
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.equal(result.docCount, MANY.length,
    'a 100-row limit silently shrank the index to the newest 100 lessons');

  const stored = await storedIndex(env);
  assert.equal(stored.docCount, MANY.length);
  assert.equal(stored.docs.length, MANY.length);
});

test('a lesson outside the newest-100 window is still findable', async () => {
  const env = createD1Env(MANY);
  await refreshSearchIndex(env);

  const hit = await search(env, `${OLDEST} symptom ancient lesson`);
  assert.equal(hit.source, 'worker-bm25');
  assert.ok(hit.results.some(r => r.id === 'old-quokka-lesson'),
    `the oldest lesson must be indexed too: ${JSON.stringify(hit.results)}`);
});

test('a stored index built from a truncated corpus is rebuilt, not trusted', async () => {
  const env = createD1Env(MANY);
  // Simulate the state production was in: a "fresh" index whose docCount does
  // not match the corpus, which the age check alone would have kept for 20h.
  const stale = buildBM25Index(MANY.slice(0, 100));
  await env.MISAKANET_KV.put(BM25_INDEX_KEY, JSON.stringify({
    ...stale, built_at: new Date().toISOString(),
  }));

  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, `docCount mismatch must force a rebuild: ${JSON.stringify(result)}`);
  assert.equal(result.docCount, MANY.length);
});

test('a fresh index is not rebuilt', async () => {
  const env = createEnv();
  await refreshSearchIndex(env);
  const again = await refreshSearchIndex(env);
  assert.equal(again.refreshed, false, JSON.stringify(again));
  assert.equal(again.reason, 'fresh', JSON.stringify(again));
  // The "fresh" verdict carries the two counts it compared, because that comparison is what a frozen
  // index gets diagnosed with: `docCount` (published) vs `corpusCount` (seen). A "fresh" verdict where
  // those disagree would be a bug in the comparison, not a healthy index.
  assert.equal(again.docCount, LESSONS.length, JSON.stringify(again));
  assert.equal(again.corpusCount, LESSONS.length, JSON.stringify(again));
});

test('a rebuild drops the isolate-level index memo', async () => {
  // loadBM25Index memoizes the index for 5 minutes in the isolate. That memo
  // made this file's own tests disagree with each other (a search after a
  // rebuild kept seeing the previous corpus), which is exactly what a
  // docCount-triggered rebuild would do to production.
  const envA = createEnv();
  await refreshSearchIndex(envA);
  const before = await search(envA, 'pip install timeout');
  assert.ok(before.results.some(r => r.id === 'pip-timeout-mirror'), 'sanity: corpus A');

  const envB = createEnv([LESSONS[1]]); // a different corpus, same isolate
  await refreshSearchIndex(envB);
  const after = await search(envB, 'pip install timeout');
  const ids = (after.results || []).map(r => r.id);
  assert.ok(!ids.includes('pip-timeout-mirror'),
    `the rebuilt index must replace the memoized one: ${JSON.stringify(ids)}`);
});

test('an empty corpus is not turned into an empty index', async () => {
  const env = createEnv([]);
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, false);
  assert.equal(result.reason, 'no lessons');
  assert.equal(await storeGet(env, BM25_INDEX_KEY, 'json'), null);
});

test('the real corpus builds an index that fits KV', { skip: LIVE_SKIP }, async () => {
  const raw = JSON.parse(readFileSync(new URL('../data/lessons.json', import.meta.url), 'utf8'));
  const index = buildBM25Index(raw);
  assert.equal(index.docCount, raw.length);
  assert.ok(Object.keys(index.terms).length > 1000, 'expected a real vocabulary');
  assert.ok(index.avgDocLen > 0);
  const bytes = Buffer.byteLength(JSON.stringify(index));
  // Cloudflare KV caps a value at 25 MiB; leave room for growth.
  assert.ok(bytes < 20 * 1024 * 1024, `index is ${(bytes / 1048576).toFixed(1)} MB`);
  console.log(`# BM25 index over the real corpus: ${index.docCount} docs, ` +
              `${Object.keys(index.terms).length} terms, ${(bytes / 1048576).toFixed(1)} MB`);
});

test('the searchable text keeps a term that sits late in a section', async () => {
  // The rich projection used to slice four sections separately (problem 2000,
  // root_cause 1200, solution 1200, verification 600). The caps compounded into a
  // coverage hole: kubernetes-crashloopbackoff-debugging.md says "kubectl" four
  // times, all of them in the tail of its 1849-char Solution section, so every one
  // of them was dropped and "kubectl crashloopbackoff" could only ever match half
  // the query — the lesson lost to unrelated documents that happened to contain both
  // words (found 2026-09-12 while calibrating the coverage floor). One budget for the
  // whole body fixes it.
  const late = {
    id: 'late-term-lesson', title: 'pod keeps restarting', domain: 'ops', status: 'published',
    tags: ['ops'], path: 'lessons/contrib/late-term-lesson.md',
    summary: 'a container restarts in a loop',
    problem: 'the pod never becomes ready',
    root_cause: 'the container is killed by the runtime',
    solution: `${'filler '.repeat(300)}kubectl describe pod shows the reason`,
    verification: 'watch the pod',
    updated: '2026-09-01', created: 'c',
  };
  const env = createD1Env([late, LESSONS[1]], createColumnAwareD1([late, LESSONS[1]]));
  await refreshSearchIndex(env);

  const stored = await storedIndex(env);
  assert.ok(stored.terms.kubectl, 'the late term never reached the index');

  const hit = await search(env, 'kubectl describe pod');
  assert.ok(hit.results.some(r => r.id === 'late-term-lesson'),
    `a term past the old per-section cap must still be searchable: ${JSON.stringify(hit.results)}`);
});

test('a stored index built from older searchable text is rebuilt, not trusted', async () => {
  // docCount and textMode describe *how much* and *which projection kind* — not the
  // shape of the text. When the projection rule changed (four per-section caps → one
  // budget for the body) both stayed equal, so without a text version the gate would
  // have served the old text for up to 20h.
  const env = createEnv();
  const stale = buildBM25Index(LESSONS);
  await env.MISAKANET_KV.put(BM25_INDEX_KEY, JSON.stringify({
    ...stale, built_at: new Date().toISOString(), textVersion: 1,
  }));

  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true,
    `a text-version change must force a rebuild: ${JSON.stringify(result)}`);
  const stored = await storedIndex(env);
  assert.notEqual(stored.textVersion, 1, 'the rebuilt index must carry the current text version');
});

test('a sync that rewrote rows triggers a reindex even without a count change', async () => {
  // An edit to an existing lesson changes neither docCount nor the projection shape,
  // so before this the corrected text could stay out of search for up to 20h (found
  // 2026-09-12 when a lesson correction refused to appear). The D1 sync writes
  // `synced_at` on every row, so MAX(synced_at) is an exact "content changed" signal.
  const rows = [...MANY];
  const d1 = createColumnAwareD1(rows);
  const env = createD1Env(rows, d1);
  await refreshSearchIndex(env);
  const first = await storedIndex(env);
  assert.ok(first.syncStamp, 'the index must record the sync stamp it was built from');

  // Same rows, same count — only the sync stamp moved (a re-sync after an edit).
  const env2 = createD1Env(rows, createColumnAwareD1(rows));
  await env2.MISAKANET_KV.put(BM25_INDEX_KEY, JSON.stringify({
    ...first, built_at: new Date().toISOString(), syncStamp: '2026-09-11 03:00:00',
  }));
  const result = await refreshSearchIndex(env2);
  assert.equal(result.refreshed, true,
    `a content re-sync must force a rebuild: ${JSON.stringify(result)}`);
});

test('a rebuild reads D1, not the lessons cache it may be racing (#1731)', async () => {
  // The freshness gate decides from MAX(synced_at), read straight out of D1, while the
  // corpus used to come from loadLessons() — which answers from a 300s KV cache. A
  // rebuild that lands within that window therefore paired a *new* stamp with the
  // *previous* corpus, and since the stamp was then stored, the gate saw nothing left
  // to change: the index stayed wrong until the 20h age rule fired. Observed live on
  // 2026-09-15 — the rebuild right after the metadata repair kept answering with the
  // pre-repair rows, and only re-running the sync moved the stamp enough to fix it.
  const POST_SYNC = [{
    id: 'post-sync-row', title: 'post-sync lesson', domain: 'ops', status: 'published',
    tags: ['fresh'], path: 'lessons/core/post-sync-row.md', summary: 'the wombat symptom',
    problem: 'wombat problem', root_cause: '', solution: '', verification: '',
    updated: '2026-09-15', created: 'c', synced_at: '2026-09-15 12:29:20',
  }];
  // The cache payload is shaped the way fetchLessonsFromD1 shapes rows, because that is
  // what the search path writes into it.
  const PRE_SYNC_CACHE = [{
    id: 'pre-sync-row', title: 'pre-sync lesson', domain: 'ops', status: 'published',
    path: 'lessons/core/pre-sync-row.md', tags: [], description: 'the quokka symptom',
    updated: '2026-09-14', created: 'c', textMode: 'rich',
    indexText: 'the quokka symptom quokka',
  }];

  const env = createD1Env(POST_SYNC, createColumnAwareD1(POST_SYNC));
  // Written after createD1Env()'s cold-cache reset: this is the race, a cache entry
  // that is still inside its TTL when the rebuild runs.
  await env.MISAKANET_KV.put('proxy:lessons:d1',
    JSON.stringify({ ts: Date.now(), data: PRE_SYNC_CACHE }));

  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.equal(result.docCount, 1, 'the index must describe the D1 corpus, not the cache');

  const stored = await storedIndex(env);
  assert.equal(stored.syncStamp, '2026-09-15 12:29:20');
  assert.deepEqual(stored.docs.map(d => d.id), ['post-sync-row'],
    'the rebuild must be built from D1, not from the cached pre-sync corpus');
});

// ── the stored body, not just the four extracted sections (2026-09-29) ───────────────────────────────
// Measured on production: `misakanet_search("pygrep dco signoff action")` — one of the repository's own
// bench queries — returned **nothing**, because the D1 projection indexed
// `[summary, problem, root_cause, solution, verification]` and the word `pygrep` lives in
// `dco-auto-fix-workflow.md` under "## 上游 PR 被拒后的 Plan B 独立部署", a section the projection does
// not extract. Rebuilding the production projection locally reproduced production's live bench numbers
// exactly (en 13/20 · 18/20, zh 11/22 · 14/22 against the gate's 16/20 · 19/20 and 11/22 · 15/22), and
// indexing `content_md` instead recovered most of it (en 15/20 · 19/20, zh 11/22 · 15/22).
const OUTSIDE_SECTIONS = 'quokkasection';

test('a token outside the four extracted sections is searchable when the table has the body', async () => {
  const rows = [{ ...RICH[0],
    // The four columns the old projection indexed say nothing about the token…
    problem: 'the pod restarts', root_cause: 'the limit is low', solution: 'raise the limit',
    verification: 'watch it',
    // …and the body carries it in a section none of them extracts.
    content_md: `## Problem\n\nthe pod restarts\n\n## 上游被拒后的 Plan B\n\n${OUTSIDE_SECTIONS} 是内置钩子\n\n## Verification\n\nwatch it` }];
  const env = createD1Env(rows, createColumnAwareD1(rows, { columns: [...D1_COLUMNS, 'content_md'] }));
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));

  const found = await search(env, OUTSIDE_SECTIONS);
  assert.ok(found.results.some(r => r.id === 'rich-k8s'),
    `the body must be indexed, not only its extracted sections: ${JSON.stringify(found.results)}`);
});

test('a table without the body column still indexes the sections — the new tier degrades', async () => {
  // The ladder is body+frontmatter → body → frontmatter → sections → lean. A deployment whose table
  // predates `content_md` must keep the section-only projection it had, not fall to lean text.
  const rows = [{ ...RICH[0], content_md: `## Problem\n\nthe pod restarts\n\n${OUTSIDE_SECTIONS}` }];
  const env = createD1Env(rows, createColumnAwareD1(rows));   // D1_COLUMNS has no content_md
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.equal(result.textMode, 'rich', 'a missing body column must not cost the rich projection');

  const sections = await search(env, `${BODY_ONLY} memory limit too low`);
  assert.ok(sections.results.some(r => r.id === 'rich-k8s'),
    `the sections must still be indexed: ${JSON.stringify(sections.results)}`);
  const bodyOnly = await search(env, OUTSIDE_SECTIONS);
  assert.ok(!bodyOnly.results.some(r => r.id === 'rich-k8s'),
    'a token only the body carries cannot be found without the body column — that is the tier, not a bug');
});

test('the cron rebuilds the index with no KV binding at all', async () => {
  // The guard this replaces was `if (env.MISAKANET_KV)` around the index refresh in `scheduled()`, while
  // the refresh writes through the D1-first `storePut`. A deployment that drops the KV namespace — the
  // direction the migration has been heading since #2116 — would therefore never rebuild its index: search
  // would answer from the naive matcher and `/api/search-index` would keep serving the frozen row, with
  // nothing reporting it. The guard now asks `hasDurableStore`, the same question the readers ask
  // (measured 2026-09-29 by an architecture review).
  const env = createD1Env(RICH, createColumnAwareD1(RICH));
  delete env.MISAKANET_KV;                     // D1 only, exactly the shape the guard could not survive
  assert.equal(await storedIndex(env), null, 'the store must start cold');

  const pending = [];
  // `scheduled()` also runs the keepalive sweep, whose surviving probe is the cross-worker
  // `/journey/` URL. Stub fetch so this cron test never depends on the host network.
  const previous = globalThis.fetch;
  globalThis.fetch = async () => new Response('<!doctype html><html></html>', {
    status: 200, headers: { 'content-type': 'text/html' },
  });
  try {
    await worker.scheduled({ cron: '*/15 * * * *' }, env, { waitUntil: (p) => pending.push(p) });
    await Promise.all(pending);
  } finally {
    globalThis.fetch = previous;
  }

  const index = await storedIndex(env);
  assert.ok(index, 'the cron published nothing in a D1-only deployment');
  assert.equal(index.docCount, RICH.length, JSON.stringify(index.docCount));
});

// ── #6768 N3: term postings dual-write sidecar (default off) ─────────────────────────────────────
function createTermAwareD1(rows, { failTermWrites = false } = {}) {
  const buckets = new Map();
  const statements = [];
  const withSync = rows.map((row) => ({ ...row, synced_at: '2026-12-17 01:02:03' }));
  const baseRows = createColumnAwareD1(withSync);
  return {
    buckets,
    statements,
    prepare(sql) {
      const text = String(sql);
      statements.push(text);
      if (/INSERT INTO term_postings_buckets/i.test(text)) {
        const stmt = {
          bind(...args) { stmt.args = args; return stmt; },
          async run() {
            if (failTermWrites) throw new Error('D1_ERROR: no such table: term_postings_buckets');
            const [bucket, payload, version, sync] = stmt.args;
            buckets.set(Number(bucket), { payload, version, sync_stamp: sync });
            return { success: true, meta: { rows_read: 1, rows_written: 1 } };
          },
        };
        return stmt;
      }
      if (/FROM term_postings_buckets/i.test(text)) {
        const columns = (text.match(/AS v\d+/g) || []).length;
        const stmt = {
          bind(...args) { stmt.args = args; return stmt; },
          async all() {
            const bucket = Number(stmt.args[columns]);
            const data = buckets.get(bucket);
            const expectedSync = String(stmt.args[columns + 1] ?? '');
            const expectedVersion = Number(stmt.args[columns + 2] ?? 1);
            if (!data || String(data.sync_stamp ?? '') !== expectedSync
                || Number(data.version) !== expectedVersion) {
              return { results: [], meta: { rows_read: 0 } };
            }
            const map = JSON.parse(data.payload);
            const row = { sync_stamp: data.sync_stamp, version: data.version };
            for (let i = 0; i < columns; i += 1) {
              const path = String(stmt.args[i]);
              const key = path.slice(3, -1).replace(/\\(["\\])/g, '$1');
              row[`v${i}`] = Object.prototype.hasOwnProperty.call(map, key)
                ? JSON.stringify(map[key]) : null;
            }
            return { results: [row], meta: { rows_read: 1 } };
          },
        };
        return stmt;
      }
      return baseRows.prepare(text);
    },
  };
}

test('term postings sidecar is off by default and performs no D1 sidecar writes', async () => {
  const d1 = createTermAwareD1(RICH);
  const env = createD1Env(RICH, d1);
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.equal(result.termPostings.enabled, false);
  assert.equal(result.termPostings.skipped, true);
  assert.equal(d1.buckets.size, 0);
  assert.equal(d1.statements.filter((sql) => /term_postings_buckets/i.test(sql)).length, 0);
  assert.equal(await storeGet(env, TERM_POSTINGS_META_KEY, 'text'), null);
});

test('MISAKANET_TERM_POSTINGS on dual-writes 8 buckets, compressed meta and syncStamp', async () => {
  const d1 = createTermAwareD1(RICH);
  const env = createD1Env(RICH, d1);
  env.MISAKANET_TERM_POSTINGS = '1';
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.equal(result.termPostings.written, true, JSON.stringify(result.termPostings));
  assert.equal(result.termPostings.buckets, 8);
  assert.equal(result.termPostings.syncStamp, '2026-12-17 01:02:03');
  assert.equal(d1.buckets.size, 8);
  for (const row of d1.buckets.values()) {
    assert.equal(row.version, 1);
    assert.equal(row.sync_stamp, '2026-12-17 01:02:03');
  }
  const metaText = await storeGet(env, TERM_POSTINGS_META_KEY, 'text');
  assert.ok(metaText);
  const meta = await unpackTermPostingsMeta(metaText);
  assert.equal(meta.syncStamp, '2026-12-17 01:02:03');
  assert.equal(meta.bucketCount, 8);

  const stored = await storedIndex(env);
  const terms = Object.keys(stored.terms).filter((term) => term.length >= 4).slice(0, 3);
  assert.ok(terms.length > 0);
  const loaded = await loadTermPostingsIndexFromStore(createD1TermPostingsStore(env), terms, []);
  assert.ok(loaded);
  assert.ok(loaded.metrics.buckets_read <= 8);
  assert.ok(loaded.metrics.bytes_search < 80 * 1024);
  for (const term of terms) assert.deepEqual(loaded.index.terms[term], stored.terms[term], term);
});

test('a failing term-postings sidecar write leaves the main BM25 publish and search healthy', async () => {
  const d1 = createTermAwareD1(RICH, { failTermWrites: true });
  const env = createD1Env(RICH, d1);
  env.MISAKANET_TERM_POSTINGS = '1';
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.equal(result.termPostings.written, false);
  assert.match(result.termPostings.error, /no such table: term_postings_buckets/);
  const stored = await storedIndex(env);
  assert.equal(stored.docCount, RICH.length);

  const hit = await search(env, 'OOMKilled memory limit too low');
  assert.equal(hit.source, 'worker-bm25');
  assert.ok(hit.results.some((row) => row.id === 'rich-k8s'), JSON.stringify(hit.results));
});

test('a fresh main index backfills term postings when the switch turns on', async () => {
  const d1 = createTermAwareD1(RICH);
  const env = createD1Env(RICH, d1);
  const first = await refreshSearchIndex(env);
  assert.equal(first.refreshed, true, JSON.stringify(first));
  assert.equal(first.termPostings.enabled, false);
  assert.equal(d1.buckets.size, 0);
  assert.equal(await storeGet(env, TERM_POSTINGS_META_KEY, 'text'), null);

  env.MISAKANET_TERM_POSTINGS = 'on';
  const backfilled = await refreshSearchIndex(env);
  assert.equal(backfilled.refreshed, false);
  assert.equal(backfilled.reason, 'fresh');
  assert.equal(backfilled.termPostings.written, true, JSON.stringify(backfilled.termPostings));
  assert.equal(backfilled.termPostings.buckets, 8);
  assert.equal(d1.buckets.size, 8);
  assert.ok(await storeGet(env, TERM_POSTINGS_META_KEY, 'text'));

  const insertsBefore = d1.statements.filter((sql) => /INSERT INTO term_postings_buckets/i.test(sql)).length;
  const again = await refreshSearchIndex(env);
  assert.equal(again.refreshed, false);
  assert.equal(again.reason, 'fresh');
  assert.equal(again.termPostings, undefined, 'current term postings need no rewrite');
  assert.equal(
    d1.statements.filter((sql) => /INSERT INTO term_postings_buckets/i.test(sql)).length,
    insertsBefore,
    'a fresh tick with current term postings must not write buckets again',
  );
});
