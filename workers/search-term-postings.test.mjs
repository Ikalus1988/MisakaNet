// Offline core + parity gate for Issue #6768 term-level postings.
// Run: node --test workers/search-term-postings.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  buildBM25Index,
  bm25Tokenize,
  cjkBigrams,
  searchLessonsBM25,
  scoringQueryFor,
  matchAnsweredQuestions,
  matchAnsweredQuestionsIndexed,
  buildAnsweredQuestionsIndex,
  termPostingsEnabled,
  TERM_POSTINGS_BUCKET_COUNT,
  TERM_POSTINGS_META_KEY,
  TERM_POSTINGS_TABLE,
  packTermPostings,
  unpackTermPostingsMeta,
  assembleTermPostingsIndex,
  createTermPostingsStore,
  createD1TermPostingsStore,
  loadTermPostingsIndexFromStore,
  enrichTopKHits,
  searchLessonsWithTermPostings,
} from './register-proxy-sw.js';
import { withKvStore } from './_test-kv-store.mjs';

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
  }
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
