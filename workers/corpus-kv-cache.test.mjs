// The corpus is read from KV, not through D1 (2026-11-17), and it stays in KV for an hour (2026-11-25).
//
// Why KV: the durable cache the corpus used before reads *through* D1 (`storeGet` → `d1.prepare`), so a
// cache hit still billed a row read. Measured on the dashboard 2026-11-13..16: 30k read queries a day
// (flat) against 240M / 1.43B / 1.38B / 1.91B rows read.
//
// Why an hour: measured 2026-11-25 in production. The KV copy was written with a 330 s
// `expirationTtl` and read back with a 300 s window, while searches arrive ~14 times an hour — so the
// key was expired for most of the day (`corpus:v1` answered `key not found` on a direct read) and the
// 4.38 MB corpus was rewritten every 6-7 minutes, always on a search request. That is the shape of the
// phase breakdown: `corpus read` p50 26 ms against p90 5649 ms / p95 9153 ms, 41 of 343 searches over
// 5 s with a 9.07 s median corpus phase among them. The window bought no freshness either —
// `lessons.synced_at` holds one distinct value, because the corpus is written by a sync run and not by
// traffic.
//
// These tests pin the properties that make the cache worth having, and the ones that keep it safe:
//
//   * a fresh KV corpus answers with **zero** D1 statements prepared;
//   * a corpus from minutes ago is served, not rejected (the 300 s regression);
//   * a stale or malformed KV value falls back to D1 and rewrites KV;
//   * the cron warm populates KV without a search behind it;
//   * with no KV binding at all, the previous behaviour is untouched.
//
// Deliberately **not** asserted here: whether the durable `proxy:lessons:d1` shard copy survives. It
// is a D1→D1 duplicate of the `lessons` table, so it is not what makes a search fast, and retiring it
// is a storage decision of its own (#lessons-cache-row-limit) rather than part of this latency fix.
//
// Run: node --test workers/corpus-kv-cache.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import worker, {
  loadLessons,
  resetLessonsReadState,
  lastLessonsReadOf,
  storeKvCorpus,
  warmCorpusCache,
  CORPUS_KV_KEY,
  CORPUS_KV_MAX_AGE_MS,
  CORPUS_KV_META_KEY,
  CORPUS_KV_WARM_MIN_INTERVAL_MS,
} from './register-proxy-sw.js';

const ROWS = [
  { id: 'kv-lesson-one', title: 'One', domain: 'python', tags: ['pip'], status: 'published', summary: 'a' },
  { id: 'kv-lesson-two', title: 'Two', domain: 'git', tags: ['git'], status: 'published', summary: 'b' },
];

/** A KV that records reads/writes (and their options) and can serve one prepared value. */
function kvWith(value, { getThrows = false } = {}) {
  const log = { gets: [], puts: [] };
  return {
    log,
    async get(key, type) {
      log.gets.push(key);
      if (getThrows) throw new Error('kv unavailable');
      // Only the corpus key is prepared: a fake that answered for *every* key would also satisfy the
      // durable store the D1 path reads through, which is a different call site.
      if (key !== CORPUS_KV_KEY || value === undefined) return null;
      return type === 'json' ? value : JSON.stringify(value);
    },
    async put(key, text, options) { log.puts.push({ key, bytes: String(text).length, options }); },
  };
}

/** A D1 binding that counts statements and remembers their text, so "what did this read bill?" is answerable. */
function countingD1(rows = ROWS) {
  const state = { prepares: 0, alls: 0, sql: [] };
  return {
    state,
    prepare(sql) {
      state.prepares += 1;
      state.sql.push(String(sql).replace(/\s+/g, ' ').trim());
      const stmt = {
        bind() { return stmt; },
        async all() { state.alls += 1; return { results: rows }; },
        async first() { state.alls += 1; return rows[0] ?? null; },
        async run() { return { success: true }; },
      };
      return stmt;
    },
    async batch() { return []; },
    async exec() { return { count: 0 }; },
  };
}

function envWith({ kv, d1 } = {}) {
  const env = { REGISTER_TOKEN: 'x', MCP_TOKEN: 'x' };
  if (kv) env.MISAKANET_KV = kv;
  if (d1) env.MISAKANET_D1 = d1;
  return env;
}

/** A KV over a seeded map that records every get/put, so "did the warm write anything?" is exact. */
function kvMap(values = {}) {
  const log = { gets: [], puts: [] };
  const store = new Map(Object.entries(values));
  return {
    log,
    async get(key, type) {
      log.gets.push(key);
      if (!store.has(key)) return null;
      const value = store.get(key);
      if (type === 'json') return typeof value === 'string' ? JSON.parse(value) : value;
      return typeof value === 'string' ? value : JSON.stringify(value);
    },
    async put(key, text) {
      log.puts.push({ key, bytes: String(text).length });
      store.set(key, String(text));
    },
  };
}

