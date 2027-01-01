// Net-D1-1: the 15-minute cron must not read the full rich `lessons` table twice per tick, and a
// fresh index must not require reading the corpus at all — only a stopped clock, a changed sync
// stamp, a new text version/config, a truncated/legacy index, or a missing term-postings sidecar
// may trigger the full rich SELECT.
//
// The D1 stub counts statements by *shape* (`FROM lessons` + `content_md` + `ORDER BY updated DESC`),
// not by `prepare()` total, so an unrelated probe/health statement cannot stand in for the corpus
// read the test is about. Scheduled is driven through the real `worker.scheduled()` and every
// `waitUntil` promise is collected, awaited and checked for rejection.
//
// Run: node --test workers/cron-corpus-read-dedupe.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import worker, {
  BM25_INDEX_KEY,
  BM25_INDEX_HEALTH_KEY,
  CORPUS_KV_KEY,
  INDEX_TEXT_VERSION,
  TERM_POSTINGS_META_KEY,
  readStoredIndex,
  refreshSearchIndex,
  storeGet,
  storePut,
  warmCorpusCache,
} from './register-proxy-sw.js';
import { withKvStore } from './_test-kv-store.mjs';

const SYNC_STAMP = '2026-12-23 01:00:00';

const ROWS = [
  {
    id: 'cron-lesson-a', title: 'pi socket crash', domain: 'ops', status: 'published',
    tags: ['pi', 'cron'], path: 'lessons/ops/cron-lesson-a.md', summary: 'a cron job leaves a socket open',
    problem: 'the service stops answering', root_cause: 'an orphaned socket keeps the port bound',
    solution: 'close the descriptor and rotate the log', verification: 'restart the service twice',
    updated: '2026-12-20', created: '2026-12-19',
    content_md: '## Problem\n\nthe service stops answering\n\n## Solution\n\nclose the descriptor',
    frontmatter: '{}', synced_at: SYNC_STAMP,
  },
  {
    id: 'cron-lesson-b', title: 'd1 query budget', domain: 'ops', status: 'published',
    tags: ['d1', 'cost'], path: 'lessons/ops/cron-lesson-b.md', summary: 'remember the row read budget',
    problem: 'daily reads run out at noon', root_cause: 'a full table scan on every tick',
    solution: 'read metadata first', verification: 'watch the statement count',
    updated: '2026-12-21', created: '2026-12-20',
    content_md: '## Root cause\n\na full table scan on every tick\n\n## Verification\n\nwatch the count',
    frontmatter: '{}', synced_at: SYNC_STAMP,
  },
  {
    id: 'cron-lesson-c', title: 'wsl proxy reset', domain: 'wsl', status: 'published',
    tags: ['wsl'], path: 'lessons/wsl/cron-lesson-c.md', summary: 'wsl loses the http proxy after a reboot',
    problem: 'curl cannot reach github', root_cause: 'the environment is not carried into the distro',
    solution: 'set the proxy in the shell profile', verification: 'run curl to the registry',
    updated: '2026-12-22', created: '2026-12-21',
    content_md: '## Fix\n\nset the proxy in the shell profile\n\n## Verification\n\nrun curl',
    frontmatter: '{}', synced_at: SYNC_STAMP,
  },
];

const isFullRichLessonsSelect = (sql) =>
  /FROM\s+lessons\b/i.test(sql) && /content_md/i.test(sql) && /ORDER BY\s+updated\s+DESC/i.test(sql);

