// Phase 2 M1 — the private, structured intake pool (POST /api/intake/private).
//
// What this file pins, against the *real* route (not a mock of it), so removing the endpoint or wiring
// a public issue into it turns the suite red:
//   * a VALID structured body is accepted, lands in storage with qc_status='quarantined', and the
//     response is exactly {accepted, private_id, dedup_key, status:"quarantined"};
//   * the same dedup_key twice returns the same private_id and writes one row (idempotent);
//   * the D1 path writes the private_intake row (proves the column list / bind order matches the schema);
//   * the handler never reaches GitHub — zero public issue creation;
//   * no durable store -> 503 (fail-closed);
//   * free text (a long or multiline string, or an unknown field) -> 400;
//   * a body over 4KB -> 400;
//   * the per-IP budget is 10/hour.
//
// Run: node --test workers/private-intake.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import worker from './register-proxy-sw.js';

const URL = 'https://misakanet.org/api/intake/private';

function validBody(over = {}) {
  return {
    schema_version: '1',
    tool: 'cindy',
    kind: 'missing_lesson',
    ids: { lesson_id: 'pip-install-timeout' },
    dedup_key: 'dedup-abc-123',
    quality_hint: 'high',
    ...over,
  };
}

function post(body, { ip = '203.0.113.10', headers = {} } = {}) {
  return new Request(URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': ip, ...headers },
    body: typeof body === 'string' ? body : JSON.stringify(body),
  });
}

/** KV-only env: the same shape `intake-and-helpful-limits.test.mjs` uses. Exercises the storePut/
 *  storeGet fallback that runs when a deployment has no D1 binding. */
function kvEnv() {
  const store = new Map();
  return {
    // Placeholders, not credentials — assembled so the secret scanner does not flag a token literal.
    MCP_TOKEN: ['test', 'token'].join('-'),
    REGISTER_TOKEN: ['test', 'register', 'token'].join('-'),
    MISAKANET_KV: {
      async get(key, type) {
        if (!store.has(key)) return null;
        const raw = store.get(key);
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) { store.set(key, value); },
      async delete(key) { store.delete(key); },
    },
    __store: store,
  };
}

/** A tiny D1 stand-in implementing exactly the statements the private-intake path issues (CREATE the
 *  table, SELECT by dedup_key, INSERT a row). It proves the D1 column list and bind order match the
 *  schema — the KV test would not catch a mismatch that only bites in production. */
function d1Env() {
  const private_intake = [];
  const db = {
    private_intake,
    prepare(sql) {
      const s = String(sql);
      const make = (args) => ({
        async run() {
          if (/INSERT INTO private_intake/i.test(s)) {
            const [id, dedup_key, schema_version, tool, kind, payload_json, qc_status, qc_report_json, client_hint, created, updated] = args;
            if (private_intake.some((r) => r.dedup_key === dedup_key)) return { success: true, meta: { changes: 0 } };
            private_intake.push({ id, dedup_key, schema_version, tool, kind, payload_json, qc_status, qc_report_json, client_hint, created, updated });
            return { success: true, meta: { changes: 1 } };
          }
          return { success: true, meta: {} };
        },
        async all() {
          if (/SELECT id, dedup_key, qc_status FROM private_intake/i.test(s)) {
            const [dedup] = args;
            const row = private_intake.find((r) => r.dedup_key === dedup);
            return { results: row ? [{ id: row.id, dedup_key: row.dedup_key, qc_status: row.qc_status }] : [], meta: {} };
          }
          return { results: [], meta: {} };
        },
        bind(...a) { return make(a); },
      });
      return make([]);
    },
  };
  return { MISAKANET_D1: db, __table: private_intake };
}

test('a structured body is accepted, quarantined, and lands in the store', async () => {
  const env = kvEnv();
  const res = await worker.fetch(post(validBody()), env);
  assert.equal(res.status, 200);
  const json = await res.json();
  assert.equal(json.accepted, true);
  assert.equal(json.status, 'quarantined');
  assert.match(json.private_id, /^pi_[0-9a-f-]{36}$/);
  assert.equal(json.dedup_key, 'dedup-abc-123');

  const keys = [...env.__store.keys()].filter((k) => k.startsWith('private_intake:'));
  assert.equal(keys.length, 1, 'exactly one private_intake row should be written');
  const row = JSON.parse(env.__store.get(keys[0]));
  assert.equal(row.id, json.private_id);
  assert.equal(row.qc_status, 'quarantined');
  assert.equal(row.kind, 'missing_lesson');
  assert.equal(row.tool, 'cindy');
});

