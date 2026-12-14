// `kv_store` TTLs: a 15-minute cache must actually expire within the hour, not at 00:00Z.
//
// Why this file exists (#6705). `storePut` wrote `expires_at` as ISO-8601 (`2026-12-14T20:40:00.000Z`)
// and every predicate compared it to `datetime('now')` (`2026-12-14 20:30:00`) as **text**. `'T'`
// (0x54) sorts after the space (0x20), so a stamp from the same UTC day always compared greater:
// every TTL shorter than 24 hours survived until midnight, and the sweeper never reclaimed it.
//
// Measured on production while auditing the homepage board (2026-12-14 20:06Z): a 900-second cache
// answered `cache: "hit"` with `generated_at 2026-12-14T11:16:05Z` — 8h50m old.
//
// Why it survived its tests: `workers/_test-kv-store.mjs` defaulted its clock to `toISOString()` and
// compared ISO to ISO, which is self-consistent and describes no real SQLite. So this file asserts
// **both** halves:
//
//   * the worker's own SQL (`KV_STORE_GET_SQL`, `KV_STORE_SWEEP_SQL`, `KV_STORE_DDL` are exported for
//     exactly this) run against real SQLite via `node:sqlite`, with fixed same-day stamps — that is
//     the layer that was wrong, and a mock cannot reproduce it;
//   * the write format, because the sweep's index-friendly text comparison is only correct while
//     `expires_at` is written the way `datetime('now')` writes it.
//
// Run: node --test workers/kv-store-expiry.test.mjs
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';
import {
  KV_STORE_DDL,
  KV_STORE_GET_SQL,
  KV_STORE_LIST_LIKE_SQL,
  KV_STORE_LIST_RANGE_SQL,
  KV_STORE_SWEEP_SQL,
  storeExpiresAt,
  storeGet,
  storePut,
} from './register-proxy-sw.js';
import { sqliteNow, withKvStore } from './_test-kv-store.mjs';

/** A database with the worker's own DDL applied — the exported definition, not a copy of it. */
function createStore() {
  const db = new DatabaseSync(':memory:');
  for (const statement of KV_STORE_DDL) db.exec(statement);
  return db;
}

function insert(db, key, expiresAt) {
  db.prepare('INSERT INTO kv_store (key, value, expires_at, updated_at) VALUES (?, ?, ?, datetime(\'now\'))')
    .run(key, `value:${key}`, expiresAt);
  return key;
}

const read = (db, key) => db.prepare(KV_STORE_GET_SQL).all(key)[0] || null;
const sweep = (db, limit = 500) => db.prepare(KV_STORE_SWEEP_SQL).run(limit).changes;

// ── the DDL the test uses is the worker's ────────────────────────────────────

test('the store under test is the table the worker creates', () => {
  // `KV_STORE_DDL` is the worker's own definition (exported); a test that retyped the DDL could stay
  // green against a table the worker no longer creates.
  const db = createStore();
  const columns = db.prepare('PRAGMA table_info(kv_store)').all().map((row) => row.name);
  assert.deepEqual(columns.sort(), ['expires_at', 'key', 'updated_at', 'value']);
});

// ── the regression: a same-day expiry is honoured ───────────────────────────

test('a 15-minute TTL that has just run out is invisible, even inside the same UTC day', () => {
  const db = createStore();
  insert(db, 'same-day-expired', storeExpiresAt(-60));       // 1 minute past its 15-minute TTL
  insert(db, 'still-live', storeExpiresAt(900));             // 15 more minutes
  assert.equal(read(db, 'same-day-expired'), null, 'a reader must not see a value past its TTL');
  assert.equal(read(db, 'still-live').value, 'value:still-live');
});

test('the bug itself: the same stamp compares "unexpired" as text and "expired" parsed', () => {
  // Deterministic, clock-free: a fixed same-day pair. This is the mechanism, not a guess.
  const db = createStore();
  const iso = '2026-01-05T10:00:00.000Z';
  const sqlite = '2026-01-05 10:00:00';
  const row = db.prepare(`SELECT (?1 > ?2) AS text_compare, (datetime(?1) > datetime(?2)) AS parsed_compare`)
    .get(iso, sqlite);
  assert.equal(row.text_compare, 1, "'T' sorts after ' ', so text said: not expired");
  assert.equal(row.parsed_compare, 0, 'parsed, the ISO stamp is the same instant as the SQLite one');
});

test('an ISO row written by an earlier deployment expires on time too', () => {
  // The readers parse instead of comparing text, so legacy rows do not get a free pass until the next
  // day boundary just because they were written before this fix.
  const db = createStore();
  const today = db.prepare("SELECT date('now') AS d").get().d;
  insert(db, 'legacy-iso-expired', `${today}T00:00:01.000Z`);
  assert.equal(read(db, 'legacy-iso-expired'), null);
});