/** A D1 stand-in that counts the full rich lesson SELECT by SQL shape, not by prepare() count. */
function createBaseD1(rows = ROWS, options = {}) {
  const state = {
    rows,
    syncStamp: options.syncStamp === undefined ? SYNC_STAMP : options.syncStamp,
    fullRichSelects: 0,
    failLessonSelects: false,
    sql: [],
    termInserts: 0,
  };
  const termBuckets = new Map();

  const base = {
    state,
    termBuckets,
    prepare(sql) {
      const text = String(sql).replace(/\s+/g, ' ').trim();
      state.sql.push(text);

      if (/MAX\(synced_at\)/i.test(text)) {
        const stmt = {
          bind() { return stmt; },
          async all() { return { results: [{ last: state.syncStamp || null }] }; },
          async first() { return { last: state.syncStamp || null }; },
          async run() { return { success: true }; },
        };
        return stmt;
      }

      if (/SELECT COUNT\(\*\) AS n FROM lessons/i.test(text)) {
        const stmt = {
          bind() { return stmt; },
          async all() { return { results: [{ n: state.rows.length }] }; },
          async first() { return { n: state.rows.length }; },
          async run() { return { success: true }; },
        };
        return stmt;
      }

      if (/INSERT INTO term_postings_buckets/i.test(text)) {
        state.termInserts += 1;
        const stmt = {
          bind(...args) { stmt.args = args; return stmt; },
          async run() {
            if (options.failTermWrites) throw new Error('D1_ERROR: no such table: term_postings_buckets');
            const [bucket, payload, version, sync] = stmt.args;
            termBuckets.set(Number(bucket), { payload, version, sync_stamp: sync });
            return { success: true, meta: { rows_read: 1, rows_written: 1 } };
          },
        };
        return stmt;
      }

      if (/FROM\s+lessons\b/i.test(text)) {
        const rich = isFullRichLessonsSelect(text);
        if (state.failLessonSelects) {
          const stmt = {
            bind() { return stmt; },
            async all() { throw new Error('D1_ERROR: simulated lesson read outage'); },
            async first() { throw new Error('D1_ERROR: simulated lesson read outage'); },
            async run() { throw new Error('D1_ERROR: simulated lesson read outage'); },
          };
          return stmt;
        }
        if (rich) state.fullRichSelects += 1;
        const ordered = [...state.rows].sort((a, b) =>
          String(b.updated || '').localeCompare(String(a.updated || '')));
        const selected = (/^SELECT (.+?)\s+FROM/s.exec(text)?.[1] || '')
          .split(',').map((c) => c.trim()).filter(Boolean);
        const limit = Number(/LIMIT (\d+)/i.exec(text)?.[1] || 100);
        const shape = (row) => {
          const out = {};
          for (const column of selected) {
            if (column === 'tags') out.tags = JSON.stringify(row.tags || []);
            else if (column === 'frontmatter') out.frontmatter = row.frontmatter ?? '{}';
            else out[column] = row[column] ?? '';
          }
          return out;
        };
        const stmt = {
          bind() { return stmt; },
          async all() { return { results: ordered.slice(0, limit).map(shape) }; },
          async first() { return ordered.length ? shape(ordered[0]) : null; },
          async run() { return { success: true }; },
        };
        return stmt;
      }

      // Everything else the cron touches (traffic counters, notices, sweeps, health reads) gets a
      // benign empty/success answer; the assertions are about the lesson-select count.
      const stmt = {
        bind() { return stmt; },
        async all() { return { results: [] }; },
        async first() { return {}; },
        async run() { return { success: true, meta: { changes: 0 } }; },
      };
      return stmt;
    },
    async batch(statements) {
      const results = [];
      for (const stmt of statements) {
        if (stmt && typeof stmt.run === 'function') results.push(await stmt.run());
        else results.push({ success: true, results: [], meta: { changes: 0 } });
      }
      return results;
    },
    async exec() { return { count: 0 }; },
  };

  return wrapKvWrites(withKvStore(base));
}

/** Capture every kv_store write with its bound key, so "fresh did not rewrite the index" is exact. */
function wrapKvWrites(d1) {
  const writes = [];
  d1.kvWrites = writes;
  const original = d1.prepare.bind(d1);
  d1.prepare = (sql) => {
    const stmt = original(sql);
    if (/INSERT INTO kv_store/i.test(String(sql))) {
      const bind = stmt.bind;
      return {
        bind(...args) {
          writes.push({ key: String(args[0]) });
          return bind.apply(stmt, args);
        },
      };
    }
    return stmt;
  };
  return d1;
}