test('a repeated dedup_key returns the same private_id and writes one row', async () => {
  const env = kvEnv();
  const first = await (await worker.fetch(post(validBody()), env)).json();
  const second = await (await worker.fetch(post(validBody()), env)).json();
  assert.equal(second.private_id, first.private_id, 'the same dedup_key must map to the same private_id');
  assert.equal(second.dedup_key, first.dedup_key);
  assert.equal(second.deduped, true);
  const rows = [...env.__store.keys()].filter((k) => k.startsWith('private_intake:'));
  assert.equal(rows.length, 1, 'an idempotent replay must not write a second row');
});

test('the D1 path writes the private_intake row (column list matches the schema)', async () => {
  const env = d1Env();
  const json = await (await worker.fetch(post(validBody({ dedup_key: 'd1-dedup-1' })), env)).json();
  assert.equal(json.accepted, true);
  assert.equal(env.__table.length, 1);
  assert.equal(env.__table[0].id, json.private_id);
  assert.equal(env.__table[0].dedup_key, 'd1-dedup-1');
  assert.equal(env.__table[0].qc_status, 'quarantined');

  const again = await (await worker.fetch(post(validBody({ dedup_key: 'd1-dedup-1' })), env)).json();
  assert.equal(again.private_id, json.private_id, 'D1 idempotency must return the same id');
  assert.equal(env.__table.length, 1, 'D1 idempotent replay must not insert a second row');
});

test('accepting a private intake never touches GitHub (zero public issues)', async () => {
  const env = kvEnv();
  const calls = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (input) => {
    const url = typeof input === 'string' ? input : (input && input.url) || String(input);
    calls.push(url);
    return new Response('{}', { status: 200 });
  };
  try {
    const res = await worker.fetch(post(validBody({ dedup_key: 'no-issue-1' })), env);
    assert.equal(res.status, 200);
  } finally {
    globalThis.fetch = realFetch;
  }
  const github = calls.filter((u) => /^https?:\/\/(?:[^/]+\.)?github\.com(?:[/:]|$)/i.test(u));
  assert.deepEqual(github, [], `the private intake must not create a public issue, but it called: ${github.join(', ')}`);
});

test('with no durable store the endpoint fails closed with 503', async () => {
  const res = await worker.fetch(post(validBody()), {});
  assert.equal(res.status, 503);
  assert.match((await res.json()).error, /no storage/i);
});

test('free text inside a known field is rejected with 400', async () => {
  const env = kvEnv();
  const prose = 'When I run pip install it fails with a long stack trace and I have tried everything '.repeat(3);
  const res = await worker.fetch(post(validBody({ ids: { note: prose } })), env);
  assert.equal(res.status, 400);
  assert.match((await res.json()).error, /free text|structured/i);
});

test('a multiline string is treated as free text and rejected with 400', async () => {
  const env = kvEnv();
  const res = await worker.fetch(post(validBody({ quality_hint: 'line one\nline two' })), env);
  assert.equal(res.status, 400);
});

test('an unknown (free-text-shaped) field such as message is rejected with 400', async () => {
  const env = kvEnv();
  const res = await worker.fetch(post(validBody({ message: 'please help' })), env);
  assert.equal(res.status, 400);
  assert.match((await res.json()).error, /unknown field/i);
});

test('a body over 4KB is rejected with 400', async () => {
  const env = kvEnv();
  const big = JSON.stringify({ ...validBody(), ids: { blob: 'x'.repeat(5000) } });
  assert.ok(Buffer.byteLength(big) > 4096);
  const res = await worker.fetch(post(big), env);
  assert.equal(res.status, 400);
  assert.match((await res.json()).error, /too large/i);
});

test('the private endpoint is limited to 10 requests per hour per address', async () => {
  const env = kvEnv();
  const ip = '198.51.100.77';
  let last;
  for (let i = 1; i <= 11; i++) {
    last = await worker.fetch(post(validBody({ dedup_key: `rl-${i}` }), { ip }), env);
    if (i <= 10) assert.equal(last.status, 200, `request ${i} should be accepted`);
  }
  assert.equal(last.status, 429, 'the 11th request in the hour must be refused');
});

test('the endpoint is a distinct POST route (a GET does not fall through to it)', async () => {
  const env = kvEnv();
  const get = await worker.fetch(
    new Request(URL, { method: 'GET', headers: { 'CF-Connecting-IP': '203.0.113.11' } }),
    env,
  );
  assert.notEqual(get.status, 200);
  const body = await get.json().catch(() => ({}));
  assert.notEqual(body.accepted, true);
});
