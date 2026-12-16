// The published search index used to live in a single D1 row, right at the 2,000,000-byte row cap
// (#6767: 1,987,046 bytes on 2026-12-16T14:01Z, 2,027,398 bytes the day before). This file pins the
// storage-shape fix and the health report around it:
//
//   * a payload over 1.9 MB is split into <= 1.5 MB UTF-8 chunks with a manifest written last;
//   * legacy single-row plain JSON and gzip+base64 rows still load;
//   * a missing chunk is a logged miss, never half an index, and old generations are pruned;
//   * a new index written to KV after a D1 failure is not shadowed by the old D1 row;
//   * `/api/search-index` exposes storedBytes/overRowLimit/sharded/chunks/reason at top level.
//
// Run: node --test workers/search-index-sharding.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import worker, {
  buildBM25Index,
  decodeIndexFromStorage,
  encodeIndexForStorage,
  refreshSearchIndex,
  readStoredIndex,
  writeStoredIndex,
  BM25_INDEX_KEY,
  BM25_INDEX_HEALTH_KEY,
  INDEX_SINGLE_ROW_BYTES,
  INDEX_CHUNK_BYTES,
  INDEX_CHUNK_MARK,
  D1_ROW_LIMIT_BYTES,
  utf8Bytes,
} from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';

const TOKEN = testToken('search-index-sharding');

const SMALL_LESSONS = [
  {
    id: 'pip-timeout-mirror',
    title: 'pip install timeout',
    domain: 'python',
    tags: ['pip', 'network'],
    path: 'lessons/core/pip-timeout-mirror.md',
    summary: 'pip install times out on slow networks; use a mirror.',
    preview: 'Set index-url to a mirror and raise the timeout when the corporate proxy is slow.',
  },
  {
    id: 'dco-signoff',
    title: 'DCO sign-off failed',
    domain: 'git',
    tags: ['github', 'dco'],
    path: 'lessons/core/dco-signoff.md',
    summary: 'GitHub requires DCO sign-off on commits.',
    preview: 'A missing Signed-off-by trailer makes the DCO check fail and block the merge.',
  },
];