test('a week-long TTL and a NULL expiry are both still readable', () => {
  const db = createStore();
  insert(db, 'week', storeExpiresAt(7 * 86_400));
  insert(db, 'forever', null);
  assert.equal(read(db, 'week').value, 'value:week');
  assert.equal(read(db, 'forever').value, 'value:forever');

  db.prepare(KV_STORE_LIST_RANGE_SQL).all('', 'z', 50);
  const listed = db.prepare(KV_STORE_LIST_RANGE_SQL).all('forever', 'week~', 50).map((row) => row.key);
  assert.deepEqual(listed.sort(), ['forever', 'week'], 'storeList applies the same predicate');
  const liked = db.prepare(KV_STORE_LIST_LIKE_SQL).all('w%', 50).map((row) => row.key);
  assert.deepEqual(liked, ['week']);
});

// ── the sweep: reclaims what expired, keeps what did not, and stays indexed ──

test('the sweeper reclaims expired rows and leaves live ones alone', () => {
  const db = createStore();
  const today = db.prepare("SELECT date('now') AS d").get().d;
  insert(db, 'expired-new-format', storeExpiresAt(-60));
  insert(db, 'expired-yesterday', `${today.slice(0, 8)}${String(Number(today.slice(8)) - 1 || 28).padStart(2, '0')} 12:00:00`);
  insert(db, 'expired-legacy-yesterday', '2020-01-01T12:00:00.000Z');
  insert(db, 'live', storeExpiresAt(3600));
  insert(db, 'forever', null);

  assert.equal(sweep(db), 3);
  const remaining = db.prepare('SELECT key FROM kv_store ORDER BY key').all().map((row) => row.key);
  assert.deepEqual(remaining, ['forever', 'live']);
});

test('the sweep uses the expires_at index rather than scanning the table', () => {
  // The sweep is the one place a `datetime(expires_at)` predicate would cost a full scan of every
  // cached payload and rate window, which is why it compares text (correct while rows are written in
  // SQLite's format). Pinning the plan keeps a future "just wrap it in datetime()" from silently
  // turning a bounded reclaim into a table scan.
  const db = createStore();
  const plan = db.prepare(`EXPLAIN QUERY PLAN ${KV_STORE_SWEEP_SQL}`.replace('?1', '500')).all()
    .map((row) => row.detail).join('\n');
  assert.match(plan, /kv_store_expires_at/, plan);
  assert.doesNotMatch(plan, /SCAN kv_store(?! USING)/, plan);
});

// ── the write side, which is what keeps the sweep's text compare correct ────

test('expires_at is written in the format the comparison expects', () => {
  const stamp = storeExpiresAt(900);
  assert.match(stamp, /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/, stamp);
  assert.equal(stamp.includes('T'), false);
  assert.equal(stamp.includes('Z'), false);
});

test('storePut persists that same format, and the fake compares it as an instant', async () => {
  const db = withKvStore({
    prepare() {
      const stmt = {
        bind() { return stmt; },
        async all() { return { results: [] }; },
        async run() { return { success: true }; },
      };
      return stmt;
    },
  });
  const env = { MISAKANET_D1: db };
  await storePut(env, 'ttl:900', 'v', { expirationTtl: 900 });
  const stored = db.kvStore.get('ttl:900');
  assert.match(stored.expires_at, /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);
});

// ── and through the worker's own helpers, with a clock that moves ───────────

test('a 900-second entry expires inside the same UTC day once the clock moves 16 minutes', async () => {
  // The regression as a *reader* sees it. The fake's clock is injectable, so this needs no sleeping:
  // write with a 15-minute TTL, read it back, move the clock past it, read again.
  let clock = new Date();
  const db = withKvStore(null, { now: () => sqliteNow(clock) });
  const env = { MISAKANET_D1: db };

  await storePut(env, 'board:v1', '{"built":"now"}', { expirationTtl: 900 });
  assert.equal(await storeGet(env, 'board:v1', 'text'), '{"built":"now"}', 'live right after the write');

  clock = new Date(clock.getTime() + 16 * 60 * 1000);
  assert.equal(await storeGet(env, 'board:v1', 'text'), null,
    'a 15-minute cache must not survive 16 minutes — it used to survive until 00:00Z');

  await storePut(env, 'week:v1', 'value', { expirationTtl: 7 * 86_400 });
  await storePut(env, 'forever:v1', 'value');
  clock = new Date(clock.getTime() + 3_600_000);
  assert.equal(await storeGet(env, 'week:v1', 'text'), 'value', 'a 7-day TTL survives an extra hour');
  assert.equal(await storeGet(env, 'forever:v1', 'text'), 'value', 'no TTL means no expiry');

  clock = new Date(clock.getTime() + 400 * 86_400 * 1000);
  assert.equal(await storeGet(env, 'week:v1', 'text'), null, 'and it does expire, 400 days later');
  assert.equal(await storeGet(env, 'forever:v1', 'text'), 'value', 'NULL still never expires');
});
