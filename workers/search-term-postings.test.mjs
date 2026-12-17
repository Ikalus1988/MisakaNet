// Offline core + parity gate for Issue #6768 term-level postings.
// Run: node --test workers/search-term-postings.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import worker, {
  buildBM25Index,
  refreshSearchIndex,
  readStoredIndex,
  BM25_INDEX_KEY,
  resetLessonsReadState,
  resetReadBurstMemo,
  bm25Tokenize,
  cjkBigrams,
  searchLessonsBM25,
  scoringQueryFor,
  matchAnsweredQuestions,
  matchAnsweredQuestionsIndexed,
  buildAnsweredQuestionsIndex,
  termPostingsEnabled,
  termPostingsMode,
  searchTermPostingsDetailed,
  top5Parity,
  writeTermPostingsSidecar,
  TERM_POSTINGS_BUCKET_COUNT,
  TERM_POSTINGS_META_KEY,
  TERM_POSTINGS_HEALTH_KEY,
  TERM_POSTINGS_TABLE,
  packTermPostings,
  unpackTermPostingsMeta,
  assembleTermPostingsIndex,
  createTermPostingsStore,
  createD1TermPostingsStore,
  loadTermPostingsIndexFromStore,
  enrichTopKHits,
  searchLessonsWithTermPostings,
  resetTermPostingsShadowStats,
} from './register-proxy-sw.js';
import { withKvStore } from './_test-kv-store.mjs';
import { testToken } from './_test-token.mjs';

const ROOT = new URL('../', import.meta.url);
const RAW = JSON.parse(readFileSync(new URL('data/lessons.json', ROOT), 'utf8'));
const CORPUS = RAW.map((raw) => ({
  id: raw.id, title: raw.title || '', domain: raw.domain || '', status: raw.status || '',
  tags: raw.tags || [], path: raw.url || raw.path || '',
  description: (raw.summary || '').slice(0, 400),
  indexText: `${raw.summary || ''} ${raw.preview || ''}`.slice(0, 6000),
}));
const STATUS = new Map(CORPUS.map((row) => [String(row.id), String(row.status || '')]));
const QUERIES = readFileSync(new URL('docs/benchmarks/retrieval-l1-267-queries.jsonl', ROOT), 'utf8')
  .split('\n').filter((line) => line.trim()).map((line) => JSON.parse(line));
const FLOOR_QUERIES = readFileSync(new URL('data/search-floor-queries.jsonl', ROOT), 'utf8')
  .split('\n').filter((line) => line.trim()).map((line) => JSON.parse(line));

function termsFor(query, floorQuery) {
  const queryTerms = bm25Tokenize(query);
  const original = floorQuery ? bm25Tokenize(floorQuery) : queryTerms;
  const floorTerms = original.length ? original : queryTerms;
  return {
    enTerms: [...new Set([...queryTerms, ...floorTerms])],
    cjkTerms: cjkBigrams(floorQuery || query),
  };
}

function pct(values, q) {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * q))] || 0;
}

const FULL_INDEX = buildBM25Index(CORPUS);
const PACKED = await packTermPostings(FULL_INDEX);
const STORE = createTermPostingsStore(PACKED);
const ENV = {};

test('the MISAKANET_TERM_POSTINGS switch is off by default', () => {
  assert.equal(termPostingsEnabled({}), false);
  assert.equal(termPostingsEnabled(undefined), false);
  for (const off of ['0', 'off', 'false', 'no', '']) {
    assert.equal(termPostingsEnabled({ MISAKANET_TERM_POSTINGS: off }), false, off);
  }
  for (const on of ['1', 'true', 'on', 'yes']) {
    assert.equal(termPostingsEnabled({ MISAKANET_TERM_POSTINGS: on }), true, on);
    assert.equal(termPostingsMode({ MISAKANET_TERM_POSTINGS: on }), 'on', on);
  }
  assert.equal(termPostingsMode({}), 'off');
  assert.equal(termPostingsMode({ MISAKANET_TERM_POSTINGS: 'shadow' }), 'shadow');
  assert.equal(termPostingsEnabled({ MISAKANET_TERM_POSTINGS: 'shadow' }), true);
});

