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
  publishTermPostingsSlot,
  clampSearchTop,
  SEARCH_TOP_MAX,
  top5Parity,
  writeTermPostingsSidecar,
  TERM_POSTINGS_BUCKET_COUNT,
  TERM_POSTINGS_SLOT_STRIDE,
  termPostingsSlotStride,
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
  resetTermPostingsMemo,
} from './register-proxy-sw.js';
import { termPostingsBucket, decodeTermPosting } from './lib/term-postings.js';
import { withKvStore } from './_test-kv-store.mjs';
import { testToken } from './_test-token.mjs';
import { LIVE_CORPUS, LIVE_SKIP } from './_live-corpus.mjs';

if (!LIVE_CORPUS) {
  test('real-corpus retrieval suite (requires live corpus)', { skip: LIVE_SKIP }, () => {});
} else {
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
const PACKED = await packTermPostings(FULL_INDEX, { syncStamp: 'test-sync' });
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

test('the in-memory store reports full bucket scan bytes alongside json_extract payload bytes', async () => {
  const enTerms = ['timeout', 'proxy', 'kubernetes'];
  const cjkTerms = ['代理', '超时'];
  const loaded = await loadTermPostingsIndexFromStore(STORE, enTerms, cjkTerms);
  assert.ok(loaded);
  const readBuckets = new Set([
    ...enTerms.map((term) => termPostingsBucket('en', term, TERM_POSTINGS_BUCKET_COUNT)),
    ...cjkTerms.map((term) => termPostingsBucket('cjk', term, TERM_POSTINGS_BUCKET_COUNT)),
  ]);
  const expectedScanBytes = [...readBuckets]
    .reduce((sum, bucket) => sum + PACKED.buckets[bucket].bytes, 0);
  assert.equal(loaded.metrics.bucket_scan_bytes, expectedScanBytes);
  assert.ok(loaded.metrics.bucket_scan_bytes > loaded.metrics.posting_bytes,
    `full bucket scan ${loaded.metrics.bucket_scan_bytes} must exceed extracted payload ${loaded.metrics.posting_bytes}`);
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
  const bindSizes = [];
  const termStub = {
    bindSizes,
    prepare(sql) {
      if (!new RegExp(`FROM ${TERM_POSTINGS_TABLE}`, 'i').test(sql)) {
        throw new Error(`unexpected D1 statement: ${sql}`);
      }
      const columns = (sql.match(/AS v\d+/g) || []).length;
      return {
        bind(...args) {
          bindSizes.push(args.length);
          const bucket = Number(args[columns]);
          const map = maps[bucket] || {};
          return {
            async all() {
              const row = {
                sync_stamp: args[columns + 1],
                version: args[columns + 2],
              };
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

test('D1 term postings fail closed when meta lacks syncStamp or has an unsupported version', async () => {
  const env = d1TermEnv(PACKED);
  const store = createD1TermPostingsStore(env);
  assert.ok(await loadTermPostingsIndexFromStore(store, ['timeout'], []), 'sanity: valid meta loads');
  const original = env.MISAKANET_D1.kvStore.get(TERM_POSTINGS_META_KEY).value;
  for (const [label, mutate] of [
    ['missing syncStamp', (m) => { delete m.syncStamp; }],
    ['empty syncStamp', (m) => { m.syncStamp = ''; }],
    ['unsupported version', (m) => { m.version = 99; }],
  ]) {
    const meta = JSON.parse(original);
    mutate(meta);
    env.MISAKANET_D1.kvStore.set(TERM_POSTINGS_META_KEY, {
      value: JSON.stringify(meta), expires_at: null,
    });
    assert.equal(await loadTermPostingsIndexFromStore(store, ['timeout'], []), null, label);
  }
});

test('D1 readTerms counts one bucket once even when a query needs multiple 40-bind statements', async () => {
  const env = d1TermEnv(PACKED);
  const meta = await unpackTermPostingsMeta(PACKED.metaText);
  const terms = [];
  for (let i = 0; terms.length < 45; i += 1) {
    const term = `zzsplit${i}`;
    if (termPostingsBucket('en', term, meta.bucketCount) === 0) terms.push(term);
  }
  const read = await createD1TermPostingsStore(env).readTerms(terms, [], meta.bucketCount, meta);
  assert.ok(read);
  assert.equal(read.bucketsRead, 1,
    `one bucket split across statements must count once: ${JSON.stringify(read)}`);
  assert.equal(read.bucketQueries, 1);
  assert.equal(read.rowsRead, 2, '45 terms at 40 per statement is two statements on one bucket');
  assert.equal(env.MISAKANET_D1.bindSizes.length, 2);
  assert.ok(env.MISAKANET_D1.bindSizes.every((n) => n <= 100),
    `every statement stays under D1's 100-bind cap: ${JSON.stringify(env.MISAKANET_D1.bindSizes)}`);
});

test('term-postings memo is off by default: repeated reads both go to D1', async () => {
  resetTermPostingsMemo();
  const env = d1TermEnv(PACKED); // no MISAKANET_TERM_POSTINGS_MEMO_MS => disabled
  const load = () => loadTermPostingsIndexFromStore(createD1TermPostingsStore(env), ['timeout', 'proxy'], ['代理']);
  const before = env.MISAKANET_D1.bindSizes.length;
  await load();
  const afterFirst = env.MISAKANET_D1.bindSizes.length;
  await load();
  const afterSecond = env.MISAKANET_D1.bindSizes.length;
  assert.ok(afterFirst > before, 'the first read must query D1');
  assert.ok(afterSecond > afterFirst, 'with the memo off, the second read must still query D1');
});

test('term-postings memo: a second identical read in the same isolate reads no buckets', async () => {
  resetTermPostingsMemo();
  const env = d1TermEnv(PACKED, { flag: '1' });
  env.MISAKANET_TERM_POSTINGS_MEMO_MS = '600000';
  const load = () => loadTermPostingsIndexFromStore(createD1TermPostingsStore(env), ['timeout', 'proxy'], ['代理']);
  const first = await load();
  assert.ok(first);
  const afterFirst = env.MISAKANET_D1.bindSizes.length;
  assert.ok(afterFirst > 0, 'sanity: the first load reads bucket rows');
  const second = await load();
  assert.ok(second);
  assert.equal(env.MISAKANET_D1.bindSizes.length, afterFirst,
    'a warm memo must serve the second read without any new bucket statement');
  assert.equal(second.metrics.rows_read, 1, 'the second load reads only the meta row, zero bucket rows');
  assert.deepEqual(second.index.terms.timeout, first.index.terms.timeout);
  assert.deepEqual(second.index.cjk.terms['代理'], first.index.cjk.terms['代理']);
});

test('term-postings memo: a new sync generation re-reads D1 instead of serving stale terms', async () => {
  resetTermPostingsMemo();
  const env = d1TermEnv(PACKED);
  env.MISAKANET_TERM_POSTINGS_MEMO_MS = '600000';
  const load = () => loadTermPostingsIndexFromStore(createD1TermPostingsStore(env), ['timeout'], []);
  await load();
  const afterFirst = env.MISAKANET_D1.bindSizes.length;
  const meta = JSON.parse(PACKED.metaText);
  meta.syncStamp = 'test-sync-next';
  env.MISAKANET_D1.kvStore.set(TERM_POSTINGS_META_KEY, { value: JSON.stringify(meta), expires_at: null });
  await load();
  assert.ok(env.MISAKANET_D1.bindSizes.length > afterFirst,
    'a changed syncStamp must invalidate the memo and re-read the bucket');
});

test('term-postings memo: a rejected (missing-bucket) view memoises nothing', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsMemo();
  const d1 = createClosureD1();
  const { env } = makeClosureEnv(d1, '1');
  env.MISAKANET_TERM_POSTINGS_MEMO_MS = '600000';
  const first = await refreshSearchIndex(env);
  assert.equal(first.termPostings.written, true);
  const probe = 'timeout';
  const bucket = termPostingsBucket('en', probe, TERM_POSTINGS_BUCKET_COUNT);
  const original = { ...d1.buckets.get(bucket) };
  const load = () => loadTermPostingsIndexFromStore(createD1TermPostingsStore(env), [probe], []);
  assert.ok(await load(), 'sanity: intact generation loads');
  d1.buckets.delete(bucket);
  resetTermPostingsMemo(); // start cold so the probe is not served from cache
  assert.equal(await load(), null, 'a missing queried bucket must reject the view even with the memo on');
  assert.equal(await load(), null, 'the rejected view must not be memoised as a success');
  d1.buckets.set(bucket, original);
  resetTermPostingsMemo();
  assert.ok(await load(), 'restored bucket loads again');
});

test('resetTermPostingsMemo forces the next read back to D1', async () => {
  resetTermPostingsMemo();
  const env = d1TermEnv(PACKED);
  env.MISAKANET_TERM_POSTINGS_MEMO_MS = '600000';
  const load = () => loadTermPostingsIndexFromStore(createD1TermPostingsStore(env), ['timeout'], []);
  await load();
  const afterFirst = env.MISAKANET_D1.bindSizes.length;
  await load();
  assert.equal(env.MISAKANET_D1.bindSizes.length, afterFirst, 'sanity: warm memo absorbs the second read');
  resetTermPostingsMemo();
  await load();
  assert.ok(env.MISAKANET_D1.bindSizes.length > afterFirst, 'reset must force a fresh D1 read');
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
    batchCalls: 0,
    writeCount: 0,
    failAtWrite: null,
    failIdQuery: false,
    hiddenIds: new Set(),
    async batch(stmts) {
      d1.batchCalls += 1;
      const out = [];
      for (const stmt of stmts) {
        out.push(stmt._isWrite ? await stmt.run() : await stmt.all());
      }
      return out;
    },
    prepare(sql) {
      const text = String(sql);
      statements.push(text);
      if (/SELECT MAX\(synced_at\) AS last FROM lessons/i.test(text)) {
        return {
          bind() { return this; },
          async all() { return { results: [{ last: syncStamp }], meta: { rows_read: 1 } }; },
        };
      }
      if (/SELECT COUNT\(\*\) AS n FROM lessons/i.test(text)) {
        return {
          bind() { return this; },
          async all() { return { results: [{ n: lessons.length }], meta: { rows_read: 1 } }; },
          async first() { return { n: lessons.length }; },
        };
      }
      if (/^SELECT\s+id,\s+status\s+FROM\s+lessons/i.test(text.trim())) {
        return {
          bind() { return this; },
          async all() {
            const rows = ordered.map((lesson) => ({ id: lesson.id, status: lesson.status || '' }));
            return { results: rows, meta: { rows_read: rows.length } };
          },
        };
      }
      if (/FROM lessons/i.test(text) && /ORDER BY updated DESC/i.test(text)) {
        const selected = (/^SELECT\s+(.+?)\s+FROM/s.exec(text)?.[1] || '')
          .split(',').map((part) => part.trim()).filter(Boolean);
        const idInMatch = /WHERE\s+id\s+IN\s*\(([^)]*)\)/i.exec(text);
        const buildRows = (args) => {
          let chosen = ordered.filter((lesson) => !d1.hiddenIds.has(String(lesson.id)));
          if (idInMatch) {
            const count = idInMatch[1].split(',').map((x) => x.trim()).filter(Boolean).length;
            const ids = new Set((args || []).slice(0, count).map(String));
            chosen = chosen.filter((lesson) => ids.has(String(lesson.id)));
          }
          return chosen.map((lesson) => {
            const out = {};
            for (const col of selected) {
              let value = lesson[col];
              if (col === 'tags') value = JSON.stringify(lesson.tags || []);
              if (col === 'frontmatter') value = lesson.frontmatter || '{}';
              out[col] = value == null ? '' : value;
            }
            return out;
          });
        };
        const stmt = {
          _args: [],
          bind(...args) { stmt._args = args; return stmt; },
          async all() {
            if (idInMatch && d1.failIdQuery) {
              throw new Error('D1_ERROR: simulated top-k id lookup failure');
            }
            const rows = buildRows(stmt._args);
            return { results: rows, meta: { rows_read: rows.length } };
          },
        };
        return stmt;
      }
      if (/INSERT INTO term_postings_buckets/i.test(text)) {
        const stmt = {
          _isWrite: true,
          bind(...args) { stmt.args = args; return stmt; },
          async run() {
            if (failMode === 'missing') {
              throw new Error('D1_ERROR: no such table: term_postings_buckets');
            }
            if (failMode === 'write') throw new Error('D1_ERROR: simulated write failure');
            d1.writeCount += 1;
            if (d1.failAtWrite !== null && d1.writeCount === d1.failAtWrite) {
              throw new Error('D1_ERROR: simulated midway write failure');
            }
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

async function apiLessonsSearch(env, query, extra = '') {
  return await worker.fetch(new Request(
    `https://misakanet.org/api/lessons?q=${encodeURIComponent(query)}${extra}`,
  ), env);
}

async function closureSearch(env, query, ctx = undefined, top = 5) {
  const response = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${E2E_TOKEN}`, 'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18', 'Origin': 'https://misakanet.org',
      'CF-Connecting-IP': '198.51.100.77',
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_search', arguments: { query, top } },
    }),
  }), env, ctx);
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

  resetTermPostingsShadowStats();
  const shadow = await closureSearch(env, 'pip install timeout');
  assert.equal(shadow.source, 'worker-bm25');
  assert.ok(shadow.results.length > 0, JSON.stringify(shadow));
  assert.equal('phaseMs' in shadow, false, 'shadow mode must not expose internal phaseMs publicly');
  const shadowStatus = await searchIndexStatus(env);
  const summary = shadowStatus.termPostings.shadowSummary;
  assert.equal(summary.lastParity, true, JSON.stringify(summary));
  assert.ok(summary.maxBytes > 0 && summary.maxBytes < 80 * 1024, JSON.stringify(summary));
  assert.ok(summary.maxBuckets > 0 && summary.maxBuckets <= 8, JSON.stringify(summary));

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

    resetTermPostingsShadowStats();
    env.MISAKANET_TERM_POSTINGS = 'shadow';
    const payload = await closureSearch(env, 'pip install timeout');
    assert.equal(payload.source, 'worker-bm25');
    assert.ok(payload.results.length > 0, JSON.stringify(payload));
    assert.equal('phaseMs' in payload, false, 'shadow mode must not expose internal phaseMs');
    const status = await searchIndexStatus(env);
    const summary = status.termPostings.shadowSummary;
    assert.equal(summary.lastParity, null);
    assert.ok(summary.unavailable >= 1, JSON.stringify(summary));
    assert.equal(summary.parityMismatches, 0);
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


// ── P0-1: on mode skips whole-corpus/BM25 reads and enriches only top-k ───────

test('on mode answers from term postings + top-k D1 rows without full loads', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env, wrapped, kvRows } = makeClosureEnv(d1, 'on');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
  assert.equal(d1.batchCalls >= 1, true, 'sidecar publish should use d1.batch when available');

  // Baseline legacy answer (off mode) for equivalence.
  resetReadBurstMemo();
  const off = await closureSearch({ ...env, MISAKANET_TERM_POSTINGS: '0' }, 'pip install timeout');
  assert.ok(off.results.length > 0, JSON.stringify(off));

  // Now measure a cold on-mode search without the lazy legacy fallback.
  resetReadBurstMemo();
  resetLessonsReadState();
  d1.statements.length = 0;
  d1.batchCalls = 0;
  const invokedKvKeys = [];
  const originalGet = env.MISAKANET_KV.get;
  env.MISAKANET_KV.get = async (key, type) => {
    invokedKvKeys.push(key);
    return originalGet(key, type);
  };
  // Keep the KV corpus available so a fallback would be observable.
  assert.ok(kvRows.has('corpus:v1'));

  const on = await closureSearch(env, 'pip install timeout');
  assert.equal(on.source, 'worker-bm25');
  assert.equal('phaseMs' in on, false, 'on mode must not leak internal phaseMs');
  assert.deepEqual(on.results, off.results, 'on mode result shape/content should match legacy');

  assert.equal(invokedKvKeys.includes('corpus:v1'), false,
    'on mode must not call loadLessons/readKvCorpus for the whole corpus');
  const fullLessonStatements = d1.statements.filter(
    (sql) => /FROM lessons/i.test(sql) && !/WHERE\s+id\s+IN\s*\(/i.test(sql),
  );
  assert.equal(fullLessonStatements.length, 0,
    `on mode performed a full lessons read: ${JSON.stringify(fullLessonStatements)}`);
  const topkStatements = d1.statements.filter(
    (sql) => /FROM lessons/i.test(sql) && /WHERE\s+id\s+IN\s*\(/i.test(sql),
  );
  assert.ok(topkStatements.length >= 1, 'on mode must enrich top-k through WHERE id IN');
  assert.match(topkStatements[0], /LIMIT\s+[1-5]\b/i, 'top-k query must be bounded by result count');

  const live = on.results.findIndex((r) => r.id === 'pip-proxy');
  const retired = on.results.findIndex((r) => r.id === 'superseded-old');
  assert.ok(live >= 0 && retired >= 0,
    `both live and superseded fixture rows should be present: ${JSON.stringify(on.results.map((r) => r.id))}`);
  assert.ok(live < retired, 'superseded lesson must rank below live lesson in on mode');
  assert.ok(on.results[0].problem && on.results[0].freshness !== 'unknown',
    `top-k enrichment did not attach public fields: ${JSON.stringify(on.results[0])}`);
});

test('on mode lazily falls back to legacy when term postings are missing or stale', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, 'on');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
  resetReadBurstMemo();

  // Control answer via legacy off path.
  const off = await closureSearch({ ...env, MISAKANET_TERM_POSTINGS: '0' }, 'pip install timeout');
  assert.ok(off.results.length > 0);

  // 1) Missing meta => term postings unavailable.
  resetReadBurstMemo();
  resetLessonsReadState();
  const savedMeta = wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value;
  wrapped.kvStore.delete(TERM_POSTINGS_META_KEY);
  const legacyFromMissing = await closureSearch(env, 'pip install timeout');
  assert.equal(legacyFromMissing.source, 'worker-bm25');
  assert.deepEqual(legacyFromMissing.results, off.results,
    'missing term-postings meta should fall back to the legacy index result');
  assert.ok(env.MISAKANET_KV._store ? true : true, 'sanity');

  // 2) Stale bucket => readTerms rejects the whole view, then legacy fallback.
  resetReadBurstMemo();
  resetLessonsReadState();
  wrapped.kvStore.set(TERM_POSTINGS_META_KEY, { value: savedMeta, expires_at: null });
  const oldBucket = d1.buckets.get(0);
  d1.buckets.set(0, { ...oldBucket, sync_stamp: 'stale-generation' });
  const legacyFromStale = await closureSearch(env, 'pip install timeout');
  assert.equal(legacyFromStale.source, 'worker-bm25');
  assert.deepEqual(legacyFromStale.results, off.results,
    'stale bucket must be rejected and answered by legacy, never half-assembled');
  d1.buckets.set(0, oldBucket);
});

test('MCP on mode filters documents deleted from D1 instead of returning empty shells', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env } = makeClosureEnv(d1, 'on');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));

  resetLessonsReadState();
  resetReadBurstMemo();
  const baseline = await closureSearch(env, 'pip install timeout');
  assert.equal(baseline.source, 'worker-bm25');
  assert.ok(baseline.results.some((r) => r.id === 'pip-proxy'), JSON.stringify(baseline.results));
  assert.ok(baseline.results.some((r) => r.id === 'superseded-old'), JSON.stringify(baseline.results));

  // One matched document deleted after the sidecar was published: drop its zombie shell.
  d1.hiddenIds.add('superseded-old');
  resetLessonsReadState();
  resetReadBurstMemo();
  const partial = await closureSearch(env, 'pip install timeout');
  assert.equal(partial.source, 'worker-bm25');
  assert.ok(partial.results.length > 0, JSON.stringify(partial));
  assert.ok(!partial.results.some((r) => r.id === 'superseded-old'),
    `deleted doc leaked as a result: ${JSON.stringify(partial.results)}`);
  for (const row of partial.results) {
    assert.ok(row.id && row.title,
      `enrichment returned an empty shell: ${JSON.stringify(row)}`);
  }

  // Every matched document deleted: turn the empty set into an honest no_match.
  d1.hiddenIds.add('pip-proxy');
  resetLessonsReadState();
  resetReadBurstMemo();
  const empty = await closureSearch(env, 'pip install timeout');
  assert.equal(empty.no_match, true, JSON.stringify(empty));
  assert.deepEqual(empty.results, []);
});

test('HTTP /api/lessons?q= on mode filters documents deleted from D1 instead of returning empty shells', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env, wrapped, kvRows } = makeClosureEnv(d1, 'on');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));

  kvRows.delete('corpus:v1');
  for (const key of ['corpus:v1', 'proxy:lessons:d1']) wrapped.kvStore.delete(key);
  resetLessonsReadState();
  resetReadBurstMemo();
  const baselineRes = await apiLessonsSearch(env, 'pip install timeout');
  assert.equal(baselineRes.status, 200);
  const baseline = await baselineRes.json();
  assert.ok(baseline.results.some((r) => r.id === 'pip-proxy'), JSON.stringify(baseline.results));
  assert.ok(baseline.results.some((r) => r.id === 'superseded-old'), JSON.stringify(baseline.results));

  d1.hiddenIds.add('superseded-old');
  resetLessonsReadState();
  resetReadBurstMemo();
  const partialRes = await apiLessonsSearch(env, 'pip install timeout');
  assert.equal(partialRes.status, 200);
  const partial = await partialRes.json();
  assert.equal(partial.source, 'worker-bm25');
  assert.ok(partial.results.length > 0, JSON.stringify(partial));
  assert.ok(!partial.results.some((r) => r.id === 'superseded-old'),
    `deleted doc leaked as a result: ${JSON.stringify(partial.results)}`);
  for (const row of partial.results) {
    assert.ok(row.id && row.title && row.path,
      `enrichment returned an empty shell: ${JSON.stringify(row)}`);
  }

  d1.hiddenIds.add('pip-proxy');
  resetLessonsReadState();
  resetReadBurstMemo();
  const emptyRes = await apiLessonsSearch(env, 'pip install timeout');
  assert.equal(emptyRes.status, 200);
  const empty = await emptyRes.json();
  assert.equal(empty.no_match, true, JSON.stringify(empty));
  assert.deepEqual(empty.results, []);
});

test('on mode falls back to legacy when the top-k D1 lookup fails', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env } = makeClosureEnv(d1, 'on');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
  resetReadBurstMemo();

  const baseline = await closureSearch(env, 'pip install timeout');
  assert.ok(baseline.results.length > 0);
  resetReadBurstMemo();
  resetLessonsReadState();
  d1.failIdQuery = true;
  try {
    const fallback = await closureSearch(env, 'pip install timeout');
    assert.equal(fallback.source, 'worker-bm25');
    assert.deepEqual(fallback.results, baseline.results,
      'top-k enrich failure should fall back to legacy and return the same results');
  } finally {
    d1.failIdQuery = false;
  }
});

test('HTTP /api/lessons?q= on mode answers from term postings + top-k D1 rows without full loads', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env, wrapped, kvRows } = makeClosureEnv(d1, 'on');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));

  // Keep caches out of the comparison so both arms read D1.
  kvRows.delete('corpus:v1');
  for (const key of ['corpus:v1', 'proxy:lessons:d1']) wrapped.kvStore.delete(key);
  resetLessonsReadState();
  resetReadBurstMemo();
  const offRes = await apiLessonsSearch({ ...env, MISAKANET_TERM_POSTINGS: '0' }, 'pip install timeout');
  assert.equal(offRes.status, 200);
  const off = await offRes.json();
  assert.equal(off.source, 'worker-bm25');
  assert.ok(off.results.length > 0, JSON.stringify(off));

  // The legacy arm warmed the corpus cache; clear it so an on-mode fallback would be visible.
  kvRows.delete('corpus:v1');
  for (const key of ['corpus:v1', 'proxy:lessons:d1']) wrapped.kvStore.delete(key);
  resetLessonsReadState();
  resetReadBurstMemo();
  d1.statements.length = 0;
  d1.batchCalls = 0;

  const onRes = await apiLessonsSearch(env, 'pip install timeout');
  assert.equal(onRes.status, 200);
  const on = await onRes.json();
  assert.equal(on.source, 'worker-bm25');
  assert.deepEqual(on.results, off.results, 'on-mode HTTP rows must equal the legacy rows');

  const fullLessonStatements = d1.statements.filter(
    (sql) => /FROM lessons/i.test(sql) && !/WHERE\s+id\s+IN\s*\(/i.test(sql),
  );
  assert.equal(fullLessonStatements.length, 0,
    `on-mode HTTP search performed a full lessons read: ${JSON.stringify(fullLessonStatements)}`);
  const topkStatements = d1.statements.filter(
    (sql) => /FROM lessons/i.test(sql) && /WHERE\s+id\s+IN\s*\(/i.test(sql),
  );
  assert.ok(topkStatements.length >= 1, 'on-mode HTTP search must enrich top-k through WHERE id IN');
  assert.ok(d1.statements.some((sql) => /FROM term_postings_buckets/i.test(sql)),
    'on-mode HTTP search must read term postings buckets');
  assert.equal(wrapped.kvStore.has(TERM_POSTINGS_META_KEY), true);

  // Domain/status filters keep legacy semantics on the cold path (statuses come from the
  // term-postings meta written alongside the main index).
  for (const extra of ['&domain=python', '&status=superseded']) {
    resetLessonsReadState();
    resetReadBurstMemo();
    const offFilteredRes = await apiLessonsSearch(
      { ...env, MISAKANET_TERM_POSTINGS: '0' }, 'pip install timeout', extra,
    );
    const offFiltered = await offFilteredRes.json();
    resetLessonsReadState();
    resetReadBurstMemo();
    const onFilteredRes = await apiLessonsSearch(env, 'pip install timeout', extra);
    assert.equal(onFilteredRes.status, 200);
    const onFiltered = await onFilteredRes.json();
    assert.equal(onFiltered.source, 'worker-bm25');
    assert.deepEqual(onFiltered.results, offFiltered.results, `filter ${extra}`);
  }
});

test('HTTP /api/lessons?q= on mode falls back to legacy when term postings meta is missing', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env, wrapped, kvRows } = makeClosureEnv(d1, 'on');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
  kvRows.delete('corpus:v1');
  for (const key of ['corpus:v1', 'proxy:lessons:d1']) wrapped.kvStore.delete(key);
  resetLessonsReadState();
  resetReadBurstMemo();
  const offRes = await apiLessonsSearch({ ...env, MISAKANET_TERM_POSTINGS: '0' }, 'pip install timeout');
  const off = await offRes.json();
  assert.ok(off.results.length > 0, JSON.stringify(off));

  wrapped.kvStore.delete(TERM_POSTINGS_META_KEY);
  kvRows.delete('corpus:v1');
  for (const key of ['corpus:v1', 'proxy:lessons:d1']) wrapped.kvStore.delete(key);
  resetLessonsReadState();
  resetReadBurstMemo();
  d1.statements.length = 0;
  const onRes = await apiLessonsSearch(env, 'pip install timeout');
  assert.equal(onRes.status, 200);
  const on = await onRes.json();
  assert.equal(on.source, 'worker-bm25');
  assert.deepEqual(on.results, off.results);
  assert.ok(d1.statements.some((sql) => /FROM lessons/i.test(sql) && !/WHERE\s+id\s+IN\s*\(/i.test(sql)),
    'missing term postings must take the legacy full-read path');
});

// ── P0-2: double-buffer slot publish + strong read validation ─────────────────

test('consecutive publishes alternate slots at the fixed stride (0..7 then 1024..1031)', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '1');
  const first = await refreshSearchIndex(env);
  assert.equal(first.termPostings.written, true, JSON.stringify(first.termPostings));
  assert.equal(first.termPostings.slot, 0);
  assert.equal(first.termPostings.slotStride, TERM_POSTINGS_SLOT_STRIDE);
  assert.deepEqual([...d1.buckets.keys()].sort((a, b) => a - b), [0, 1, 2, 3, 4, 5, 6, 7]);
  const meta0Text = wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value;
  const meta0 = await unpackTermPostingsMeta(meta0Text);
  assert.equal(meta0.slot, 0);
  assert.equal(meta0.slotStride, TERM_POSTINGS_SLOT_STRIDE);
  assert.equal(meta0.syncStamp, E2E_SYNC);
  assert.equal(meta0.docs.statuses.length, E2E_LESSONS.length);
  assert.ok(meta0.docs.statuses.includes('superseded'));

  const index2 = buildBM25Index(E2E_LESSONS);
  const second = await writeTermPostingsSidecar(env, index2, {
    lessons: E2E_LESSONS, syncStamp: '2026-12-17 02:03:04',
  });
  assert.equal(second.written, true, JSON.stringify(second));
  assert.equal(second.slot, 1);
  assert.equal(second.slotStride, TERM_POSTINGS_SLOT_STRIDE);
  assert.equal(second.syncStamp, '2026-12-17 02:03:04');
  for (let bucket = 0; bucket < TERM_POSTINGS_BUCKET_COUNT; bucket += 1) {
    const physical = TERM_POSTINGS_SLOT_STRIDE + bucket;
    assert.equal(d1.buckets.get(physical).sync_stamp, '2026-12-17 02:03:04');
  }
  for (let bucket = 0; bucket < TERM_POSTINGS_BUCKET_COUNT; bucket += 1) {
    assert.equal(d1.buckets.get(bucket).sync_stamp, E2E_SYNC, 'old slot rows must stay untouched');
  }
  const meta1 = await unpackTermPostingsMeta(wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value);
  assert.equal(meta1.slot, 1);
  assert.equal(meta1.slotStride, TERM_POSTINGS_SLOT_STRIDE);
  assert.equal(meta1.syncStamp, '2026-12-17 02:03:04');

  // Reading follows the newly published slot 1.
  const terms = termsFor(scoringQueryFor('pip install timeout', {}), 'pip install timeout');
  const loaded = await loadTermPostingsIndexFromStore(
    createD1TermPostingsStore(env), terms.enTerms, terms.cjkTerms,
  );
  assert.ok(loaded);
  assert.equal(loaded.meta.slot, 1);
  assert.equal(loaded.metrics.slot, 1);

  // Rollback: restoring the old meta still reads the untouched slot 0 view.
  wrapped.kvStore.set(TERM_POSTINGS_META_KEY, { value: meta0Text, expires_at: null });
  const rolledBack = await loadTermPostingsIndexFromStore(
    createD1TermPostingsStore(env), terms.enTerms, terms.cjkTerms,
  );
  assert.ok(rolledBack, 'old meta should remain readable after a newer generation exists');
  assert.equal(rolledBack.meta.slot, 0);
  assert.equal(rolledBack.meta.syncStamp, E2E_SYNC);
});

test('expanding buckets 8 -> 16 writes the inactive slot without overwriting the active slot', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '1');
  const index = buildBM25Index(E2E_LESSONS);
  const first = await writeTermPostingsSidecar(env, index, {
    lessons: E2E_LESSONS, syncStamp: '2026-12-17 01:00:00',
  });
  const active = await writeTermPostingsSidecar(env, index, {
    lessons: E2E_LESSONS, syncStamp: '2026-12-17 02:00:00',
  });
  assert.equal(first.slot, 0);
  assert.equal(active.slot, 1);
  assert.equal(active.slotStride, TERM_POSTINGS_SLOT_STRIDE);
  const activeRows = [...Array(TERM_POSTINGS_BUCKET_COUNT)].map((_, bucket) => ({
    ...d1.buckets.get(TERM_POSTINGS_SLOT_STRIDE + bucket),
  }));

  const expanded = await publishTermPostingsSlot(env, wrapped, index, 0, '2026-12-17 03:00:00', {
    lessons: E2E_LESSONS,
    bucketCount: 16,
  });
  assert.equal(expanded.written, true, JSON.stringify(expanded));
  assert.equal(expanded.buckets, 16);
  assert.equal(expanded.slotStride, TERM_POSTINGS_SLOT_STRIDE);
  for (let bucket = 0; bucket < 16; bucket += 1) {
    assert.equal(d1.buckets.get(bucket).sync_stamp, '2026-12-17 03:00:00');
  }
  for (let bucket = 0; bucket < TERM_POSTINGS_BUCKET_COUNT; bucket += 1) {
    assert.deepEqual(
      d1.buckets.get(TERM_POSTINGS_SLOT_STRIDE + bucket),
      activeRows[bucket],
      `active slot row ${bucket} must survive the expanded inactive-slot write`,
    );
  }
  const meta = await unpackTermPostingsMeta(wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value);
  assert.equal(meta.slot, 0);
  assert.equal(meta.bucketCount, 16);
  assert.equal(meta.slotStride, TERM_POSTINGS_SLOT_STRIDE);
  assert.equal(meta.syncStamp, '2026-12-17 03:00:00');
});

test('legacy meta without slotStride reads slot 1 at the old bucketCount stride', async () => {
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '1');
  const small = buildBM25Index(E2E_LESSONS);
  const packed = await packTermPostings(small, {
    bucketCount: 8, slot: 1, syncStamp: 'legacy-sync',
  });
  const legacyMeta = JSON.parse(packed.metaText);
  delete legacyMeta.slotStride;
  for (const bucket of packed.buckets) {
    const physical = 8 + bucket.bucket;
    d1.buckets.set(physical, {
      bucket: physical, payload: bucket.text, version: 1, sync_stamp: 'legacy-sync',
    });
  }
  wrapped.kvStore.set(TERM_POSTINGS_META_KEY, {
    value: JSON.stringify(legacyMeta), expires_at: null,
  });
  const terms = termsFor(scoringQueryFor('pip install timeout', {}), 'pip install timeout');
  const loaded = await loadTermPostingsIndexFromStore(
    createD1TermPostingsStore(env), terms.enTerms, terms.cjkTerms,
  );
  assert.ok(loaded, 'legacy meta without slotStride must stay readable');
  assert.equal(loaded.meta.slot, 1);
  assert.equal(loaded.meta.slotStride, 8, 'legacy fallback is meta.bucketCount');
  assert.equal(termPostingsSlotStride(loaded.meta), 8);
  assert.deepEqual(loaded.index.terms.timeout, small.terms.timeout);
});

test('a legacy meta without slotStride migrates into the new-stride slot without overwriting old rows', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '1');
  const small = buildBM25Index(E2E_LESSONS);
  const packed = await packTermPostings(small, {
    bucketCount: 8, slot: 1, syncStamp: 'legacy-sync',
  });
  const legacyMeta = JSON.parse(packed.metaText);
  delete legacyMeta.slotStride;
  for (const bucket of packed.buckets) {
    const physical = 8 + bucket.bucket;
    d1.buckets.set(physical, {
      bucket: physical, payload: bucket.text, version: 1, sync_stamp: 'legacy-sync',
    });
  }
  const oldRows = [...Array(8)].map((_, bucket) => ({ ...d1.buckets.get(8 + bucket) }));
  wrapped.kvStore.set(TERM_POSTINGS_META_KEY, {
    value: JSON.stringify(legacyMeta), expires_at: null,
  });
  const migrated = await writeTermPostingsSidecar(env, small, {
    lessons: E2E_LESSONS, syncStamp: 'new-sync',
  });
  assert.equal(migrated.written, true, JSON.stringify(migrated));
  assert.equal(migrated.slot, 1);
  assert.equal(migrated.slotStride, TERM_POSTINGS_SLOT_STRIDE);
  for (let bucket = 0; bucket < 8; bucket += 1) {
    assert.deepEqual(d1.buckets.get(8 + bucket), oldRows[bucket],
      `legacy slot row ${bucket} must stay untouched while its meta is still readable`);
    assert.equal(d1.buckets.get(TERM_POSTINGS_SLOT_STRIDE + bucket).sync_stamp, 'new-sync');
  }
  const meta = await unpackTermPostingsMeta(wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value);
  assert.equal(meta.slot, 1);
  assert.equal(meta.slotStride, TERM_POSTINGS_SLOT_STRIDE);
  assert.equal(meta.syncStamp, 'new-sync');
});

test('sidecar statuses map lessons by doc id when backfill rows arrive out of order', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const lessons = [
    { id: 'status-a', title: 'status alpha widget', domain: 'x', status: 'published',
      tags: ['a'], path: 'lessons/a.md', summary: 'alpha', preview: 'alpha widget body' },
    { id: 'status-b', title: 'status beta widget', domain: 'x', status: 'superseded',
      tags: ['b'], path: 'lessons/b.md', summary: 'beta', preview: 'beta widget body' },
    { id: 'status-c', title: 'status gamma widget', domain: 'x', status: 'draft',
      tags: ['c'], path: 'lessons/c.md', summary: 'gamma', preview: 'gamma widget body' },
  ];
  const shuffled = [lessons[2], lessons[0], lessons[1]];
  const index = buildBM25Index(lessons);
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '1');
  const outcome = await writeTermPostingsSidecar(env, index, {
    lessons: shuffled, syncStamp: 'status-sync',
  });
  assert.equal(outcome.written, true, JSON.stringify(outcome));
  const meta = await unpackTermPostingsMeta(wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value);
  assert.deepEqual(meta.docs.ids, index.docs.map((doc) => doc.id));
  assert.deepEqual(
    meta.docs.statuses,
    index.docs.map((doc) => lessons.find((lesson) => lesson.id === doc.id).status),
  );
  assert.notDeepEqual(meta.docs.statuses, shuffled.map((lesson) => lesson.status),
    'positional statuses would silently mislabel a reordered backfill');
});

test('MCP top=50 is clamped to 40 and every returned row keeps its top-k enrichment', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  assert.equal(SEARCH_TOP_MAX, 40);
  assert.equal(clampSearchTop(50), 40);
  assert.equal(clampSearchTop(0), 1);
  assert.equal(clampSearchTop(-9), 1);
  assert.equal(clampSearchTop(undefined), 5);
  assert.equal(clampSearchTop('not-a-number'), 5);

  // 100 docs with 45 matching the query (three informative terms, each df 30/100 = the 30% ceiling;
  // every matching doc carries 2 of 3 terms = 0.67 IDF coverage, passing the 0.55 floor). That is
  // enough matches to see whether top=50 is clamped or returns 50 rows with an unenriched tail.
  const pairTerms = [['alpha', 'bravo'], ['alpha', 'charlie'], ['bravo', 'charlie']];
  const many = Array.from({ length: 100 }, (_, i) => {
    const pair = i < 45 ? pairTerms[Math.floor(i / 15)] : [];
    const body = pair.length ? `${pair.join(' ')} widget body ${i}` : `unrelated filler widget ${i}`;
    return {
      id: `bulk-${i}`, title: `bulk case ${i}`, domain: 'python',
      status: 'published', tags: ['bulk'], path: `lessons/contrib/bulk-${i}.md`,
      summary: body, problem: body, root_cause: 'filler cause', solution: 'filler fix',
      content_md: body, updated: `2026-12-${String((i % 28) + 1).padStart(2, '0')}`,
      created: '2026-12-01',
    };
  });
  const d1 = createClosureD1({ lessons: many });
  const { env } = makeClosureEnv(d1, 'on');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true, JSON.stringify(refreshed));
  resetReadBurstMemo();
  resetLessonsReadState();
  d1.statements.length = 0;
  const payload = await closureSearch(env, 'alpha bravo charlie', undefined, 50);
  assert.equal(payload.source, 'worker-bm25');
  assert.equal(payload.results.length, SEARCH_TOP_MAX,
    'top=50 must clamp at the bounded enrichment window, not return unenriched tail rows');
  const enriched = payload.results.filter((row) =>
    row && typeof row.problem === 'string' && row.problem.length > 0);
  assert.equal(enriched.length, SEARCH_TOP_MAX, 'every returned row must carry enriched problem text');
  const topkStatements = d1.statements.filter(
    (sql) => /FROM lessons/i.test(sql) && /WHERE\s+id\s+IN\s*\(/i.test(sql),
  );
  assert.ok(topkStatements.length >= 1);
  assert.ok(topkStatements.every((sql) => /LIMIT\s+[1-9]\d*\b/i.test(sql)),
    'top-k enrichment stays bounded');
});

test('a midway slot write failure leaves the active meta/slot readable', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '1');
  const first = await refreshSearchIndex(env);
  assert.equal(first.termPostings.written, true);
  const metaBefore = wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value;
  const slot0Before = [0, 1, 2, 3, 4, 5, 6, 7].map((b) => ({ ...d1.buckets.get(b) }));
  const terms = termsFor(scoringQueryFor('pip install timeout', {}), 'pip install timeout');

  const index2 = buildBM25Index(E2E_LESSONS);
  d1.failAtWrite = d1.writeCount + 4;
  const failed = await writeTermPostingsSidecar(env, index2, {
    lessons: E2E_LESSONS, syncStamp: '2026-12-17 02:03:04',
  });
  assert.equal(failed.written, false, JSON.stringify(failed));
  assert.match(failed.error, /midway write failure/);
  assert.equal(wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value, metaBefore,
    'failed sidecar must not switch meta');
  assert.deepEqual(
    [0, 1, 2, 3, 4, 5, 6, 7].map((b) => d1.buckets.get(b)),
    slot0Before,
    'active slot rows must be untouched by a failed inactive-slot write',
  );
  const loaded = await loadTermPostingsIndexFromStore(
    createD1TermPostingsStore(env), terms.enTerms, terms.cjkTerms,
  );
  assert.ok(loaded);
  assert.equal(loaded.meta.slot, 0);
  assert.equal(loaded.meta.syncStamp, E2E_SYNC);
  const loadedMeta = await unpackTermPostingsMeta(metaBefore);
  assert.equal(loadedMeta.slot, 0);
});

test('concurrent reader during an inactive-slot write always sees the old consistent view', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '1');
  const first = await refreshSearchIndex(env);
  assert.equal(first.termPostings.written, true);
  const terms = termsFor(scoringQueryFor('pip install timeout', {}), 'pip install timeout');
  const oldLoaded = await loadTermPostingsIndexFromStore(
    createD1TermPostingsStore(env), terms.enTerms, terms.cjkTerms,
  );
  assert.ok(oldLoaded);

  const originalBatch = wrapped.batch;
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  let paused;
  const started = new Promise((resolve) => { paused = resolve; });
  wrapped.batch = async (stmts) => {
    if (stmts[0] && stmts[0]._isWrite) {
      const out = [];
      for (let i = 0; i < stmts.length; i += 1) {
        out.push(await stmts[i].run());
        if (i === 3) { paused(); await gate; }
      }
      return out;
    }
    return await originalBatch(stmts);
  };

  const index2 = buildBM25Index(E2E_LESSONS);
  const pendingWrite = writeTermPostingsSidecar(env, index2, {
    lessons: E2E_LESSONS, syncStamp: '2026-12-17 02:03:04',
  });
  await started;
  const duringWrite = await loadTermPostingsIndexFromStore(
    createD1TermPostingsStore(env), terms.enTerms, terms.cjkTerms,
  );
  assert.ok(duringWrite, 'reader must see the old slot while the new slot is mid-write');
  assert.equal(duringWrite.meta.slot, 0);
  assert.equal(duringWrite.meta.syncStamp, E2E_SYNC);
  assert.deepEqual(duringWrite.index.terms.timeout, oldLoaded.index.terms.timeout);
  release();
  const outcome = await pendingWrite;
  assert.equal(outcome.written, true, JSON.stringify(outcome));
  const afterWrite = await loadTermPostingsIndexFromStore(
    createD1TermPostingsStore(env), terms.enTerms, terms.cjkTerms,
  );
  assert.ok(afterWrite);
  assert.equal(afterWrite.meta.slot, 1);
  assert.equal(afterWrite.meta.syncStamp, '2026-12-17 02:03:04');
  assert.equal(wrapped.kvStore.get(TERM_POSTINGS_META_KEY) !== null, true);
  wrapped.batch = originalBatch;
});

test('any bucket with missing row or mismatched sync_stamp/version rejects the whole view', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env } = makeClosureEnv(d1, '1');
  const first = await refreshSearchIndex(env);
  assert.equal(first.termPostings.written, true);
  const probeTerm = 'timeout';
  const bucket = termPostingsBucket('en', probeTerm, TERM_POSTINGS_BUCKET_COUNT);
  const original = { ...d1.buckets.get(bucket) };
  const store = () => createD1TermPostingsStore(env);
  const loadProbe = () => loadTermPostingsIndexFromStore(store(), [probeTerm], []);
  assert.ok(await loadProbe(), 'sanity: intact generation loads');

  d1.buckets.delete(bucket);
  assert.equal(await loadProbe(), null, 'a missing queried bucket must reject the view');
  d1.buckets.set(bucket, original);

  d1.buckets.set(bucket, { ...original, sync_stamp: 'old-sync' });
  assert.equal(await loadProbe(), null, 'sync_stamp mismatch must reject the view');
  d1.buckets.set(bucket, original);

  d1.buckets.set(bucket, { ...original, version: 99 });
  assert.equal(await loadProbe(), null, 'version mismatch must reject the view');
  d1.buckets.set(bucket, original);
  assert.ok(await loadProbe(), 'restored bucket loads again');
});

test('shadow unavailability is counted instead of looking like zero mismatches', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1({ failMode: 'missing' });
  const { env } = makeClosureEnv(d1, '1');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true);
  assert.equal(refreshed.termPostings.written, false);

  env.MISAKANET_TERM_POSTINGS = 'shadow';
  resetReadBurstMemo();
  const result = await closureSearch(env, 'pip install timeout');
  assert.equal(result.source, 'worker-bm25');
  assert.ok(result.results.length > 0);
  assert.equal('phaseMs' in result, false, 'shadow unavailability must not expose phaseMs');

  const response = await worker.fetch(new Request('https://misakanet.org/api/search-index'), env);
  const status = await response.json();
  assert.equal(status.termPostings.mode, 'shadow');
  assert.ok(status.termPostings.shadowSummary.unavailable >= 1,
    `unavailable shadow comparisons must be visible: ${JSON.stringify(status.termPostings.shadowSummary)}`);
  assert.ok(status.termPostings.shadowSummary.comparisons >= 1);
  assert.equal(status.termPostings.shadowSummary.lastParity, null);
});


test('an empty syncStamp gets a stable non-empty build stamp persisted to meta and buckets', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '1');
  const index = buildBM25Index(E2E_LESSONS);
  index.syncStamp = '';
  const outcome = await writeTermPostingsSidecar(env, index, { lessons: E2E_LESSONS });
  assert.equal(outcome.written, true, JSON.stringify(outcome));
  assert.match(outcome.syncStamp, /^built:/);
  const meta = await unpackTermPostingsMeta(wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value);
  assert.equal(meta.syncStamp, outcome.syncStamp);
  assert.equal(meta.slot, 0);
  for (let bucket = 0; bucket < 8; bucket += 1) {
    assert.equal(d1.buckets.get(bucket).sync_stamp, outcome.syncStamp);
  }
  const terms = termsFor(scoringQueryFor('pip install timeout', {}), 'pip install timeout');
  const loaded = await loadTermPostingsIndexFromStore(
    createD1TermPostingsStore(env), terms.enTerms, terms.cjkTerms,
  );
  assert.ok(loaded);
  assert.equal(loaded.meta.syncStamp, outcome.syncStamp);
});

test('an empty syncStamp with no built_at still uses a stable hash fallback', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '1');
  const index = buildBM25Index(E2E_LESSONS);
  index.syncStamp = '';
  index.built_at = '';
  const outcome = await writeTermPostingsSidecar(env, index, { lessons: E2E_LESSONS });
  assert.equal(outcome.written, true, JSON.stringify(outcome));
  assert.match(outcome.syncStamp, /^build:[0-9a-f]{8}$/);
  const meta = await unpackTermPostingsMeta(wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value);
  assert.equal(meta.syncStamp, outcome.syncStamp);
});


// ── MN-P1-2: fresh-path sidecar backfill, health truth, AE telemetry ──────────

test('fresh main index backfills missing term postings when shadow/on turns on', async () => {
  const orderedStatus = new Map(E2E_LESSONS.map((l) => [String(l.id), String(l.status || '')]));
  resetLessonsReadState();
  resetReadBurstMemo();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '0');
  const first = await refreshSearchIndex(env);
  assert.equal(first.refreshed, true, JSON.stringify(first));
  assert.equal(first.termPostings.enabled, false);
  assert.equal(wrapped.kvStore.has(TERM_POSTINGS_META_KEY), false);
  assert.equal(d1.buckets.size, 0);

  env.MISAKANET_TERM_POSTINGS = 'on';
  const statementsBeforeBackfill = d1.statements.length;
  const backfilled = await refreshSearchIndex(env);
  assert.equal(backfilled.refreshed, false, 'main index is still fresh');
  assert.equal(backfilled.reason, 'fresh');
  assert.equal(backfilled.termPostings.written, true, JSON.stringify(backfilled.termPostings));
  assert.equal(backfilled.termPostings.buckets, 8);
  assert.equal(backfilled.termPostings.syncStamp, E2E_SYNC);
  assert.equal(d1.buckets.size, 8);
  assert.ok(wrapped.kvStore.has(TERM_POSTINGS_META_KEY));
  const backfillSql = d1.statements.slice(statementsBeforeBackfill).join('\n');
  assert.ok(/SELECT\s+id,\s+status\s+FROM\s+lessons/i.test(backfillSql),
    'sidecar backfill should read only id/status');
  assert.ok(!/content_md/i.test(backfillSql),
    'sidecar backfill must not load the full rich corpus');
  const backfilledMeta = await unpackTermPostingsMeta(wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value);
  assert.deepEqual(
    backfilledMeta.docs.statuses,
    backfilledMeta.docs.ids.map((id) => orderedStatus.get(id)),
  );

  // A second fresh call sees current term meta and skips another write.
  const writesBefore = d1.writeCount;
  const again = await refreshSearchIndex(env);
  assert.equal(again.refreshed, false);
  assert.equal(again.reason, 'fresh');
  assert.equal(again.termPostings, undefined);
  assert.equal(d1.writeCount, writesBefore, 'current term meta must not rewrite buckets every tick');

  // A stale term meta stamp is also repaired on the fresh path (slot rotates 0 -> 1).
  const meta = JSON.parse(wrapped.kvStore.get(TERM_POSTINGS_META_KEY).value);
  meta.syncStamp = 'stale-stamp';
  wrapped.kvStore.set(TERM_POSTINGS_META_KEY, { value: JSON.stringify(meta), expires_at: null });
  const repaired = await refreshSearchIndex(env);
  assert.equal(repaired.refreshed, false);
  assert.equal(repaired.reason, 'fresh');
  assert.equal(repaired.termPostings.written, true, JSON.stringify(repaired.termPostings));
  assert.equal(repaired.termPostings.slot, 1);
});

test('health does not borrow the main BM25 syncStamp when term postings meta is missing', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env, wrapped } = makeClosureEnv(d1, '0');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true);
  env.MISAKANET_TERM_POSTINGS = 'shadow';
  const status = await searchIndexStatus(env);
  assert.equal(wrapped.kvStore.has(TERM_POSTINGS_META_KEY), false);
  assert.equal(status.termPostings.mode, 'shadow');
  assert.equal(status.termPostings.buckets, 0);
  assert.equal(status.termPostings.syncStamp, null,
    'missing term meta must not fall back to the main BM25 syncStamp');
  assert.equal(status.termPostings.lastDualWrite, null);
});

test('shadow and on searches write term-postings bytes/buckets/parity to Analytics Engine', async () => {
  resetLessonsReadState();
  resetReadBurstMemo();
  resetTermPostingsShadowStats();
  const d1 = createClosureD1();
  const { env } = makeClosureEnv(d1, 'shadow');
  const refreshed = await refreshSearchIndex(env);
  assert.equal(refreshed.refreshed, true);
  const points = [];
  env.EVENTS = { writeDataPoint(point) { points.push(point); } };

  const pending = [];
  const ctx = { waitUntil(promise) { pending.push(Promise.resolve(promise)); } };
  const shadow = await closureSearch(env, 'pip install timeout', ctx);
  await Promise.all(pending);
  assert.equal('phaseMs' in shadow, false);
  const shadowPoint = points.find((p) => p.blobs[0] === 'misakanet_search');
  assert.ok(shadowPoint, `no analytics point written: ${JSON.stringify(points)}`);
  assert.ok(shadowPoint.doubles[7] > 0, `double8 termPostingsBytes: ${JSON.stringify(shadowPoint.doubles)}`);
  assert.ok(shadowPoint.doubles[8] > 0, `double9 termPostingsBuckets: ${JSON.stringify(shadowPoint.doubles)}`);
  assert.equal(shadowPoint.doubles[9], 1, `double10 top5Parity: ${JSON.stringify(shadowPoint.doubles)}`);
  assert.ok(Number.isInteger(shadowPoint.doubles[0]) && shadowPoint.doubles[0] >= 0);

  // Miss/no-match path writes the same 10-double shape (empty-vs-empty still parity 1).
  points.length = 0;
  resetReadBurstMemo();
  const miss = await closureSearch(env, 'zzz-no-such-topic-anywhere-999', ctx);
  await Promise.all(pending);
  assert.equal(miss.no_match, true);
  const missPoint = points.find((p) => p.blobs[0] === 'misakanet_search' && p.blobs[3] === 'miss');
  assert.ok(missPoint, JSON.stringify(points));
  assert.equal(missPoint.doubles.length, 10, JSON.stringify(missPoint.doubles));
  assert.equal(missPoint.doubles[9], 1, 'empty old/new top-5 sets are equal => parity 1');

  // On mode writes non-zero bytes/buckets and parity -1 (no shadow comparison).
  env.MISAKANET_TERM_POSTINGS = 'on';
  points.length = 0;
  resetReadBurstMemo();
  const on = await closureSearch(env, 'pip install timeout', ctx);
  await Promise.all(pending);
  assert.equal(on.source, 'worker-bm25');
  assert.equal('phaseMs' in on, false);
  const onPoint = points.find((p) => p.blobs[0] === 'misakanet_search');
  assert.ok(onPoint);
  assert.ok(onPoint.doubles[7] > 0, JSON.stringify(onPoint.doubles));
  assert.ok(onPoint.doubles[8] > 0, JSON.stringify(onPoint.doubles));
  assert.equal(onPoint.doubles[9], -1, JSON.stringify(onPoint.doubles));
});

// ── prototype-key safety + corrupted posting validation ──────────────────────

test('prototype-named terms round-trip without key collisions or prototype leaks', async () => {
  const protoKeys = ['__proto__', 'constructor', 'toString', 'hasOwnProperty'];
  const index = {
    version: 1,
    docCount: 2,
    avgDocLen: 9,
    k1: 1.5,
    b: 0.75,
    docs: [
      { id: 'proto-doc-0', title: '', domain: 'python', path: '', len: 10, status: 'published' },
      { id: 'proto-doc-1', title: '', domain: 'ops', path: '', len: 8, status: 'published' },
    ],
    terms: Object.create(null),
    cjk: {
      version: 1,
      docCount: 2,
      avgDocLen: 9,
      docLen: [10, 8],
      terms: Object.create(null),
    },
  };
  protoKeys.forEach((term, i) => {
    index.terms[term] = {
      df: 1,
      idf: i + 1.25,
      docs: [{
        doc: i % 2,
        tf: i + 1,
        len: i % 2 === 0 ? 10 : 8,
      }],
    };
  });
  index.terms.timeout = { df: 1, idf: 0.5, docs: [{ doc: 0, tf: 1, len: 10 }] };
  index.cjk.terms['__proto__'] = { df: 1, idf: 2.5, docs: [{ doc: 1, tf: 1, len: 8 }] };
  index.cjk.terms.constructor = { df: 1, idf: 3.5, docs: [{ doc: 0, tf: 1, len: 10 }] };

  const packed = await packTermPostings(index, { syncStamp: 'proto-sync' });
  const store = createTermPostingsStore(packed);
  const loaded = await loadTermPostingsIndexFromStore(
    store,
    [...protoKeys, 'timeout', 'valueOf'],
    ['__proto__', 'constructor', 'valueOf'],
  );
  assert.ok(loaded);
  assert.equal(Object.getPrototypeOf(loaded.index.terms), null);
  assert.equal(Object.getPrototypeOf(loaded.index.cjk.terms), null);
  for (const term of protoKeys) {
    assert.equal(
      Object.prototype.hasOwnProperty.call(loaded.index.terms, term), true,
      `missing own key ${term}`,
    );
    assert.deepEqual(loaded.index.terms[term], index.terms[term], `entry ${term}`);
  }
  assert.equal(loaded.index.terms.valueOf, undefined,
    'absent query term must not resolve Object.prototype.valueOf');
  assert.equal(loaded.index.cjk.terms.valueOf, undefined);
  assert.deepEqual(loaded.index.terms.timeout, index.terms.timeout);
  assert.equal(Object.prototype.hasOwnProperty.call(loaded.index.cjk.terms, '__proto__'), true);
  assert.deepEqual(loaded.index.cjk.terms['__proto__'], index.cjk.terms['__proto__']);
  assert.deepEqual(loaded.index.cjk.terms.constructor, index.cjk.terms.constructor);
  assert.equal(loaded.metrics.term_rows, 7, '5 present en terms + 2 present cjk terms = 7');
});

test('createTermPostingsStore skips non-object bucket maps and reads own prototype keys', async () => {
  const BUCKETS = 3;
  const validBucket = termPostingsBucket('en', 'toString', BUCKETS);
  let absentBucketTerm = 'zz-absent';
  for (let i = 0; ; i += 1) {
    const candidate = `zzabsent${i}`;
    if (termPostingsBucket('en', candidate, BUCKETS) !== validBucket) {
      absentBucketTerm = candidate;
      break;
    }
  }
  const validText = JSON.stringify({
    'en:toString': [1.5, [0, 2]],
    '__proto__': [9, [0, 1]],
  });
  const buckets = Array.from({ length: BUCKETS }, (_, bucket) => {
    const text = bucket === validBucket ? validText : (bucket === 0 ? 'null' : '[1,2]');
    return { bucket, text, bytes: Buffer.byteLength(text) };
  });
  const store = createTermPostingsStore({
    bucketCount: BUCKETS,
    metaText: '{}',
    buckets,
  });
  const read = await store.readTerms(['toString'], [], BUCKETS, null);
  assert.equal(read.rows.length, 1);
  assert.equal(read.rows[0].term, 'toString');
  assert.deepEqual(JSON.parse(read.rows[0].payload), [1.5, [0, 2]]);
  const absent = await store.readTerms([absentBucketTerm], ['hasOwnProperty'], BUCKETS, null);
  assert.equal(absent.rows.length, 0,
    'non-object bucket maps must be skipped, never inherited from Object.prototype');
});

test('decodeTermPosting rejects corrupted postings instead of injecting NaN', () => {
  const bad = [
    ['null idf', 'en', JSON.stringify([null, [0, 1]])],
    ['NaN idf', 'en', [NaN, [0, 1]]],
    ['infinite idf', 'en', [Infinity, [0, 1]]],
    ['string idf', 'en', ['1', [0, 1]]],
    ['odd en flat length', 'en', [1, [0, 1, 2]]],
    ['negative en doc', 'en', [1, [-1, 1]]],
    ['fractional en doc', 'en', [1, [0.5, 1]]],
    ['string en doc', 'en', [1, ['0', 1]]],
    ['zero en tf', 'en', [1, [0, 0]]],
    ['negative en tf', 'en', [1, [0, -2]]],
    ['infinite en tf', 'en', [1, [0, Infinity]]],
    ['string en tf', 'en', [1, [0, '1']]],
    ['non-array en flat', 'en', [1, 'not-an-array']],
    ['negative cjk doc', 'cjk', [1, [-1]]],
    ['fractional cjk doc', 'cjk', [1, [1.5]]],
    ['non-array cjk ids', 'cjk', [1, 'not-an-array']],
    ['payload not array', 'en', { idf: 1 }],
  ];
  for (const [label, channel, payload] of bad) {
    assert.throws(
      () => decodeTermPosting(channel, payload, [10, 8], [10, 8]),
      /term posting/,
      label,
    );
  }
  assert.deepEqual(
    decodeTermPosting('en', [1.5, [0, 2, 1, 1]], [10, 8], []),
    { df: 2, idf: 1.5, docs: [{ doc: 0, tf: 2, len: 10 }, { doc: 1, tf: 1, len: 8 }] },
  );
  assert.deepEqual(
    decodeTermPosting('cjk', [2, [1]], [], [10, 8]),
    { df: 1, idf: 2, docs: [{ doc: 1, tf: 1, len: 8 }] },
  );
});
}
