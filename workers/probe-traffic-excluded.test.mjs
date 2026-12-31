// The monitoring stack's own traffic must not land in the statistics about what people ask for.
//
// `scripts/benchmarks/bench_ttfb.py` (time to first byte) and `scripts/ci/probe_mcp_body.py` (body completeness)
// ask the worker the same real question every day — "wsl2 landlock 文件系统沙箱" — because a probe
// needs a query whose answer it knows. They identify themselves (`X-MisakaNet-Client:
// misakanet-ttfb-bench` / `misakanet-body-probe`), and the worker now drops their requests from the
// tables that answer *"what do people ask for?"*:
//
//   * `lesson_usage`      — the top searches, the retrievals per day, the vote ratio;
//   * the `gap` counter    — "what do people still not find", which is what feeds the intake queue;
//   * `search_signals`     — the recurrence sample `scripts/recurrence_report.py` reads **and** the
//                            E4 evidence table, where a probe's row would manufacture evidence that
//                            a lesson is reused;
//   * the `funnel` counters — the first-call funnel, whose `search/register` ratio is a journey
//                            measurement, and a probe never registers.
//
// What it must **not** lose is the measurement the probe exists for: the service-side latency of
// the same request is still written to the Analytics Engine point (and the probe times TTFB from its
// own side), so the availability picture is unchanged.
//
// These tests drive the real worker through one search each and read the statements that reached the
// database, because the seam that matters is the write, not the intent. The miss path is the one
// exercised (an empty corpus): it is the same `trackUsage` / `logSearchGap` / `recordSearchSignal`
// functions the hit path calls, so a filter that works here works there.
//
// Run: node --test workers/probe-traffic-excluded.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import worker, { PROBE_CLIENT_IDS, isProbeClient } from './register-proxy-sw.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = join(HERE, '..');

// The question both probes ask, and the query a real user might type as well — the point of the
// rule is that the *client id* decides, never the words.
const QUERY = 'wsl2 landlock 文件系统沙箱';

// The two probe scripts, and the constant each of them sends the id in.
const PROBE_SCRIPTS = [
  ['scripts/benchmarks/bench_ttfb.py', 'BENCH_CLIENT_ID'],
  ['scripts/ci/probe_mcp_body.py', 'CLIENT_ID'],
];

const REAL_CLIENT = 'agent-alpha';

/**
 * A D1 stand-in that records every statement it was handed.
 *
 * The statements are the seam: a leak is a statement that reached the database, so the assertions
 * look at what was actually bound rather than at the code that decides to write.
 */
function createD1() {
  const statements = [];
  const prepare = (sql) => {
    const stmt = {
      sql,
      args: [],
      bind(...args) { stmt.args = args; return stmt; },
      async run() { statements.push({ sql, args: stmt.args }); return { success: true, meta: { rows_written: 1 } }; },
      async all() { statements.push({ sql, args: stmt.args }); return { results: [{ count: 1 }], meta: { rows_read: 1 } }; },
    };
    return stmt;
  };
  return { prepare, statements };
}

function createEnv() {
  const store = new Map();
  const d1 = createD1();
  const points = [];
  const env = {
    MISAKANET_KV: {
      async get(key, opts) {
        if (!store.has(key)) return null;
        const raw = store.get(key);
        const type = typeof opts === 'string' ? opts : opts?.type;
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) { store.set(key, value); },
      async delete(key) { store.delete(key); },
    },
    MISAKANET_D1: d1,
    MISAKANET_OPS_D1: d1,
    EVENTS: { writeDataPoint(point) { points.push(point); } },
  };
  return { env, d1, points };
}

/** One `misakanet_search`, with every `waitUntil` write awaited. */
async function search(clientId, { ip = '198.51.100.9' } = {}) {
  const { env, d1, points } = createEnv();
  const pending = [];
  const response = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      'MCP-Protocol-Version': '2025-11-25',
      'Origin': 'https://misakanet.org',
      'CF-Connecting-IP': ip,
      ...(clientId ? { 'X-MisakaNet-Client': clientId } : {}),
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_search', arguments: { query: QUERY } },
    }),
  }), env, { waitUntil: (promise) => pending.push(Promise.resolve(promise)) });
  await Promise.all(pending);
  const body = await response.json();
  assert.equal(body.error, undefined, `the search must still answer: ${JSON.stringify(body.error)}`);
  return { statements: d1.statements, points };
}