const isFullRichSelect = (sql) =>
  /FROM\s+lessons\b/i.test(sql) && /content_md/i.test(sql) && /ORDER BY\s+updated\s+DESC/i.test(sql);

/** A D1 that answers the `MAX(synced_at)` fingerprint and counts full rich lesson SELECTs by shape. */
function stampD1({ rows = ROWS, syncStamp = '2026-12-26 01:00:00' } = {}) {
  const state = { fullRichSelects: 0, prepares: 0, sql: [] };
  return {
    state,
    prepare(sql) {
      state.prepares += 1;
      const text = String(sql).replace(/\s+/g, ' ').trim();
      state.sql.push(text);
      if (/MAX\(synced_at\)/i.test(text)) {
        const stmt = {
          bind() { return stmt; },
          async all() { return { results: [{ last: syncStamp }] }; },
          async first() { return { last: syncStamp }; },
          async run() { return { success: true }; },
        };
        return stmt;
      }
      if (isFullRichSelect(text)) state.fullRichSelects += 1;
      const stmt = {
        bind() { return stmt; },
        async all() { return { results: rows }; },
        async first() { return rows[0] ?? null; },
        async run() { return { success: true }; },
      };
      return stmt;
    },
    async batch() { return []; },
    async exec() { return { count: 0 }; },
  };
}

test.beforeEach(() => resetLessonsReadState());

test('a fresh KV corpus answers without preparing a single D1 statement', async () => {
  const kv = kvWith({ ts: Date.now(), rows: ROWS });
  const d1 = countingD1();
  const rows = await loadLessons(envWith({ kv, d1 }), {});
  assert.deepEqual(rows.map((r) => r.id), ['kv-lesson-one', 'kv-lesson-two']);
  assert.equal(d1.state.prepares, 0, 'a KV hit must not touch D1 at all');
  assert.equal(lastLessonsReadOf().source, 'kv');
});

test('a corpus from ten minutes ago is served, not re-read from D1', async () => {
  // The 300 s window rejected exactly this payload — which is why every search that was not inside a
  // 30 s isolate memo paid 4.38 MB. Age here is well inside the hour and well outside the old window.
  const age = 10 * 60 * 1000;
  assert.ok(age < CORPUS_KV_MAX_AGE_MS);
  const kv = kvWith({ ts: Date.now() - age, rows: ROWS });
  const d1 = countingD1();
  const rows = await loadLessons(envWith({ kv, d1 }), {});
  assert.equal(rows.length, 2);
  assert.equal(d1.state.prepares, 0, 'a ten-minute-old corpus must not cost a D1 read');
  assert.equal(kv.log.puts.length, 0, 'and must not be rewritten either');
  assert.equal(lastLessonsReadOf().source, 'kv');
});

test('a corpus older than the window is re-read from D1 and written back', async () => {
  const kv = kvWith({ ts: Date.now() - CORPUS_KV_MAX_AGE_MS - 1000, rows: ROWS });
  const d1 = countingD1();
  const rows = await loadLessons(envWith({ kv, d1 }), {});
  assert.equal(rows.length, 2);
  assert.ok(d1.state.prepares > 0, 'the stale entry must be re-read from D1');
  assert.equal(kv.log.puts.length, 1, 'and the fresh read must be written back to KV');
  assert.equal(kv.log.puts[0].key, CORPUS_KV_KEY);
});

test('the KV copy is written with an hour of life, not five minutes', async () => {
  const kv = kvWith(undefined);
  assert.equal(await storeKvCorpus(envWith({ kv }), ROWS), true);
  assert.equal(kv.log.puts.length, 1);
  const ttl = kv.log.puts[0].options?.expirationTtl;
  assert.ok(typeof ttl === 'number', 'the write must set an explicit expirationTtl');
  assert.ok(ttl >= 3600, `a KV entry that dies in ${ttl}s cannot survive a sparse traffic hour`);
});

test('a malformed KV value falls back instead of throwing', async () => {
  for (const value of [{ ts: Date.now() }, { rows: [] }, { rows: 'not-an-array' }, null]) {
    resetLessonsReadState();
    const kv = kvWith(value);
    const rows = await loadLessons(envWith({ kv, d1: countingD1() }), {});
    assert.equal(rows.length, 2, `value ${JSON.stringify(value)} must not be served as the corpus`);
  }
});

test('an unreadable KV falls back to D1 rather than failing the search', async () => {
  const kv = kvWith(undefined, { getThrows: true });
  const rows = await loadLessons(envWith({ kv, d1: countingD1() }), {});
  assert.equal(rows.length, 2);
});

test('with no KV binding the previous D1 path is unchanged', async () => {
  const d1 = countingD1();
  const rows = await loadLessons(envWith({ d1 }), {});
  assert.equal(rows.length, 2);
  assert.ok(d1.state.prepares > 0);
});