/** Deterministic PRNG, so every fixture has the same byte size on every run. */
function rng(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

function randomTokens(next, count, length = 12) {
  const chars = 'abcdefghijklmnopqrstuvwxyz0123456789';
  const out = [];
  for (let i = 0; i < count; i += 1) {
    let word = '';
    for (let j = 0; j < length; j += 1) word += chars[Math.floor(next() * chars.length)];
    out.push(word);
  }
  return out;
}

/**
 * One lesson with enough incompressible vocabulary that the encoded index lands around 1.94 MB:
 * over the 1.9 MB sharding threshold and under D1's 2,000,000-byte cap. That window is exactly why
 * `sharded` and `overRowLimit` are separate fields and must not share a threshold.
 */
function bigLessons(seed = 777, tokenCount = 150_000) {
  const body = randomTokens(rng(seed), tokenCount).join(' ');
  return [{
    id: 'big-0',
    title: 'Big failure',
    domain: 'devops',
    tags: ['big'],
    path: 'lessons/contrib/big-0.md',
    summary: 'summary',
    preview: body,
  }];
}

/** A KV-only store with a per-row cap, matching the shape of D1's row limit. */
function createStore({ rowLimitBytes = Infinity, lessons = SMALL_LESSONS } = {}) {
  const rows = new Map();
  const rejected = [];
  const kv = {
    async get(key, type) {
      if (!rows.has(key)) return null;
      const raw = rows.get(key);
      return type === 'json' ? JSON.parse(raw) : raw;
    },
    async put(key, value) {
      const raw = String(value);
      const bytes = utf8Bytes(raw);
      if (bytes > rowLimitBytes) {
        rejected.push({ key: String(key), bytes });
        throw new Error(`row too large: ${bytes} > ${rowLimitBytes}`);
      }
      rows.set(String(key), raw);
      return { success: true };
    },
    async delete(key) { rows.delete(String(key)); },
  };
  const env = {
    MCP_TOKEN: TOKEN,
    MISAKANET_KV: kv,
    _rows: rows,
    _rejected: rejected,
    _lessons: lessons,
  };
  seedLessons(env, lessons);
  return env;
}

/** Serve the lessons corpus through the cached-payload path (`loadLessons`), no D1 bound. */
function seedLessons(env, lessons = env._lessons) {
  env._seed = { ts: Date.now(), data: lessons };
  env.MISAKANET_KV.get = async (key, type) => {
    if (key === 'proxy:lessons' || key === 'proxy:lessons:d1') {
      return type === 'json' ? env._seed : JSON.stringify(env._seed);
    }
    const raw = env._rows.get(key);
    if (raw === undefined) return null;
    return type === 'json' ? JSON.parse(raw) : raw;
  };
}

async function withWarnings(fn) {
  const lines = [];
  const original = console.warn;
  console.warn = (...args) => lines.push(args.map(String).join(' '));
  try {
    return { result: await fn(), lines };
  } finally {
    console.warn = original;
  }
}

// ── real D1/KV stand-ins for the stale-row scenario ───────────────────────────────────────────────

const D1_LESSONS = [
  {
    id: 'new-one', title: 'new timeout lesson', domain: 'ops', tags: ['new'],
    path: 'lessons/core/new-one.md', summary: 'new proxy timeout',
    problem: 'new problem timeout', root_cause: 'new root cause', solution: 'new solution',
    verification: 'verify', content_md: '# new timeout lesson\n\nnew body timeout',
    updated: '2026-12-16', created: '2026-12-01', synced_at: '2026-12-16 10:00:00',
  },
  {
    id: 'new-two', title: 'new second lesson', domain: 'git', tags: ['git'],
    path: 'lessons/core/new-two.md', summary: 'second lesson body',
    problem: 'second problem', root_cause: 'second root', solution: 'second solution',
    verification: 'verify two', content_md: '# second lesson\n\nsecond body',
    updated: '2026-12-16', created: '2026-12-01', synced_at: '2026-12-16 10:00:00',
  },
];

/**
 * D1 stand-in with a `kv_store` map and a `lessons` projection. `failInsert` / `failDelete` simulate
 * D1 refusing the new index write / refusing to remove the stale row.
 */
function createD1Env({ lessons = D1_LESSONS, kvSeed = new Map(), failInsert = false, failDelete = false } = {}) {
  const kvRows = new Map();
  for (const [key, row] of kvSeed) {
    kvRows.set(String(key), typeof row === 'string' ? { value: row, expires_at: null } : row);
  }
  const ordered = [...lessons].sort((a, b) => String(b.updated || '').localeCompare(String(a.updated || '')));
  const columns = ['id', 'title', 'domain', 'status', 'tags', 'path', 'summary', 'problem',
                   'root_cause', 'solution', 'verification', 'content_md', 'updated', 'created', 'synced_at'];
  const d1 = {
    _kvRows: kvRows,
    prepare(sql) {
      const statement = String(sql);
      const bound = [];
      const stmt = {
        bind(...args) { bound.length = 0; bound.push(...args); return stmt; },
        async first() {
          const out = await stmt.all();
          return (out.results && out.results[0]) || null;
        },
        async all() {
          if (/SELECT COUNT\(\*\) AS n FROM lessons/i.test(statement)) {
            return { results: [{ n: ordered.length }] };
          }
          if (/MAX\(synced_at\)/i.test(statement)) {
            const stamps = ordered.map((row) => row.synced_at).filter(Boolean).sort();
            return { results: [{ last: stamps[stamps.length - 1] || null }] };
          }
          if (/SELECT .+ FROM lessons/is.test(statement)) {
            const selected = (/^SELECT (.+?)\s+FROM/s.exec(statement)?.[1] || '')
              .split(',').map((part) => part.trim()).filter(Boolean);
            return {
              results: ordered.map((row) => {
                const out = {};
                for (const column of selected) {
                  if (column === '*') {
                    for (const key of columns) out[key] = row[key] ?? '';
                    continue;
                  }
                  if (!columns.includes(column)) continue;
                  out[column] = column === 'tags'
                    ? JSON.stringify(row.tags || [])
                    : (row[column] ?? '');
                }
                return out;
              }),
            };
          }
          if (/SELECT value FROM kv_store/i.test(statement)) {
            const row = kvRows.get(String(bound[0]));
            return { results: row ? [{ value: row.value }] : [] };
          }
          return { results: [] };
        },
        async run() {
          if (/^CREATE TABLE|^CREATE INDEX/i.test(statement)) return { success: true, meta: { changes: 0 } };
          if (/^INSERT INTO kv_store/i.test(statement)) {
            const [key, value, expiresAt] = bound;
            if (failInsert) throw new Error('D1 row too large: simulated D1 write failure');
            kvRows.set(String(key), { value: String(value), expires_at: expiresAt || null });
            return { success: true, meta: { changes: 1 } };
          }
          if (/^DELETE FROM kv_store/i.test(statement)) {
            if (failDelete) throw new Error('simulated D1 delete failure');
            const existed = kvRows.delete(String(bound[0]));
            return { success: true, meta: { changes: existed ? 1 : 0 } };
          }
          return { success: true, meta: { changes: 1 } };
        },
      };
      return stmt;
    },
  };
  const kvStore = new Map();
  const kv = {
    async get(key, type) {
      if (!kvStore.has(String(key))) return null;
      const raw = kvStore.get(String(key));
      return type === 'json' ? JSON.parse(raw) : raw;
    },
    async put(key, value) {
      kvStore.set(String(key), String(value));
      return { success: true };
    },
    async delete(key) { kvStore.delete(String(key)); },
  };
  return {
    MCP_TOKEN: TOKEN,
    MISAKANET_D1: d1,
    MISAKANET_KV: kv,
    _kvRows: kvRows,
    _kvStore: kvStore,
  };
}

// ── sharding over 1.9 MB, and the 2 MB overRowLimit threshold ─────────────────────────────────────

test('an index over 1.9 MB is sharded into <= 1.5 MB chunks and reads back complete', async () => {
  const lessons = bigLessons();
  const env = createStore({ rowLimitBytes: D1_ROW_LIMIT_BYTES, lessons });

  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.equal(result.sharded, true, `a >1.9 MB payload must be sharded: ${JSON.stringify(result)}`);
  assert.ok(result.storedBytes > INDEX_SINGLE_ROW_BYTES, JSON.stringify(result));
  assert.ok(result.storedBytes <= D1_ROW_LIMIT_BYTES,
    `the fixture must sit in the 1.9-2.0 MB window: ${JSON.stringify(result)}`);
  assert.equal(result.overRowLimit, false,
    'overRowLimit is D1\'s 2,000,000-byte cap, not the 1.9 MB sharding threshold');
  assert.ok(result.chunks >= 2, JSON.stringify(result));
  assert.deepEqual(env._rejected, [], 'no row we wrote may cross the 2 MB cap');

  const manifest = JSON.parse(env._rows.get(BM25_INDEX_KEY));
  assert.equal(manifest.sharded, true, JSON.stringify(manifest));
  assert.equal(typeof manifest.gen, 'string');
  assert.equal(manifest.chunks, result.chunks, JSON.stringify(manifest));
  assert.equal(manifest.bytes, result.storedBytes, 'manifest bytes are the full encoded payload size');
  assert.ok(utf8Bytes(env._rows.get(BM25_INDEX_KEY)) <= INDEX_SINGLE_ROW_BYTES,
    'the manifest itself is a small row');

  const chunkKeys = [...env._rows.keys()]
    .filter((key) => key.startsWith(`${BM25_INDEX_KEY}${INDEX_CHUNK_MARK}${manifest.gen}:`));
  assert.equal(chunkKeys.length, manifest.chunks, JSON.stringify(chunkKeys));
  for (const key of chunkKeys) {
    assert.ok(utf8Bytes(env._rows.get(key)) <= INDEX_CHUNK_BYTES,
      `chunk over the 1.5 MB budget: ${key} ${utf8Bytes(env._rows.get(key))}`);
    assert.ok(utf8Bytes(env._rows.get(key)) < D1_ROW_LIMIT_BYTES, key);
  }

  // The joined chunks decode to exactly what readStoredIndex returns: no lost or reordered bytes.
  const parts = [];
  for (let i = 0; i < manifest.chunks; i += 1) {
    parts.push(env._rows.get(`${BM25_INDEX_KEY}${INDEX_CHUNK_MARK}${manifest.gen}:${i}`));
  }
  const decodedFromChunks = await decodeIndexFromStorage(parts.join(''));
  const published = await readStoredIndex(env);
  assert.deepEqual(published, decodedFromChunks, 'readStoredIndex must return the complete index');
  assert.equal(published.docCount, lessons.length);
  assert.ok(Object.keys(published.terms).length > 100_000, 'sanity: this is the big fixture');
  assert.equal(published.docs[0].id, 'big-0');

  const body = await (await worker.fetch(new Request('https://misakanet.org/api/search-index'), env)).json();
  assert.equal(body.available, true, JSON.stringify(body).slice(0, 500));
  assert.equal(body.docCount, lessons.length);
  assert.equal(body.storedBytes, result.storedBytes, JSON.stringify(body));
  assert.equal(body.overRowLimit, false, JSON.stringify(body));
  assert.equal(body.sharded, true, JSON.stringify(body));
  assert.equal(body.chunks, result.chunks, JSON.stringify(body));
  assert.equal(body.reason, undefined, 'success omits reason');
  assert.equal(body.lastRefresh.storedBytes, result.storedBytes, JSON.stringify(body.lastRefresh));
  assert.equal(body.lastRefresh.overRowLimit, false, JSON.stringify(body.lastRefresh));
  assert.equal(body.lastRefresh.sharded, true, JSON.stringify(body.lastRefresh));
  assert.equal(body.lastRefresh.chunks, result.chunks, JSON.stringify(body.lastRefresh));
  assert.equal(body.lastRefresh.reason, undefined, JSON.stringify(body.lastRefresh));
});

test('publishing a new generation prunes the old chunks, and an old manifest is a safe miss', async () => {
  const lessons = bigLessons();
  const env = createStore({ rowLimitBytes: D1_ROW_LIMIT_BYTES, lessons });
  const first = await refreshSearchIndex(env);
  assert.equal(first.refreshed, true, JSON.stringify(first));
  assert.equal(first.sharded, true, JSON.stringify(first));

  const oldManifestRaw = env._rows.get(BM25_INDEX_KEY);
  const oldManifest = JSON.parse(oldManifestRaw);
  const oldChunkKeys = [...env._rows.keys()]
    .filter((key) => key.includes(`${INDEX_CHUNK_MARK}${oldManifest.gen}:`));
  assert.equal(oldChunkKeys.length, oldManifest.chunks, oldChunkKeys.join(','));

  // Force a rebuild (docCount changed) and capture the new generation.
  env._lessons = [...lessons, {
    id: 'second-small', title: 'second lesson', domain: 'ops', tags: ['second'],
    path: 'lessons/contrib/second-small.md', summary: 'small', preview: 'small body timeout proxy',
  }];
  seedLessons(env, env._lessons);
  const second = await refreshSearchIndex(env);
  assert.equal(second.refreshed, true, JSON.stringify(second));
  assert.equal(second.sharded, true, JSON.stringify(second));

  const newManifest = JSON.parse(env._rows.get(BM25_INDEX_KEY));
  assert.notEqual(newManifest.gen, oldManifest.gen, 'each publish must carry a unique generation');
  for (const key of oldChunkKeys) {
    assert.equal(env._rows.has(key), false, `old generation chunk accumulated: ${key}`);
  }
  const newChunkKeys = [...env._rows.keys()]
    .filter((key) => key.includes(`${INDEX_CHUNK_MARK}${newManifest.gen}:`));
  assert.equal(newChunkKeys.length, newManifest.chunks, newChunkKeys.join(','));

  // A reader that kept the old manifest after the cleanup sees missing chunks -> logged miss, not a
  // half index. Current readers are unaffected (the new manifest is complete).
  env._rows.set(BM25_INDEX_KEY, oldManifestRaw);
  const { result: oldRead, lines } = await withWarnings(() => readStoredIndex(env));
  assert.equal(oldRead, null, 'an incomplete shard set must never be joined into a half index');
  assert.ok(lines.some((line) => line.includes('incomplete shard set') && line.includes(BM25_INDEX_KEY)),
    `the miss must be logged with its key: ${JSON.stringify(lines)}`);
  const missingBody = await (await worker.fetch(new Request('https://misakanet.org/api/search-index'), env)).json();
  assert.equal(missingBody.available, false, JSON.stringify(missingBody));

  // A single missing chunk in the current generation is also a miss, with both key and generation.
  env._rows.set(BM25_INDEX_KEY, JSON.stringify(newManifest));
  env._rows.delete(newChunkKeys[0]);
  const { result: tornRead, lines: tornLines } = await withWarnings(() => readStoredIndex(env));
  assert.equal(tornRead, null);
  assert.ok(tornLines.some((line) => line.includes('incomplete shard set') &&
    line.includes(`gen=${newManifest.gen}`)), JSON.stringify(tornLines));
});

// ── legacy single-row rows still load ─────────────────────────────────────────────────────────────

test('legacy plain and gzip+base64 single-row indexes still load', async () => {
  const index = buildBM25Index(SMALL_LESSONS, { textMode: 'rich' });
  const env = createStore({ lessons: SMALL_LESSONS });

  env._rows.set(BM25_INDEX_KEY, JSON.stringify(index));
  assert.deepEqual(await readStoredIndex(env), index, 'legacy plain JSON must still decode');
  let body = await (await worker.fetch(new Request('https://misakanet.org/api/search-index'), env)).json();
  assert.equal(body.available, true, JSON.stringify(body));
  assert.equal(body.sharded, false, JSON.stringify(body));
  assert.equal(body.chunks, 1, JSON.stringify(body));

  const encoded = await encodeIndexForStorage(JSON.stringify(index));
  assert.notEqual(encoded, JSON.stringify(index), 'sanity: this is the gzip envelope');
  env._rows.set(BM25_INDEX_KEY, encoded);
  assert.deepEqual(await readStoredIndex(env), index, 'legacy gzip+base64 must still decode');
  body = await (await worker.fetch(new Request('https://misakanet.org/api/search-index'), env)).json();
  assert.equal(body.available, true, JSON.stringify(body));
  assert.equal(body.sharded, false, JSON.stringify(body));
  assert.equal(body.chunks, 1, JSON.stringify(body));
  assert.equal(body.storedBytes, utf8Bytes(encoded), JSON.stringify(body));
  assert.equal(body.overRowLimit, false, JSON.stringify(body));
});

// ── D1 old row must not shadow a newer KV value ───────────────────────────────────────────────────

test('a new KV index survives a D1 write failure when D1 still held the old row', async () => {
  const oldIndex = buildBM25Index([SMALL_LESSONS[0]], { textMode: 'rich' });
  oldIndex.built_at = '2026-12-15T00:00:00Z';
  const oldRow = await encodeIndexForStorage(JSON.stringify(oldIndex));
  const env = createD1Env({
    kvSeed: new Map([[BM25_INDEX_KEY, oldRow]]),
    failInsert: true,
  });
  // The old row really is readable from D1 before the refresh.
  const before = await readStoredIndex(env);
  assert.equal(before.docCount, 1, JSON.stringify(before));

  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.equal(result.docCount, D1_LESSONS.length, JSON.stringify(result));
  assert.ok(env._kvStore.has(BM25_INDEX_KEY), 'the new index landed in KV after D1 refused the insert');
  assert.equal(env._kvRows.has(BM25_INDEX_KEY), false, 'the stale D1 row was removed');

  const after = await readStoredIndex(env);
  assert.equal(after.docCount, D1_LESSONS.length, 'the stale D1 row must not shadow the new KV build');
  assert.notEqual(after.docCount, oldIndex.docCount);
  assert.equal(after.docs.some((doc) => doc.id === 'new-one'), true, JSON.stringify(after.docs));

  const body = await (await worker.fetch(new Request('https://misakanet.org/api/search-index'), env)).json();
  assert.equal(body.available, true, JSON.stringify(body).slice(0, 400));
  assert.equal(body.docCount, D1_LESSONS.length, JSON.stringify(body));
  assert.equal(body.storedBytes, result.storedBytes, JSON.stringify(body));
  assert.equal(body.sharded, false, JSON.stringify(body));
  assert.equal(body.chunks, 1, JSON.stringify(body));
  assert.equal(body.overRowLimit, false, JSON.stringify(body));
});

test('if the stale D1 row cannot be deleted, reads still prefer the newer KV index', async () => {
  const oldIndex = buildBM25Index([SMALL_LESSONS[0]], { textMode: 'rich' });
  oldIndex.built_at = '2026-12-15T00:00:00Z';
  const oldRow = await encodeIndexForStorage(JSON.stringify(oldIndex));
  const env = createD1Env({
    kvSeed: new Map([[BM25_INDEX_KEY, oldRow]]),
    failInsert: true,
    failDelete: true,
  });

  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));
  assert.equal(env._kvRows.has(BM25_INDEX_KEY), true, 'simulated: the stale D1 row is still there');
  assert.ok(env._kvStore.has(BM25_INDEX_KEY), 'and the new build is in KV');

  const after = await readStoredIndex(env);
  assert.equal(after.docCount, D1_LESSONS.length,
    `the read path must prefer KV when the stale D1 row survived: ${JSON.stringify(after)}`);
  const body = await (await worker.fetch(new Request('https://misakanet.org/api/search-index'), env)).json();
  assert.equal(body.docCount, D1_LESSONS.length, JSON.stringify(body));
  assert.equal(body.available, true);
});

