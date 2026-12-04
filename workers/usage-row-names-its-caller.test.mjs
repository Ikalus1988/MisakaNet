// A usage row must name the caller that wrote it — otherwise the ranking built on that column
// cannot tell our own probes from demand.
//
// Measured 2026-12-04: `lesson_usage.user_agent` was empty on **every** `search` row, because the
// write site passed `{query}` and nothing else. `/api/analytics` groups `top_searches` and
// `daily_requests` by that column afterwards, so the exclusion it applies to `misakanet-` names
// silently matched nothing. One probe's fixed query — a real lesson title — held 4,315 of a 7-day
// window whose runner-up had 97.
//
// Run: node --test workers/usage-row-names-its-caller.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import worker from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';
import { withKvStore } from './_test-kv-store.mjs';

const TOKEN = testToken('usage-row-names');

/** Captures `INSERT INTO lesson_usage` binds; seeds one lesson so a search can match. */
function createD1() {
  const usage = [];
  return {
    _usage: usage,
    prepare(sql) {
      const stmt = {
        _bound: [],
        bind(...args) { stmt._bound = args; return stmt; },
        async all() {
          if (sql.includes('FROM lessons') && !sql.includes('WHERE')) return { results: LESSONS };
          if (sql.includes('search_signals')) return { results: [] };
          return { results: [] };
        },
        async first() { return null; },
        async run() {
          if (sql.trim().startsWith('INSERT INTO lesson_usage')) {
            const b = stmt._bound || [];
            usage.push({ event: b[0], query: b[1], user_agent: b[5] });
          }
          return { success: true };
        },
      };
      return stmt;
    },
  };
}

const LESSONS = [{
  id: 'pip-mirror', title: 'pip install timeout', domain: 'python', status: 'published',
  tags: '["pip"]', path: 'lessons/core/pip-mirror.md', summary: 'use a mirror',
  problem: 'pip install times out', updated: '2026-08-28T00:00:00Z', created: '2026-06-01T00:00:00Z',
}];

function createEnv() {
  const store = new Map();
  return {
    MCP_TOKEN: TOKEN,
    MCP_VERSION: 'usage-row-test',
    REGISTER_TOKEN: TOKEN,
    MISAKANET_KV: {
      async get(key, type) {
        if (!store.has(key)) return null;
        const raw = store.get(key);
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) { store.set(key, value); },
      async delete(key) { store.delete(key); },
    },
    MISAKANET_D1: withKvStore(createD1()),
  };
}

function collectCtx() {
  const pending = [];
  return { ctx: { waitUntil: (p) => pending.push(p) }, pending };
}

function mcpCall(name, args, env, ctx, headers = {}) {
  return worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      'CF-Connecting-IP': '203.0.113.11',
      ...headers,
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name, arguments: args },
    }),
  }), env, ctx);
}

test('a search row carries the caller name, so the ranking can exclude ours', async () => {
  const env = createEnv();
  const { ctx, pending } = collectCtx();
  const resp = await mcpCall('misakanet_search', { query: 'pip timeout' }, env, ctx, {
    'User-Agent': 'misakanet-ttfb-bench/1.0',
  });
  assert.equal(resp.status, 200);
  await Promise.all(pending);
  const searches = env.MISAKANET_D1._usage.filter(u => u.event === 'search');
  assert.equal(searches.length, 1, JSON.stringify(env.MISAKANET_D1._usage));
  assert.equal(searches[0].user_agent, 'misakanet-ttfb-bench-1.0',
    'the row must name its caller: an empty column is a field wired to nothing');
});

test('a stranger keeps a name that is not ours', async () => {
  // The exclusion is a prefix, so this is the direction that must NOT be caught: an ordinary
  // client's row stays in the ranking.
  const env = createEnv();
  const { ctx, pending } = collectCtx();
  await mcpCall('misakanet_search', { query: 'pip timeout' }, env, ctx, {
    'User-Agent': 'codex-mcp-client/0.9',
  });
  await Promise.all(pending);
  const row = env.MISAKANET_D1._usage.find(u => u.event === 'search');
  assert.equal(row.user_agent, 'codex-mcp-client-0.9');
  assert.ok(!row.user_agent.startsWith('misakanet-'), 'a stranger must not be labelled ours');
});

test('every usage write site names its caller, not only the search one', async () => {
  // Measured on the rebased tree (2026-12-05): `search` and `no_match` named their caller, but
  // `get_lesson`, `intent` and `intake_gate` still wrote an empty column. That left two of the four
  // read-side exclusions in `/api/analytics` structurally unable to fire — a filter that can never
  // match is decoration, and this one was already being trusted to keep our own traffic out.
  //
  // The write sites are enumerated from the source rather than listed here, because a list of them
  // in a test is the same list that goes stale.
  const source = readFileSync(new URL('./register-proxy-sw.js', import.meta.url), 'utf8');
  const call = /trackUsage\(env, ctx, "([a-z_]+)", \{([^}]*)\}/g;
  const missing = [];
  for (const match of source.matchAll(call)) {
    const [, event, fields] = match;
    if (!fields.includes('user_agent')) missing.push(event);
  }
  assert.deepEqual(missing, [],
    `these usage write sites leave user_agent empty, so the ranking cannot exclude our own `
    + `traffic from them: ${missing.join(', ')}`);
});
