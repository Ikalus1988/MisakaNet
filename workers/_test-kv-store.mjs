// A D1 stand-in that implements the `kv_store` table, for tests of the durable-store paths (#2116).
//
// Why this exists: `storePut`/`storeGet` write D1 first and keep KV as the fallback, so a test whose
// D1 stub silently accepts every statement looks like it is exercising the new path while actually
// storing nothing — the index goes "into D1", the write is reported as successful, and the next read
// finds an empty table. The tests that caught this were the ones asserting the index is *readable*
// (workers/bm25-index-refresh.test.mjs): 7 of them failed the first time the index was published
// through `storePut`, because a permissive stub answered `SELECT value FROM kv_store` with lesson
// rows and the value column did not exist.
//
// Wrap any existing D1 stub with this and it keeps handling every other statement:
//
//     env.MISAKANET_D1 = withKvStore(createColumnAwareD1(rows));
//
// The expiry comparison mirrors the SQL in `storeGet` (`expires_at IS NULL OR datetime(expires_at) >
// datetime('now')`), so a test can drive TTL behaviour without a real database — **and it has to
// compare parsed timestamps, not strings**: the real predicate used to be a text comparison, which
// made every same-day TTL look unexpired in production while this stub (ISO to ISO) stayed green
// (#6705). `now()` therefore defaults to the format SQLite's `datetime('now')` produces, and both
// sides are parsed as UTC: an ISO stamp and a SQLite one are the same instant and must compare equal.
export const sqliteNow = (date = new Date()) =>
  date.toISOString().slice(0, 19).replace("T", " ");

/** Parse either stamp this store has ever written (`…T…Z` or `… …`) as UTC millis. */
export function parseStoreStamp(value) {
  const text = String(value || "").trim();
  if (!text) return Number.NaN;
  return Date.parse(text.includes("T") ? text : `${text.replace(" ", "T")}Z`);
}

export function withKvStore(d1 = null, { now = () => sqliteNow() } = {}) {
  /** True when `expires_at` is in the past — the semantics of `datetime(expires_at) > datetime('now')`. */
  const expired = (row) => Boolean(row && row.expires_at) && parseStoreStamp(row.expires_at) <= parseStoreStamp(now());
  const rows = new Map();

  const created = () => ({ run: async () => ({ success: true }) });

  return {
    // The inner stub's own surface is kept (`_usage`, `counters`, whatever a test asserts on): this
    // wraps it rather than replacing it. `intent-instrument.test.mjs` reads `_usage` off the env, and a
    // wrapper that dropped it turned twelve passing tests into ReferenceErrors.
    ...(d1 || {}),
    /** The rows the durable store holds — `Map<key, value>`, for assertions. */
    kvStore: rows,
    /** Every statement this stub saw, so a test can assert the *query* says what it must. */
    kvStoreSql: [],

    prepare(sql) {
      const text = String(sql);
      this.kvStoreSql.push(text);

      if (/CREATE TABLE IF NOT EXISTS kv_store/i.test(text)) {
        return { bind: () => created(), run: created().run };
      }

      if (/INSERT INTO kv_store/i.test(text)) {
        return {
          // (key, value, expires_at) — the order `storePut` binds them in.
          bind: (key, value, expiresAt) => ({
            run: async () => {
              rows.set(String(key), { value: String(value), expires_at: expiresAt || null });
              return { success: true };
            },
          }),
        };
      }

      if (/CREATE INDEX IF NOT EXISTS kv_store_expires_at/i.test(text)) {
        return { bind: () => created(), run: created().run };
      }

      // A delete by key (`storeDelete`): `DELETE FROM kv_store WHERE key = ?1`.
      if (/DELETE FROM kv_store[\s\S]*WHERE key = \?1/i.test(text)) {
        return {
          bind: (key) => ({
            run: async () => ({ success: true, meta: { changes: rows.delete(String(key)) ? 1 : 0 } }),
          }),
        };
      }

      // The reclaimer (#2117): `DELETE … WHERE key IN (SELECT key … LIMIT n)`.
      if (/DELETE FROM kv_store/i.test(text)) {
        return {
          bind: (limit = 500) => ({
            run: async () => {
              let deleted = 0;
              for (const [key, row] of [...rows.entries()]) {
                if (deleted >= limit) break;
                if (expired(row)) {
                  rows.delete(key);
                  deleted += 1;
                }
              }
              return { success: true, meta: { changes: deleted } };
            },
          }),
        };
      }

      // The prefix list (#2119): `SELECT key … WHERE key LIKE ?1 ESCAPE '\\' …`.
      //
      // Since 2026-10-20 the worker asks for a *range* instead of a LIKE pattern — `key >= ?1 AND
      // key < ?2` — because the LIKE form reads every row of `kv_store` on D1 (68,892 rows for one
      // prefix listing; 87% of the account's daily row-read budget). The stub answers both forms
      // and reads the predicate out of the SQL, so it keeps answering "the list is filtered by the
      // prefix" after the form changes — and a test that asserted the *form* would have failed
      // against a stub that quietly kept the old semantics.
      if (/SELECT key FROM kv_store/i.test(text)) {
        const filtersExpiry = /expires_at\s+IS\s+NULL\s+OR\s+(?:datetime\(\s*)?expires_at\s*\)?\s*>\s*datetime\('now'\)/i.test(text);
        const isRange = /key\s*>=\s*\?1\s+AND\s+key\s*<\s*\?2/i.test(text);
        return {
          bind: (...args) => ({
            all: async () => {
              const results = [];
              for (const [key, row] of rows.entries()) {
                if (results.length >= (args.length > 2 ? args[2] : args[1])) break;
                if (isRange) {
                  // The half-open range: `key >= lo AND key < hi`.
                  const lo = String(args[0]);
                  const hi = String(args[1]);
                  if (!(key >= lo && key < hi)) continue;
                } else {
                  // The LIKE form: strip the wildcard, then undo the ESCAPE — the worker binds
                  // `escapeLike(prefix) + '%'`.
                  const raw = String(args[0]);
                  const prefix = (raw.endsWith("%") ? raw.slice(0, -1) : raw).replace(/\\([%_\\])/g, "$1");
                  if (!key.startsWith(prefix)) continue;
                }
                if (filtersExpiry && expired(row)) continue;
                results.push({ key });
              }
              return { results };
            },
          }),
        };
      }

      if (/SELECT value FROM kv_store/i.test(text)) {
        // Whether an expired row is hidden is the *query's* decision, not this stub's: the predicate
        // is read out of the SQL. A stub that filters unconditionally would keep answering "expired
        // rows are hidden" after the predicate was deleted from the worker, which is the one bug this
        // whole file exists to catch — a mutation that removed it left the tests green.
        const filtersExpiry = /expires_at\s+IS\s+NULL\s+OR\s+(?:datetime\(\s*)?expires_at\s*\)?\s*>\s*datetime\('now'\)/i.test(text);
        return {
          bind: (key) => ({
            all: async () => {
              const row = rows.get(String(key));
              if (!row) return { results: [] };
              if (filtersExpiry && expired(row)) return { results: [] };
              return { results: [{ value: row.value }] };
            },
          }),
        };
      }

      if (!d1) {
        throw new Error(`withKvStore: unexpected statement with no inner stub — ${text.slice(0, 80)}`);
      }
      return d1.prepare(sql);
    },
  };
}