// ── top-level health fields on success and failure ────────────────────────────────────────────────

test('GET /api/search-index exposes the storage shape at the top level on a single-row build', async () => {
  const env = createStore({ lessons: SMALL_LESSONS });
  seedLessons(env, SMALL_LESSONS);
  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, true, JSON.stringify(result));

  const body = await (await worker.fetch(new Request('https://misakanet.org/api/search-index'), env)).json();
  assert.equal(body.available, true, JSON.stringify(body));
  assert.equal(body.storedBytes, result.storedBytes, JSON.stringify(body));
  assert.equal(body.overRowLimit, false, JSON.stringify(body));
  assert.equal(body.sharded, false, JSON.stringify(body));
  assert.equal(body.chunks, 1, JSON.stringify(body));
  assert.equal(body.reason, undefined, 'a successful refresh omits reason consistently');
  assert.equal(body.lastRefresh.storedBytes, result.storedBytes, JSON.stringify(body.lastRefresh));
  assert.equal(body.lastRefresh.overRowLimit, false, JSON.stringify(body.lastRefresh));
  assert.equal(body.lastRefresh.sharded, false, JSON.stringify(body.lastRefresh));
  assert.equal(body.lastRefresh.chunks, 1, JSON.stringify(body.lastRefresh));
  assert.equal(body.lastRefresh.reason, undefined, JSON.stringify(body.lastRefresh));
});

