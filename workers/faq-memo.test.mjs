// The FAQ half of search reads every answered question; that read must not repeat per request.
//
// Measured 2026-11-27, after the read-burst memo landed: a warm search still prepared three D1
// statements, one of them this unconditional `SELECT … FROM questions WHERE status='answered'`
// (117 rows, ~240 KB of answers) — on every search, including the ones that match nothing. The phase
// instrumentation does not cover it, so it appeared only as "unaccounted" time.
//
// These tests pin the two halves that matter: the read happens once per isolate window (so the
// optimisation is real), and it still happens at all (so a cache cannot silently answer "no FAQ"
// forever).
import assert from 'node:assert/strict';
import test, { beforeEach } from 'node:test';
import worker, { resetFaqMemo, faqMemoMs } from './register-proxy-sw.js';

const FAQ_ROW = {
  issue_number: 1362,
  problem: 'docker exit code 137 out of memory container crash',
  answer: 'Increase the container memory limit, or shrink the heap.',
  issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/1362',
  answered_at: '2026-10-01T00:00:00Z',
};

function countingEnv(questionRows = [FAQ_ROW], extra = {}) {
  const statements = [];
  const prepare = (sql) => {
    const result = () => {
      statements.push(sql);
      if (/FROM questions/i.test(sql)) return { results: questionRows };
      if (/FROM kv_store/i.test(sql)) return { results: [] };
      if (/INSERT INTO counters/i.test(sql)) return { results: [{ count: 1 }] };
      return { results: [] };
    };
    const stmt = { bind: () => stmt, all: async () => result(), run: async () => result(),
                   first: async () => result() };
    return stmt;
  };
  return {
    statements,
    env: {
      MISAKANET_D1: { prepare, batch: async () => [] },
      MISAKANET_OPS_D1: { prepare, batch: async () => [] },
      EVENTS: { writeDataPoint: () => {} },
      MISAKANET_KV: null,
      MISAKANET_LESSONS_MEMO_MS: '30000',
      ...extra,
    },
  };
}

function searchRequest() {
  return new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': '198.51.100.31' },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_search', arguments: { query: 'docker exit code 137', top: 3 } },
    }),
  });
}

const faqReads = (statements) => statements.filter((sql) => /FROM questions/i.test(sql)).length;

// These tests exercise the FAQ memo, not the lesson corpus. With an empty D1 lesson read the
// worker falls back to the public GitHub snapshot; keep the test offline by answering that one
// URL with an empty deterministic snapshot (so the search still reaches the FAQ read) and
// refusing every other outbound request.
const EMPTY_SNAPSHOT = 'https://raw.githubusercontent.com/Ikalus1988/MisakaNet/main/docs/data/lessons-lite.json';
async function withoutNetwork(fn) {
  const previous = globalThis.fetch;
  globalThis.fetch = async (input) => {
    const target = typeof input === 'string' ? input : input?.url;
    if (target === EMPTY_SNAPSHOT) {
      return new Response('[]', { status: 200, headers: { 'content-type': 'application/json' } });
    }
    throw new Error(`offline test: unexpected outbound fetch to ${target}`);
  };
  try {
    return await fn();
  } finally {
    globalThis.fetch = previous;
  }
}

beforeEach(() => { resetFaqMemo(); });

// The window knob lives in `wrangler.toml` `[vars]`, which the platform hands us on `env`. Before
// 2026-12-26 the reader looked only at `globalThis`, so a value set in `wrangler.toml` was silently
// ignored — the memo always ran at its 60 s default regardless of configuration. These unit tests
// pin the parsing contract; the behavioural test below pins that `env` actually reaches it.
test('faqMemoMs parses the env knob, defaults on blank/absent, and 0 disables', () => {
  assert.equal(faqMemoMs({ MISAKANET_FAQ_MEMO_MS: '600000' }), 600_000);
  assert.equal(faqMemoMs({ MISAKANET_FAQ_MEMO_MS: '0' }), 0, '0 must disable the memo');
  assert.equal(faqMemoMs({ MISAKANET_FAQ_MEMO_MS: '' }), 60_000,
    'an empty string must default, not read as Number("") === 0 and disable the memo');
  assert.equal(faqMemoMs({ MISAKANET_FAQ_MEMO_MS: '   ' }), 60_000, 'blank must default too');
  assert.equal(faqMemoMs({}), 60_000, 'absent env var keeps the 60 s default');
  assert.equal(faqMemoMs(undefined), 60_000, 'a missing env object must not throw');
  assert.equal(faqMemoMs({ MISAKANET_FAQ_MEMO_MS: 'not-a-number' }), 60_000, 'garbage defaults');
});

test('the configured window is read from env (the wiring bug), not only globalThis', async () => {
  await withoutNetwork(async () => {
    // `0` disables the memo: three searches in one isolate must then read the table three times.
    // Before the fix this read `globalThis` (undefined) and fell back to 60 s, so it would have
    // absorbed the repeats and read once — this assertion fails against the old code.
    const { statements, env } = countingEnv([FAQ_ROW], { MISAKANET_FAQ_MEMO_MS: '0' });
    await worker.fetch(searchRequest(), env);
    await worker.fetch(searchRequest(), env);
    await worker.fetch(searchRequest(), env);
    assert.equal(faqReads(statements), 3,
      'MISAKANET_FAQ_MEMO_MS=0 in env must disable the memo; a single read means the env value was ignored');
  });
});

test('the answered-question table is read once per isolate, not once per search', async () => {
  await withoutNetwork(async () => {
    const { statements, env } = countingEnv();
    await worker.fetch(searchRequest(), env);
    await worker.fetch(searchRequest(), env);
    await worker.fetch(searchRequest(), env);
    assert.equal(faqReads(statements), 1,
      `the FAQ table was read ${faqReads(statements)} times for three searches — the memo is not `
      + 'absorbing repeats, which is the whole point of it');
  });
});

test('the first search in an isolate still reads it, so an empty memo is not "no FAQ"', async () => {
  await withoutNetwork(async () => {
    const { statements, env } = countingEnv();
    resetFaqMemo();
    await worker.fetch(searchRequest(), env);
    assert.equal(faqReads(statements), 1,
      'a cold isolate must read the table once; a cache that never reads would answer "no FAQ" forever');
  });
});

test('a refresh sees a newly answered question inside a fresh isolate', async () => {
  // The window is per isolate, and a new one starts empty. This is the property that bounds the
  // staleness: an answer becomes matchable at most one window after it is written.
  await withoutNetwork(async () => {
    const first = countingEnv([]);
    await worker.fetch(searchRequest(), first.env);
    assert.equal(faqReads(first.statements), 1);

    resetFaqMemo();
    const second = countingEnv([FAQ_ROW]);
    await worker.fetch(searchRequest(), second.env);
    assert.ok(faqReads(second.statements) >= 1,
      'a fresh isolate must see the answer that was written after the previous isolate read');
  });
});