test('the D1 migration and schema declare term_postings_buckets idempotently', () => {
  const migration = readFileSync(
    new URL('../workers/d1/2026-12-17_term_postings_buckets.sql', import.meta.url), 'utf8',
  );
  const schema = readFileSync(new URL('../workers/d1/schema.sql', import.meta.url), 'utf8');
  for (const [name, sql] of [['migration', migration], ['schema', schema]]) {
    assert.match(sql, /CREATE TABLE IF NOT EXISTS term_postings_buckets\s*\(/, name);
    assert.match(sql, /bucket\s+INTEGER PRIMARY KEY/, name);
    assert.match(sql, /payload\s+TEXT NOT NULL/, name);
    assert.match(sql, /sync_stamp\s+TEXT/, name);
    assert.match(sql, /CREATE INDEX IF NOT EXISTS idx_term_postings_buckets_sync_stamp\s+ON term_postings_buckets\(sync_stamp\)/, name);
    if (name === 'migration') {
      assert.ok(!/\bDROP\s+TABLE\b/i.test(sql), 'migration must not drop');
      assert.ok(!/\bALTER\s+TABLE\b/i.test(sql), 'migration must be create-only');
    }
  }
  const block = migration.slice(migration.indexOf('CREATE TABLE'));
  assert.ok(!/\bDROP\s+TABLE\b/i.test(block) && !/\bALTER\s+TABLE\b/i.test(block));
});

test('fixed hash buckets + light metadata round-trip the BM25 index exactly', async () => {
  assert.equal(TERM_POSTINGS_BUCKET_COUNT, 8);
  assert.equal(PACKED.bucketCount, 8);
  assert.equal(PACKED.buckets.length, 8);
  for (const bucket of PACKED.buckets) {
    assert.ok(bucket.bytes < 2_000_000, `bucket ${bucket.bucket} exceeds D1 row cap: ${bucket.bytes}`);
  }
  const meta = await unpackTermPostingsMeta(PACKED.metaText);
  assert.equal(meta.docCount, FULL_INDEX.docCount);
  assert.equal(meta.avgDocLen, FULL_INDEX.avgDocLen);
  assert.equal(meta.k1, FULL_INDEX.k1);
  assert.equal(meta.b, FULL_INDEX.b);
  assert.deepEqual(meta.docs.enLens, FULL_INDEX.docs.map((d) => d.len));
  assert.deepEqual(meta.docs.cjkLens, FULL_INDEX.cjk.docLen);

  const loaded = await loadTermPostingsIndexFromStore(
    STORE, ['timeout', 'proxy', 'kubernetes'], ['代理', '超时'],
  );
  assert.ok(loaded);
  for (const term of ['timeout', 'proxy', 'kubernetes']) {
    assert.deepEqual(loaded.index.terms[term], FULL_INDEX.terms[term], `english ${term}`);
  }
  for (const gram of ['代理', '超时']) {
    assert.deepEqual(loaded.index.cjk.terms[gram], FULL_INDEX.cjk.terms[gram], `cjk ${gram}`);
  }
  assert.deepEqual(loaded.index.cjk.docLen, FULL_INDEX.cjk.docLen);
  assert.equal(loaded.index.docs.length, FULL_INDEX.docs.length);
  for (let i = 0; i < loaded.index.docs.length; i += 1) {
    assert.equal(loaded.index.docs[i].id, FULL_INDEX.docs[i].id);
    assert.equal(loaded.index.docs[i].domain, FULL_INDEX.docs[i].domain);
    assert.equal(loaded.index.docs[i].len, FULL_INDEX.docs[i].len);
  }
});

test('267 queries + relevance-floor queries are Top-5 identical to searchLessonsBM25', async () => {
  const bytes = [];
  const buckets = [];
  const reads = [];
  let checked = 0;
  let domainChecked = 0;
  const compare = async (row, domain) => {
    const floorQuery = row.query;
    const scoringQuery = scoringQueryFor(floorQuery, ENV);
    const terms = termsFor(scoringQuery, floorQuery);
    const loaded = await loadTermPostingsIndexFromStore(STORE, terms.enTerms, terms.cjkTerms);
    assert.ok(loaded);
    const oldResults = searchLessonsBM25(FULL_INDEX, scoringQuery, domain, 5, floorQuery, null, STATUS);
    const newResults = enrichTopKHits(
      searchLessonsBM25(loaded.index, scoringQuery, domain, 5, floorQuery, null, STATUS),
      CORPUS,
    );
    assert.deepEqual(newResults, oldResults, `${row.query} domain=${domain}`);
    assert.ok(loaded.metrics.buckets_read <= TERM_POSTINGS_BUCKET_COUNT,
      `buckets_read ${loaded.metrics.buckets_read} for ${row.query}`);
    return { loaded, oldResults, newResults };
  };

  for (const row of QUERIES) {
    const { loaded } = await compare(row, null);
    checked += 1;
    bytes.push(loaded.metrics.bytes_search);
    buckets.push(loaded.metrics.buckets_read);
    reads.push(loaded.metrics.rows_read);
    const domainResult = await compare(row, row.domain || null);
    assert.deepEqual(domainResult.newResults, domainResult.oldResults);
    domainChecked += 1;
  }
  for (const row of FLOOR_QUERIES) {
    const result = await compare(row, null);
    assert.deepEqual(result.newResults, result.oldResults, `floor ${row.query}`);
    checked += 1;
  }
  assert.equal(checked, QUERIES.length + FLOOR_QUERIES.length);
  assert.ok(domainChecked === QUERIES.length);
  assert.ok(pct(bytes, 0.5) < 80 * 1024, `p50 bytes ${pct(bytes, 0.5)}`);
  assert.ok(pct(bytes, 0.95) < 120 * 1024, `p95 bytes ${pct(bytes, 0.95)}`);
  assert.ok(Math.max(...buckets) <= 8, `max buckets ${Math.max(...buckets)}`);
  assert.ok(Math.max(...reads) < CORPUS.length + 1, `max rows ${Math.max(...reads)} vs corpus`);
});

function d1TermEnv(packed, { flag = '1' } = {}) {
  const maps = packed.buckets.map((bucket) => JSON.parse(bucket.text));
  const termStub = {
    prepare(sql) {
      if (!new RegExp(`FROM ${TERM_POSTINGS_TABLE}`, 'i').test(sql)) {
        throw new Error(`unexpected D1 statement: ${sql}`);
      }
      const columns = (sql.match(/AS v\d+/g) || []).length;
      return {
        bind(...args) {
          const bucket = Number(args[columns]);
          const map = maps[bucket] || {};
          return {
            async all() {
              const row = {};
              for (let i = 0; i < columns; i += 1) {
                const path = String(args[i]);
                const key = path.slice(3, -1).replace(/\\(["\\])/g, '$1');
                row[`v${i}`] = Object.prototype.hasOwnProperty.call(map, key)
                  ? JSON.stringify(map[key])
                  : null;
              }
              return { results: [row], meta: { rows_read: 1, rows_written: 0 } };
            },
          };
        },
      };
    },
  };
  const d1 = withKvStore(termStub);
  d1.kvStore.set(TERM_POSTINGS_META_KEY, { value: packed.metaText, expires_at: null });
  const env = { MISAKANET_D1: d1, MISAKANET_TERM_POSTINGS: flag };
  return env;
}

test('D1 bucket projection reads <=8 bucket rows and returns only matching terms', async () => {
  const env = d1TermEnv(PACKED);
  const store = createD1TermPostingsStore(env);
  const loaded = await loadTermPostingsIndexFromStore(store, ['timeout', 'proxy'], ['代理']);
  assert.ok(loaded);
  assert.ok(loaded.metrics.buckets_read <= 8, `buckets ${loaded.metrics.buckets_read}`);
  assert.ok(loaded.metrics.rows_read <= 9, `rows ${loaded.metrics.rows_read}`);
  assert.deepEqual(loaded.index.terms.timeout, FULL_INDEX.terms.timeout);
  assert.deepEqual(loaded.index.cjk.terms['代理'], FULL_INDEX.cjk.terms['代理']);

  const offEnv = d1TermEnv(PACKED, { flag: '0' });
  const offStore = createD1TermPostingsStore(offEnv);
  offStore.readTerms = () => { throw new Error('default-off must not read buckets'); };
  const off = await searchLessonsWithTermPostings(offEnv, { query: 'pip install timeout' });
  assert.equal(off, null);
});

test('searchLessonsWithTermPostings matches the old scorer through the D1 adapter', async () => {
  const env = d1TermEnv(PACKED);
  for (const query of [
    'pip install timeout corporate proxy',
    'DCO sign-off missing',
    'wsl2 landlock 文件系统沙箱',
    '公司代理导致 SSL 证书校验失败',
  ]) {
    const scored = scoringQueryFor(query, ENV);
    const oldResults = searchLessonsBM25(FULL_INDEX, scored, null, 5, query, null, STATUS);
    const newResults = await searchLessonsWithTermPostings(env, {
      query: scored, floorQuery: query, domain: null,
      top: 5, statusFilter: null, lessonStatuses: STATUS, lessons: CORPUS,
    });
    assert.deepEqual(newResults, oldResults, query);
  }
});

test('status, superseded, CJK and alias semantics stay exact on a small synthetic corpus', async () => {
  const lessons = [
    { id: 'live-proxy', title: 'pip proxy timeout', domain: 'python', status: 'published',
      tags: ['pip'], path: 'lessons/core/live-proxy.md',
      indexText: 'pip install timeout behind corporate proxy ssl certificate tls handshake' },
    { id: 'retired-proxy', title: 'old pip proxy timeout', domain: 'python', status: 'superseded',
      tags: ['pip'], path: 'lessons/core/retired-proxy.md',
      indexText: 'pip install timeout behind corporate proxy old ssl certificate' },
    { id: 'cjk-disk', title: '磁盘空间不足怎么清理', domain: 'ops', status: 'published',
      tags: ['disk'], path: 'lessons/contrib/cjk-disk.md',
      indexText: '磁盘空间不足怎么清理 缓存与临时文件写满磁盘 No space left on device' },
    { id: 'git-dco', title: 'DCO signoff missing trailer', domain: 'git', status: 'published',
      tags: ['dco'], path: 'lessons/core/git-dco.md',
      indexText: 'a missing Signed-off-by trailer fails the DCO check' },
  ];
  const status = new Map(lessons.map((l) => [l.id, l.status]));
  const index = buildBM25Index(lessons);
  const store = createTermPostingsStore(await packTermPostings(index));
  const check = async (floorQuery, domain = null, statusFilter = null) => {
    const scored = scoringQueryFor(floorQuery, ENV);
    const { enTerms, cjkTerms } = termsFor(scored, floorQuery);
    const loaded = await loadTermPostingsIndexFromStore(store, enTerms, cjkTerms);
    const oldRows = searchLessonsBM25(index, scored, domain, 5, floorQuery, statusFilter, status);
    const newRows = enrichTopKHits(
      searchLessonsBM25(loaded.index, scored, domain, 5, floorQuery, statusFilter, status), lessons,
    );
    assert.deepEqual(newRows, oldRows, `${floorQuery} domain=${domain} status=${statusFilter}`);
    return { oldRows, scored, loaded };
  };
  const proxy = await check('pip install timeout proxy');
  assert.deepEqual(proxy.oldRows.map((r) => r.id).slice(0, 2), ['live-proxy', 'retired-proxy'],
    'superseded still returned, after live rows');
  const filtered = await check('pip install timeout proxy', null, 'superseded');
  assert.deepEqual(filtered.oldRows.map((r) => r.id), ['retired-proxy']);
  const cjk = await check('磁盘空间不足');
  assert.ok(cjk.scored !== '磁盘空间不足' || cjk.oldRows.length >= 0);
  assert.ok(cjk.oldRows.some((r) => r.id === 'cjk-disk'), JSON.stringify(cjk.oldRows));
  const aliasQuery = '公司代理导致 SSL 证书校验失败';
  const alias = await check(aliasQuery, 'python');
  assert.ok(alias.scored !== aliasQuery, 'alias expansion must change the scoring query');
  assert.ok(alias.oldRows.some((r) => r.id === 'live-proxy'));
});

test('FAQ term index matches matchAnsweredQuestions across domains/details/top-k', () => {
  const rows = [
    { issue_number: 10, dedup_hash: 'a', problem: 'how to configure pip proxy timeout',
      answer: 'Set HTTPS_PROXY and an internal mirror for pip install timeout', domain: 'faq',
      issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/10', answered_at: '2026-01-02' },
    { issue_number: null, dedup_hash: 'deadbeef', problem: 'docker exit code 137 oom killer',
      answer: 'Container memory limit reached; raise the limit', domain: 'ops',
      issue_url: 'https://example/13', answered_at: '2026-01-03' },
    { issue_number: 12, dedup_hash: 'b', problem: 'pip install timeout uses a mirror',
      answer: 'Use the mirror index URL and raise the timeout', domain: 'python',
      answered_at: '2026-01-01' },
    { issue_number: 13, dedup_hash: 'c', problem: 'pip install timeout corporate proxy',
      answer: 'Raise the timeout and set the proxy variables', domain: 'faq',
      issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/13', answered_at: '2026-01-01' },
  ];
  const index = buildAnsweredQuestionsIndex(rows);
  assert.equal(index.docCount, rows.length);
  assert.ok(index.terms.pip.some((i) => i === 0));
  const loader = (indices) => indices.map((i) => rows[i]);
  for (const query of ['pip install timeout', 'docker exit code 137', 'pip', 'unknown term', '代理']) {
    for (const detail of ['compact', 'full']) {
      for (const domain of [null, 'faq', 'python', 'ops']) {
        const oldHits = matchAnsweredQuestions(rows, query, detail, 3, domain);
        const newHits = matchAnsweredQuestionsIndexed(index, query, detail, 3, domain, loader);
        assert.deepEqual(newHits, oldHits, `${query} ${detail} ${domain}`);
      }
    }
  }
});

// ── end-to-end: refreshSearchIndex sidecar -> D1 table -> shadow compare ────────────────────────
const E2E_TOKEN = testToken('term-postings-e2e');
const E2E_SYNC = '2026-12-17 01:02:03';
const E2E_LESSONS = [
  {
    id: 'pip-proxy', title: 'pip install timeout behind corporate proxy', domain: 'python',
    status: 'published', tags: ['pip', 'proxy'], path: 'lessons/core/pip-proxy.md',
    summary: 'pip install times out behind a corporate proxy',
    problem: 'pip install timeout', root_cause: 'corporate proxy intercepts the TLS connection',
    solution: 'set HTTPS_PROXY and use an internal mirror', verification: 'pip install completes',
    content_md: 'pip install timeout behind corporate proxy. Set HTTPS_PROXY and use an internal mirror. ssl certificate verify failed',
    updated: '2026-12-16', created: '2026-12-01',
  },
  {
    id: 'dco-signoff', title: 'DCO sign-off missing trailer', domain: 'git',
    status: 'published', tags: ['git', 'dco'], path: 'lessons/core/dco-signoff.md',
    summary: 'DCO check fails without Signed-off-by', problem: 'missing Signed-off-by',
    root_cause: 'commit amended without signoff', solution: 're-commit with -s',
    verification: 'DCO check passes',
    content_md: 'DCO sign-off failed because the Signed-off-by trailer is missing; re-commit with signoff',
    updated: '2026-12-15', created: '2026-12-01',
  },
  {
    id: 'k8s-137', title: 'Kubernetes CrashLoopBackOff exit code 137', domain: 'ops',
    status: 'published', tags: ['k8s', 'oom'], path: 'lessons/contrib/k8s-137.md',
    summary: 'container killed with exit code 137', problem: 'pod keeps crashing',
    root_cause: 'OOMKilled memory limit too low', solution: 'raise memory limit',
    verification: 'pod stays running',
    content_md: 'kubectl describe pod shows OOMKilled exit code 137; raise resources memory limit',
    updated: '2026-12-14', created: '2026-12-01',
  },
  {
    id: 'superseded-old', title: 'old pip proxy timeout workaround', domain: 'python',
    status: 'superseded', tags: ['pip'], path: 'lessons/contrib/superseded-old.md',
    summary: 'old workaround', problem: 'old', root_cause: 'old', solution: 'use the new lesson',
    verification: 'n/a',
    content_md: 'pip install timeout corporate proxy old workaround ssl certificate',
    updated: '2026-12-13', created: '2026-12-01',
  },
];

const E2E_CORPUS = E2E_LESSONS.map((row) => ({
  id: row.id, title: row.title, domain: row.domain, status: row.status,
  tags: row.tags, path: row.path, description: row.summary,
  problem: row.problem, fix: row.solution, updated: row.updated, created: row.created,
}));

function createClosureD1({ lessons = E2E_LESSONS, syncStamp = E2E_SYNC, failMode = '' } = {}) {
  const buckets = new Map();
  const statements = [];
  const ordered = [...lessons].sort((a, b) => String(b.updated || '').localeCompare(String(a.updated || '')));
  const d1 = {
    buckets,
    statements,
    prepare(sql) {
      const text = String(sql);
      statements.push(text);
      if (/SELECT MAX\(synced_at\) AS last FROM lessons/i.test(text)) {
        return {
          bind() { return this; },
          async all() { return { results: [{ last: syncStamp }], meta: { rows_read: 1 } }; },
        };
      }
      if (/FROM lessons/i.test(text) && /ORDER BY updated DESC/i.test(text)) {
        const selected = (/^SELECT\s+(.+?)\s+FROM/s.exec(text)?.[1] || '')
          .split(',').map((part) => part.trim()).filter(Boolean);
        const rows = ordered.map((lesson) => {
          const out = {};
          for (const col of selected) {
            let value = lesson[col];
            if (col === 'tags') value = JSON.stringify(lesson.tags || []);
            if (col === 'frontmatter') value = lesson.frontmatter || '{}';
            out[col] = value == null ? '' : value;
          }
          return out;
        });
        return {
          bind() { return this; },
          async all() { return { results: rows, meta: { rows_read: rows.length } }; },
        };
      }
      if (/INSERT INTO term_postings_buckets/i.test(text)) {
        const stmt = {
          bind(...args) { stmt.args = args; return stmt; },
          async run() {
            if (failMode === 'missing') {
              throw new Error('D1_ERROR: no such table: term_postings_buckets');
            }
            if (failMode === 'write') throw new Error('D1_ERROR: simulated write failure');
            const [bucket, payload, version, sync] = stmt.args;
            buckets.set(Number(bucket), { bucket: Number(bucket), payload, version, sync_stamp: sync });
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
            if (failMode === 'missing') {
              throw new Error('D1_ERROR: no such table: term_postings_buckets');
            }
            const bucket = Number(stmt.args[columns]);
            const data = buckets.get(bucket);
            const map = data ? JSON.parse(data.payload) : {};
            const row = {};
            for (let i = 0; i < columns; i += 1) {
              const path = String(stmt.args[i]);
              const key = path.slice(3, -1).replace(/\\(["\\])/g, '$1');
              row[`v${i}`] = Object.prototype.hasOwnProperty.call(map, key)
                ? JSON.stringify(map[key])
                : null;
            }
            return { results: [row], meta: { rows_read: 1 } };
          },
        };
        return stmt;
      }
      return {
        bind() { return this; },
        async all() { return { results: [], meta: { rows_read: 0 } }; },
        async first() { return null; },
        async run() { return { success: true, meta: { changes: 0 } }; },
      };
    },
  };
  return d1;
}

function makeClosureEnv(d1, flag) {
  const kvRows = new Map([
    ['corpus:v1', JSON.stringify({ ts: Date.now(), rows: E2E_CORPUS })],
  ]);
  const wrapped = withKvStore(d1);
  const env = {
    MCP_TOKEN: E2E_TOKEN,
    MISAKANET_D1: wrapped,
    MISAKANET_TERM_POSTINGS: flag,
    MISAKANET_SEMANTIC: '0',
    MISAKANET_KV: {
      async get(key, type) {
        if (!kvRows.has(key)) return null;
        const raw = kvRows.get(key);
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) { kvRows.set(String(key), String(value)); },
      async delete(key) { kvRows.delete(String(key)); },
    },
  };
  return { env, wrapped, kvRows };
}

async function closureSearch(env, query) {
  const response = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${E2E_TOKEN}`, 'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18', 'Origin': 'https://misakanet.org',
      'CF-Connecting-IP': '198.51.100.77',
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_search', arguments: { query, top: 5 } },
    }),
  }), env);
  const body = await response.json();
  assert.equal(body.error, undefined, JSON.stringify(body.error));
  return JSON.parse(body.result.content[0].text);
}

test('refreshSearchIndex dual-write -> mock D1 -> readback -> shadow top5Parity', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, 'shadow');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
  assert.equal(refreshed.termPostings.written, true, JSON.stringify(refreshed.termPostings));
  assert.equal(refreshed.termPostings.buckets, 8);
  assert.equal(refreshed.termPostings.syncStamp, E2E_SYNC);
  assert.equal(d1.buckets.size, 8);
  for (const row of d1.buckets.values()) {
    assert.equal(row.version, 1);
    assert.equal(row.sync_stamp, E2E_SYNC);
    assert.ok(typeof row.payload === 'string' && row.payload.length > 0);
  }
  assert.ok(wrapped.kvStore.has(TERM_POSTINGS_META_KEY));
  const meta = await unpackTermPostingsMeta(wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value);
  assert.equal(meta.syncStamp, E2E_SYNC);
  assert.equal(meta.bucketCount, 8);
  assert.equal(meta.docCount, E2E_LESSONS.length);

  const scoring = scoringQueryFor('pip install timeout', {});
  const terms = termsFor(scoring, 'pip install timeout');
  const loaded = await loadTermPostingsIndexFromStore(
    createD1TermPostingsStore(env), terms.enTerms, terms.cjkTerms,
  );
  assert.ok(loaded);
  assert.ok(loaded.metrics.buckets_read <= 8);
  assert.ok(loaded.metrics.bytes_search < 80 * 1024);

  const shadow = await closureSearch(env, 'pip install timeout');
  assert.equal(shadow.source, 'worker-bm25');
  assert.ok(shadow.results.length > 0, JSON.stringify(shadow));
  assert.equal(shadow.phaseMs.top5Parity, true, JSON.stringify(shadow.phaseMs));
  assert.ok(shadow.phaseMs.termPostingsBytes < 80 * 1024, JSON.stringify(shadow.phaseMs));
  assert.ok(shadow.phaseMs.termPostingsBuckets <= 8, JSON.stringify(shadow.phaseMs));

  const off = await closureSearch({ ...env, MISAKANET_TERM_POSTINGS: '0' }, 'pip install timeout');
  assert.deepEqual(shadow.results, off.results);
  assert.equal('phaseMs' in off, false, 'off mode keeps the public response unchanged');
});

for (const failMode of ['missing', 'write']) {
  test(`refresh sidecar ${failMode} failure never blocks main index or search`, async () => {
    resetLessonsReadState();
    resetReadBurstMemo();
    const d1 = createClosureD1({ failMode });
    const { env, wrapped } = makeClosureEnv(d1, '1');
    const refreshed = await refreshSearchIndex(env);
    assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
    assert.equal(refreshed.termPostings.written, false, JSON.stringify(refreshed.termPostings));
    assert.match(refreshed.termPostings.error, /no such table|simulated write failure/);
    assert.ok(wrapped.kvStore.has(BM25_INDEX_KEY));
    assert.equal(wrapped.kvStore.has(TERM_POSTINGS_META_KEY), false);
    const stored = await readStoredIndex(env);
    assert.equal(stored.docCount, E2E_LESSONS.length);

    env.MISAKANET_TERM_POSTINGS = 'shadow';
    const payload = await closureSearch(env, 'pip install timeout');
    assert.equal(payload.source, 'worker-bm25');
    assert.ok(payload.results.length > 0, JSON.stringify(payload));
    assert.equal(payload.phaseMs.top5Parity, null);
    assert.equal(payload.phaseMs.termPostingsBytes, 0);
    assert.equal(payload.phaseMs.termPostingsBuckets, 0);
  });
}

test('default off performs zero term-postings D1 reads or writes', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '0');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
  assert.equal(refreshed.termPostings.enabled, false);
  assert.equal(refreshed.termPostings.skipped, true);
  assert.equal(d1.statements.filter((sql) => /term_postings/i.test(sql)).length, 0);
  assert.equal(wrapped.kvStore.has(TERM_POSTINGS_META_KEY), false);
  assert.equal(d1.buckets.size, 0);
  const afterRefresh = d1.statements.length;
  const payload = await closureSearch(env, 'pip install timeout');
  assert.ok(payload.results.length > 0);
  assert.equal('phaseMs' in payload, false);
  assert.equal(
    d1.statements.slice(afterRefresh).filter((sql) => /term_postings/i.test(sql)).length, 0,
  );
});

async function searchIndexStatus(env) {
  const response = await worker.fetch(new Request('https://misakanet.org/api/search-index'), env);
  assert.equal(response.status, 200);
  return await response.json();
}

test('GET /api/search-index reports termPostings off with zero term-postings storage reads', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '0');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
  const beforeStatements = d1.statements.length;
  const status = await searchIndexStatus(env);
  assert.equal(status.available, true, JSON.stringify(status).slice(0, 200));
  assert.deepEqual(status.termPostings, {
    mode: 'off', buckets: 0, syncStamp: null, lastDualWrite: null, shadowSummary: null,
  });
  assert.equal(
    d1.statements.slice(beforeStatements).filter((sql) => /term_postings/i.test(sql)).length, 0,
  );
  assert.equal(wrapped.kvStore.has(TERM_POSTINGS_META_KEY), false);
  assert.equal(wrapped.kvStore.has(TERM_POSTINGS_HEALTH_KEY), false);
});

test('GET /api/search-index reports shadow health, last dual-write and shadowSummary', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, 'shadow');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
  await closureSearch(env, 'pip install timeout');
  const status = await searchIndexStatus(env);
  const block = status.termPostings;
  assert.equal(block.mode, 'shadow');
  assert.equal(block.buckets, 8);
  assert.equal(block.syncStamp, E2E_SYNC);
  assert.equal(block.lastDualWrite.written, true, JSON.stringify(block.lastDualWrite));
  assert.equal(block.lastDualWrite.buckets, 8);
  assert.equal(block.lastDualWrite.syncStamp, E2E_SYNC);
  assert.ok(block.shadowSummary.comparisons >= 1, JSON.stringify(block.shadowSummary));
  assert.equal(block.shadowSummary.parityMismatches, 0, JSON.stringify(block.shadowSummary));
  assert.equal(block.shadowSummary.lastParity, true);
  assert.ok(block.shadowSummary.maxBytes > 0);
  assert.ok(block.shadowSummary.maxBuckets > 0);
  assert.ok(block.shadowSummary.lastAt);
  assert.ok(wrapped.kvStore.has(TERM_POSTINGS_HEALTH_KEY));
});

test('GET /api/search-index reports on mode and no shadow comparisons', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env } = makeClosureEnv(d1, '1');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
  const payload = await closureSearch(env, 'pip install timeout');
  assert.ok(payload.results.length > 0, JSON.stringify(payload));
  const status = await searchIndexStatus(env);
  const block = status.termPostings;
  assert.equal(block.mode, 'on');
  assert.equal(block.buckets, 8);
  assert.equal(block.syncStamp, E2E_SYNC);
  assert.equal(block.lastDualWrite.written, true, JSON.stringify(block.lastDualWrite));
  assert.equal(block.shadowSummary.comparisons, 0);
  assert.equal(block.shadowSummary.lastParity, null);
});