function createKv() {
  const store = new Map();
  const puts = [];
  return {
    store,
    puts,
    async get(key, type) {
      if (!store.has(key)) return null;
      const raw = store.get(key);
      return type === 'json' ? JSON.parse(raw) : raw;
    },
    async put(key, value, options) {
      store.set(key, String(value));
      puts.push({ key, options });
      return { success: true };
    },
    async delete(key) { store.delete(key); },
    async list({ prefix = '' } = {}) {
      return {
        keys: [...store.keys()].filter((key) => key.startsWith(prefix)).map((name) => ({ name })),
        list_complete: true,
      };
    },
  };
}

function createEnv(rows = ROWS, options = {}) {
  const d1 = createBaseD1(rows, options);
  const kv = createKv();
  return {
    env: { REGISTER_TOKEN: 'x', MCP_TOKEN: 'x', MISAKANET_D1: d1, MISAKANET_KV: kv },
    d1,
    kv,
  };
}

function resetCounters(d1) {
  d1.state.fullRichSelects = 0;
  d1.state.sql.length = 0;
  d1.state.termInserts = 0;
  d1.kvWrites.length = 0;
}

async function installFetch(handler) {
  const original = globalThis.fetch;
  globalThis.fetch = handler;
  return () => { globalThis.fetch = original; };
}

/** A benign fetch for scheduled's keepalive probe (and any snapshot read an error path might try). */
async function withOkFetch(run) {
  const restore = await installFetch(async (url) => {
    const text = String(url);
    if (text.includes('lessons')) {
      return { ok: false, status: 503, headers: { get: () => 'text/plain' }, async json() { return {}; } };
    }
    return {
      ok: true,
      status: 200,
      headers: { get: () => 'text/html' },
      body: { async cancel() {} },
      async json() { return {}; },
    };
  });
  try {
    return await run();
  } finally {
    restore();
  }
}

async function withOfflineFetch(run) {
  const restore = await installFetch(async () => ({
    ok: false,
    status: 503,
    headers: { get: () => 'text/plain' },
    body: { async cancel() {} },
    async json() { return {}; },
  }));
  try {
    return await run();
  } finally {
    restore();
  }
}

async function runScheduled(env) {
  const pending = [];
  await worker.scheduled({ cron: '*/15 * * * *' }, env, {
    waitUntil: (promise) => pending.push(Promise.resolve(promise)),
  });
  const settled = await Promise.allSettled(pending);
  const rejected = settled.filter((item) => item.status === 'rejected');
  assert.equal(rejected.length, 0,
    `scheduled left rejected waitUntil promises: ${rejected.map((r) => r.reason?.message).join('; ')}`);
  return settled;
}

async function buildFresh(env) {
  const first = await refreshSearchIndex(env);
  assert.equal(first.refreshed, true, JSON.stringify(first));
}

async function mutateStoredIndex(env, mutate) {
  const index = await readStoredIndex(env);
  assert.ok(index, 'mutation needs a stored index');
  mutate(index);
  await storePut(env, BM25_INDEX_KEY, JSON.stringify(index));
}

test('scheduled tick performs at most one full rich lessons SELECT and still warms KV', async () => {
  const { env, d1, kv } = createEnv();
  await buildFresh(env);
  resetCounters(d1);

  await withOkFetch(async () => {
    await runScheduled(env);
  });

  assert.ok(d1.state.fullRichSelects <= 1,
    `one tick must issue at most one full rich lessons SELECT, saw ${d1.state.fullRichSelects}`);
  assert.equal(d1.state.fullRichSelects, 1,
    'the warm job still reads D1 once per cron; the refresh must share that read, not add a second');
  assert.ok(kv.puts.some((put) => put.key === CORPUS_KV_KEY),
    'the corpus warm must still publish corpus:v1 to KV');
  const stored = await readStoredIndex(env);
  assert.equal(stored.docCount, ROWS.length);
  assert.equal(stored.syncStamp, SYNC_STAMP);
});

test('a changed sync stamp shares one corpus read between warm and refresh (not two)', async () => {
  const { env, d1, kv } = createEnv();
  await buildFresh(env);
  d1.state.syncStamp = '2026-12-23 02:00:00';
  resetCounters(d1);

  await withOkFetch(async () => {
    await runScheduled(env);
  });

  assert.equal(d1.state.fullRichSelects, 1,
    `stale refresh must reuse the warm read; saw ${d1.state.fullRichSelects}`);
  assert.ok(kv.puts.some((put) => put.key === CORPUS_KV_KEY));
  const stored = await readStoredIndex(env);
  assert.equal(stored.syncStamp, '2026-12-23 02:00:00',
    'the refresh must rebuild from the one shared corpus read and record the new stamp');
});