test('a filtered read still goes to D1 — KV holds the whole corpus, not a view of it', async () => {
  const kv = kvWith({ ts: Date.now(), rows: ROWS });
  const d1 = countingD1();
  await loadLessons(envWith({ kv, d1 }), { domain: 'python' });
  assert.ok(d1.state.prepares > 0, 'filters must not be answered from the unfiltered KV copy');
});

test('the cron warm puts the corpus in KV with no search behind it', async () => {
  const kv = kvWith(undefined);
  const d1 = countingD1();
  assert.equal(await warmCorpusCache(envWith({ kv, d1 })), true);
  assert.equal(kv.log.puts.length, 1);
  assert.equal(kv.log.puts[0].key, CORPUS_KV_KEY);
  // `countingD1` answers `MAX(synced_at)` with a row that carries no `last`, so no sync stamp is
  // available and the freshness gate cannot match — the warm falls through to the full read. That is
  // the documented fallback: a stamp that cannot be read must warm as before, not skip.
  assert.ok(d1.state.sql.some((sql) => /FROM lessons/.test(sql)));
});

test('the cron warm is a no-op without a KV binding', async () => {
  assert.equal(await warmCorpusCache(envWith({ d1: countingD1() })), false);
});

test('the cron warm is a no-op without a D1 binding', async () => {
  assert.equal(await warmCorpusCache(envWith({ kv: kvMap() })), false);
});

// ── the warm freshness gate (2026-12-26) ─────────────────────────────────────────────────────────

const SYNC_STAMP = '2026-12-26 01:00:00';

test('a second warm inside the interval is a no-op: no rich SELECT, no KV write', async () => {
  // The meta a warm leaves behind: written moments ago against the same sync stamp.
  const kv = kvMap({ [CORPUS_KV_META_KEY]: { ts: Date.now(), sync_stamp: SYNC_STAMP } });
  const d1 = stampD1({ syncStamp: SYNC_STAMP });

  const result = await warmCorpusCache(envWith({ kv, d1 }));

  assert.equal(result, false, 'a fresh matching meta must skip the warm');
  assert.equal(d1.state.fullRichSelects, 0, 'the gate must avoid the full rich lessons SELECT');
  assert.equal(kv.log.puts.length, 0, 'the gate must not rewrite the corpus to KV');
});

test('a changed sync stamp forces the warm even inside the interval', async () => {
  const kv = kvMap({
    [CORPUS_KV_META_KEY]: { ts: Date.now(), sync_stamp: '2026-12-25 01:00:00' },
  });
  const d1 = stampD1({ syncStamp: SYNC_STAMP });

  const result = await warmCorpusCache(envWith({ kv, d1 }));

  assert.equal(result, true, 'a new sync stamp must warm, not no-op');
  assert.equal(d1.state.fullRichSelects, 1, 'a stamp change must re-read the corpus once');
  assert.ok(kv.log.puts.some((put) => put.key === CORPUS_KV_KEY),
    'a stamp change must rewrite the corpus');
  assert.ok(kv.log.puts.some((put) => put.key === CORPUS_KV_META_KEY),
    'the warm must refresh the meta so the *next* tick can gate');
});

test('an expired meta ts forces the warm even with the same sync stamp', async () => {
  const kv = kvMap({
    [CORPUS_KV_META_KEY]: {
      ts: Date.now() - CORPUS_KV_WARM_MIN_INTERVAL_MS - 1000,
      sync_stamp: SYNC_STAMP,
    },
  });
  const d1 = stampD1({ syncStamp: SYNC_STAMP });

  const result = await warmCorpusCache(envWith({ kv, d1 }));

  assert.equal(result, true, 'a meta older than the interval must warm');
  assert.equal(d1.state.fullRichSelects, 1);
  assert.ok(kv.log.puts.some((put) => put.key === CORPUS_KV_KEY));
});

test('the warm after a real warm writes the meta with a live stamp', async () => {
  const kv = kvMap();
  const d1 = stampD1({ syncStamp: SYNC_STAMP });

  assert.equal(await warmCorpusCache(envWith({ kv, d1 })), true);
  const metaPut = kv.log.puts.find((put) => put.key === CORPUS_KV_META_KEY);
  assert.ok(metaPut, 'a warm that had a sync stamp must persist the freshness meta');
  const meta = await kv.get(CORPUS_KV_META_KEY, 'json');
  assert.equal(meta.sync_stamp, SYNC_STAMP);
  assert.ok(Number.isFinite(meta.ts) && Date.now() - meta.ts < CORPUS_KV_WARM_MIN_INTERVAL_MS);

  // And the very next warm, pointed at the same store, is the no-op the gate promises.
  const d2 = stampD1({ syncStamp: SYNC_STAMP });
  assert.equal(await warmCorpusCache(envWith({ kv, d1: d2 })), false);
  assert.equal(d2.state.fullRichSelects, 0);
});