test('a refused refresh keeps the old index but makes reason/storedBytes/overRowLimit visible', async () => {
  const index = buildBM25Index(SMALL_LESSONS, { textMode: 'rich' });
  const encoded = await encodeIndexForStorage(JSON.stringify(index));
  const cap = utf8Bytes(encoded) - 1;
  const env = createStore({ rowLimitBytes: cap, lessons: SMALL_LESSONS });

  // A valid old row (one document) so the endpoint has an index to serve while the new publish fails.
  const old = buildBM25Index([SMALL_LESSONS[0]], { textMode: 'rich' });
  old.built_at = '2026-12-01T00:00:00.000Z';
  env._rows.set(BM25_INDEX_KEY, await encodeIndexForStorage(JSON.stringify(old)));

  const result = await refreshSearchIndex(env);
  assert.equal(result.refreshed, false, JSON.stringify(result));
  assert.equal(result.reason, 'storage write failed', JSON.stringify(result));
  assert.equal(result.overRowLimit, false, JSON.stringify(result));
  assert.equal(result.sharded, false, JSON.stringify(result));
  assert.equal(result.chunks, 1, JSON.stringify(result));
  assert.ok(result.storedBytes > cap, JSON.stringify(result));

  const health = JSON.parse(env._rows.get(BM25_INDEX_HEALTH_KEY));
  assert.equal(health.reason, 'storage write failed');
  assert.equal(health.storedBytes, result.storedBytes, JSON.stringify(health));
  assert.equal(health.overRowLimit, false, JSON.stringify(health));

  const body = await (await worker.fetch(new Request('https://misakanet.org/api/search-index'), env)).json();
  assert.equal(body.available, true, 'the previous index is still served by docCount');
  assert.equal(body.docCount, old.docCount, JSON.stringify(body));
  assert.equal(body.reason, 'storage write failed', JSON.stringify(body));
  assert.equal(body.storedBytes, result.storedBytes, JSON.stringify(body));
  assert.equal(body.overRowLimit, false, JSON.stringify(body));
  assert.equal(body.sharded, false, JSON.stringify(body));
  assert.equal(body.chunks, 1, JSON.stringify(body));
  assert.equal(body.lastRefresh.reason, 'storage write failed', JSON.stringify(body.lastRefresh));
  assert.equal(body.lastRefresh.overRowLimit, false, JSON.stringify(body.lastRefresh));
  assert.equal(body.lastRefresh.storedBytes, result.storedBytes, JSON.stringify(body.lastRefresh));
});