const inserts = (statements, pattern) => statements.filter((s) => pattern.test(s.sql));

/** The counter scopes that were written — `gap` and `funnel` are demand, `rate_read` is not. */
const counterScopes = (statements) => inserts(statements, /INSERT INTO counters/i).map((s) => s.args[0]);

const demandWrites = (statements) => ({
  lessonUsage: inserts(statements, /INSERT INTO lesson_usage/i).length,
  searchSignals: inserts(statements, /INSERT INTO search_signals/i).length,
  gap: counterScopes(statements).filter((s) => s === 'gap').length,
  funnel: counterScopes(statements).filter((s) => s === 'funnel').length,
});

test("a probe's search writes no demand telemetry", async () => {
  for (const id of PROBE_CLIENT_IDS) {
    const { statements, points } = await search(id, { ip: `198.51.100.${10 + PROBE_CLIENT_IDS.indexOf(id)}` });
    const writes = demandWrites(statements);
    assert.equal(writes.lessonUsage, 0, `${id}: the probe must not write lesson_usage`);
    assert.equal(writes.searchSignals, 0, `${id}: the probe must not write search_signals`);
    assert.equal(writes.gap, 0, `${id}: the probe's miss is not a knowledge gap`);
    assert.equal(writes.funnel, 0, `${id}: the probe is not a first-time user journey`);
    // The measurement the probe exists for is untouched: the service-side latency of the same
    // request is still recorded, in the Analytics Engine point.
    assert.equal(points.length, 1, `${id}: the latency measurement must survive`);
  }
});

test("a real client's search still writes every demand row", async () => {
  const { statements, points } = await search(REAL_CLIENT, { ip: '198.51.100.20' });
  const writes = demandWrites(statements);
  assert.equal(writes.lessonUsage, 1, 'a real search must still write lesson_usage');
  assert.equal(writes.searchSignals, 1, 'a real search must still write search_signals');
  assert.equal(writes.gap, 1, 'a real miss must still count as a gap');
  assert.equal(writes.funnel, 1, 'a real search must still count in the funnel');
  assert.equal(points.length, 1, 'the latency point is written either way');
});

test('an anonymous search is not treated as a probe', async () => {
  // No `X-MisakaNet-Client` at all: the common case, and the one the rule must not touch.
  const { statements } = await search('', { ip: '198.51.100.21' });
  const writes = demandWrites(statements);
  assert.equal(writes.lessonUsage, 1, 'an anonymous search must still write lesson_usage');
  assert.equal(writes.searchSignals, 1, 'an anonymous search must still write search_signals');
  assert.equal(writes.gap, 1, 'an anonymous miss must still count as a gap');
  assert.equal(writes.funnel, 1, 'an anonymous search must still count in the funnel');
});

test('the list is exactly what the probe scripts declare', () => {
  // The worker's list and the scripts that send the id have to agree, in both directions: a missing
  // entry silently re-opens the pollution, and a stale entry silently drops a real client that
  // happens to use that id.
  const declared = new Set();
  for (const [file, constant] of PROBE_SCRIPTS) {
    const text = readFileSync(join(REPO, file), 'utf8');
    const match = text.match(new RegExp(`^${constant} = "([^"]+)"`, 'm'));
    assert.ok(match, `${file} no longer declares ${constant}`);
    declared.add(match[1]);
  }
  assert.deepEqual(new Set(PROBE_CLIENT_IDS), declared,
    'the worker\'s probe list and the probe scripts disagree — one of them changed without the other');
});

test('the predicate recognises the declared ids and nothing else', () => {
  for (const id of PROBE_CLIENT_IDS) {
    assert.equal(isProbeClient(id), true, `${id} is a declared probe`);
  }
  assert.equal(isProbeClient(''), false, 'an absent id is not a probe');
  assert.equal(isProbeClient(undefined), false, 'an absent id is not a probe');
  assert.equal(isProbeClient('agent-alpha'), false, 'a real client is not a probe');
  assert.equal(isProbeClient('misakanet-ttfb-bench-2'), false,
    'an id that merely starts like a probe is not a probe — the list is exact');
});