test('a fresh stored index returns fresh with zero full rich reads and no index write', async () => {
  const { env, d1 } = createEnv();
  await buildFresh(env);
  resetCounters(d1);

  const result = await refreshSearchIndex(env);

  assert.equal(result.refreshed, false, JSON.stringify(result));
  assert.equal(result.reason, 'fresh', JSON.stringify(result));
  assert.equal(result.docCount, ROWS.length);
  assert.equal(result.corpusCount, ROWS.length);
  assert.equal(result.textMode, 'rich');
  assert.equal(result.textVersion, INDEX_TEXT_VERSION);
  assert.equal(d1.state.fullRichSelects, 0,
    'freshness must be decided from metadata before loading the corpus');
  assert.ok(!d1.kvWrites.some((write) => write.key === BM25_INDEX_KEY),
    'a fresh index must not be rewritten');
  assert.ok(d1.kvWrites.some((write) => write.key === BM25_INDEX_HEALTH_KEY),
    'the refresh record is still written for observability');
});

test('a changed synced_at forces a rebuild with at least one full rich read', async () => {
  const { env, d1 } = createEnv();
  await buildFresh(env);
  d1.state.syncStamp = '2026-12-23 03:00:00';
  resetCounters(d1);

  const result = await refreshSearchIndex(env);

  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.ok(d1.state.fullRichSelects >= 1,
    `a sync change must re-read the corpus, saw ${d1.state.fullRichSelects}`);
  const stored = await readStoredIndex(env);
  assert.equal(stored.syncStamp, '2026-12-23 03:00:00');
  assert.equal(stored.docCount, ROWS.length);
});

test('an old textVersion forces a rebuild instead of being trusted as fresh', async () => {
  const { env, d1 } = createEnv();
  await buildFresh(env);
  await mutateStoredIndex(env, (index) => { index.textVersion = INDEX_TEXT_VERSION - 1; });
  resetCounters(d1);

  const result = await refreshSearchIndex(env);

  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.ok(d1.state.fullRichSelects >= 1);
  const stored = await readStoredIndex(env);
  assert.equal(stored.textVersion, INDEX_TEXT_VERSION);
});

test('a legacy truncated index with no syncStamp goes through the full read and rebuild', async () => {
  const { env, d1 } = createEnv();
  await buildFresh(env);
  await mutateStoredIndex(env, (index) => {
    delete index.syncStamp;
    index.docCount = 1;
  });
  resetCounters(d1);

  const result = await refreshSearchIndex(env);

  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.ok(d1.state.fullRichSelects >= 1,
    'an index without syncStamp cannot be skipped without reading the corpus');
  const stored = await readStoredIndex(env);
  assert.equal(stored.docCount, ROWS.length);
  assert.equal(stored.syncStamp, SYNC_STAMP);
});

test('a truncated docCount is rebuilt even when syncStamp still matches', async () => {
  const { env, d1 } = createEnv();
  await buildFresh(env);
  await mutateStoredIndex(env, (index) => { index.docCount = 1; });
  resetCounters(d1);

  const result = await refreshSearchIndex(env);

  assert.equal(result.refreshed, true,
    `live COUNT guard must reject a truncated stored index: ${JSON.stringify(result)}`);
  assert.ok(d1.state.fullRichSelects >= 1);
  const stored = await readStoredIndex(env);
  assert.equal(stored.docCount, ROWS.length);
});