test('overRowLimit flips above D1\'s 2,000,000 bytes even though the payload is already sharded', async () => {
  // A payload padded with incompressible tokens so the encoded index crosses D1's cap; the storage
  // layer still shards it into <=1.5 MB rows, and the health report must say the *payload* is over
  // the cap (overRowLimit true) while sharded is also true.
  const index = buildBM25Index(SMALL_LESSONS, { textMode: 'rich' });
  index.padding = randomTokens(rng(999), 220_000).join(' ');
  const encoded = await encodeIndexForStorage(JSON.stringify(index));
  assert.ok(utf8Bytes(encoded) > D1_ROW_LIMIT_BYTES,
    `fixture must exceed D1's cap: ${utf8Bytes(encoded)}`);

  const env = createStore({ rowLimitBytes: D1_ROW_LIMIT_BYTES, lessons: SMALL_LESSONS });
  const stored = await writeStoredIndex(env, encoded);
  assert.equal(stored.written, true, JSON.stringify(stored));
  assert.equal(stored.sharded, true, JSON.stringify(stored));
  assert.equal(stored.overRowLimit, true, JSON.stringify(stored));
  assert.ok(stored.bytes > D1_ROW_LIMIT_BYTES, JSON.stringify(stored));
  assert.ok(stored.chunks >= 2, JSON.stringify(stored));
  assert.deepEqual(env._rejected, [], 'sharding keeps every row under 2 MB');

  const body = await (await worker.fetch(new Request('https://misakanet.org/api/search-index'), env)).json();
  assert.equal(body.available, true, JSON.stringify(body).slice(0, 400));
  assert.equal(body.sharded, true, JSON.stringify(body));
  assert.equal(body.overRowLimit, true, JSON.stringify(body));
  assert.equal(body.storedBytes, stored.bytes, JSON.stringify(body));
  assert.equal(body.chunks, stored.chunks, JSON.stringify(body));
  assert.equal(body.reason, undefined, JSON.stringify(body));
});