test('turning term postings on with missing meta backfills from lightweight statuses, then fresh skips it', async () => {
  const { env, d1 } = createEnv();
  await buildFresh(env);
  env.MISAKANET_TERM_POSTINGS = 'on';
  resetCounters(d1);

  const backfilled = await refreshSearchIndex(env);
  assert.equal(backfilled.refreshed, false, JSON.stringify(backfilled));
  assert.equal(backfilled.reason, 'fresh', JSON.stringify(backfilled));
  assert.equal(backfilled.termPostings?.written, true, JSON.stringify(backfilled.termPostings));
  assert.equal(backfilled.termPostings.buckets, 8);
  assert.equal(d1.state.fullRichSelects, 0,
    'sidecar backfill must use the lightweight id/status read, not the full rich corpus');
  assert.ok(d1.state.sql.some((sql) => /SELECT id, status FROM lessons/i.test(sql)),
    'backfill should read only id/status rows');
  assert.equal(d1.termBuckets.size, 8);
  assert.ok(await storeGet(env, TERM_POSTINGS_META_KEY, 'text'));

  resetCounters(d1);
  const again = await refreshSearchIndex(env);
  assert.equal(again.refreshed, false, JSON.stringify(again));
  assert.equal(again.reason, 'fresh', JSON.stringify(again));
  assert.equal(again.termPostings, undefined, 'current term meta needs no backfill');
  assert.equal(d1.state.fullRichSelects, 0);
  assert.equal(d1.state.termInserts, 0);
  assert.ok(!d1.kvWrites.some((write) => write.key === BM25_INDEX_KEY));
});

test('a shared corpus failure leaves warm and refresh degraded, not silently successful', async () => {
  const { env, d1, kv } = createEnv();
  await buildFresh(env);
  d1.state.syncStamp = '2026-12-23 04:00:00';
  d1.state.failLessonSelects = true;
  resetCounters(d1);
  const before = await readStoredIndex(env);

  await withOfflineFetch(async () => {
    assert.equal(await warmCorpusCache(env), false,
      'a failed corpus read must not report a successful warm');
    assert.ok(!kv.puts.some((put) => put.key === CORPUS_KV_KEY),
      'no corpus may be published from a failed read');

    const refreshed = await refreshSearchIndex(env);
    assert.equal(refreshed.refreshed, false, JSON.stringify(refreshed));
    assert.match(refreshed.reason, /d1 unavailable/i,
      `a failed corpus read must surface a reason: ${JSON.stringify(refreshed)}`);
  });

  const after = await readStoredIndex(env);
  assert.equal(after.syncStamp, before.syncStamp,
    'the previous index must be kept when D1 cannot answer');
  assert.equal(after.docCount, before.docCount);
});

test('scheduled tick with a failed shared read resolves both jobs without publishing', async () => {
  const { env, d1, kv } = createEnv();
  await buildFresh(env);
  d1.state.syncStamp = '2026-12-23 05:00:00';
  d1.state.failLessonSelects = true;
  resetCounters(d1);
  const before = await readStoredIndex(env);

  await withOfflineFetch(async () => {
    await runScheduled(env);
  });

  assert.ok(!kv.puts.some((put) => put.key === CORPUS_KV_KEY),
    'a shared null read must not publish the corpus to KV');
  const after = await readStoredIndex(env);
  assert.equal(after.syncStamp, before.syncStamp,
    'a failed shared read must keep the previous index rather than publish a degraded one');
  assert.equal(after.docCount, before.docCount);
});

test('explicit shared rows/lessons options avoid a second corpus read for standalone calls', async () => {
  const { env, d1, kv } = createEnv();
  resetCounters(d1);
  const rows = [{ id: 'shared-row', title: 'shared row', description: 'carried in by the caller' }];

  assert.equal(await warmCorpusCache(env, { rows }), true);
  assert.equal(d1.state.fullRichSelects, 0, 'provided rows must be used without a D1 read');
  assert.ok(kv.puts.some((put) => put.key === CORPUS_KV_KEY));

  const shaped = [{
    id: 'provided-lesson', title: 'provided lesson', domain: 'ops', status: 'published',
    tags: ['x'], path: 'lessons/ops/provided.md', description: 'a provided body for indexing',
    preview: 'a provided body for indexing', textMode: 'rich',
  }];
  resetCounters(d1);
  const built = await refreshSearchIndex(env, { lessons: shaped });
  assert.equal(built.refreshed, true, JSON.stringify(built));
  assert.equal(built.docCount, 1);
  assert.equal(d1.state.fullRichSelects, 0, 'provided lessons must be used without a D1 read');
});
