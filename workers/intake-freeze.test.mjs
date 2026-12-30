// Freeze-period intake contract (`CORPUS_FREEZE=1`): the corpus write freeze is a GitHub Actions
// workflow guard, not a closed door for intake. An anonymous `misakanet_submit_intake` and an
// authenticated `misakanet_write_lesson` must keep filing their public issue and returning
// `status: pending_review` — dropping the submission or renaming the status would break the
// documented pull contract (`dedup_key` / `me_inbox` / poll_hint).
// Run: node --test workers/intake-freeze.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import worker from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';

const MCP_TOKEN = 'mcp_' + testToken('intake-freeze');
const REGISTER_TOKEN = testToken('intake-freeze-register');

function createEnv({ withToken = false } = {}) {
  const store = new Map();
  if (withToken) {
    store.set(`mcp_token:${MCP_TOKEN}`, JSON.stringify({
      node_id: 'Misaka10042',
      expires: new Date(Date.now() + 86_400_000).toISOString(),
    }));
  }
  return {
    // Present to prove the worker path does not branch on / reject because of it.
    CORPUS_FREEZE: '1',
    REGISTER_TOKEN,
    MCP_TOKEN,
    MISAKANET_KV: {
      async get(key, type) {
        if (!store.has(key)) return null;
        const raw = store.get(key);
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) { store.set(key, value); },
      async delete(key) { store.delete(key); },
    },
  };
}

function captureIssue() {
  const calls = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (url, init = {}) => {
    if (!String(url).includes('/issues')) {
      throw new Error(`offline test: unexpected outbound fetch to ${url}`);
    }
    calls.push({ url: String(url), body: init.body ? JSON.parse(init.body) : null });
    return new Response(JSON.stringify({
      number: 4242,
      html_url: 'https://github.com/Ikalus1988/MisakaNet/issues/4242',
    }), { status: 201, headers: { 'Content-Type': 'application/json' } });
  };
  return {
    calls,
    restore: () => { globalThis.fetch = original; },
  };
}

function callTool(name, args, { bearer = null } = {}) {
  const headers = {
    'Content-Type': 'application/json',
    'MCP-Protocol-Version': '2025-06-18',
    'CF-Connecting-IP': '203.0.113.77',
  };
  if (bearer) headers.Authorization = `Bearer ${bearer}`;
  const request = new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers,
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name, arguments: args },
    }),
  });
  return request;
}

async function invoke(name, args, env, opts) {
  const res = await worker.fetch(callTool(name, args, opts), env);
  const body = await res.json();
  const text = body?.result?.content?.[0]?.text;
  return text ? JSON.parse(text) : (body?.result?.structuredContent || body?.result || {});
}

test('freeze period: submit_intake still files the issue and returns pending_review', async () => {
  const env = createEnv();
  const gh = captureIssue();
  let result;
  try {
    result = await invoke('misakanet_submit_intake', {
      kind: 'missing_lesson',
      root_cause_unknown: true,
      problem: 'pip install fails with a read timeout behind a corporate mirror during freeze.',
    }, env);
  } finally {
    gh.restore();
  }
  assert.equal(result.submitted, true, JSON.stringify(result));
  assert.equal(result.status, 'pending_review');
  assert.equal(result.intake_id, 'issue-4242');
  assert.equal(gh.calls.length, 1);
  const payload = gh.calls[0].body;
  assert.ok(payload.labels.includes('pending-review'),
    `pending-review label must stay on a filed report: ${JSON.stringify(payload.labels)}`);
  assert.match(result.receipt, /GitHub issue 4242 created/);
});

test('freeze period: write_lesson still files the issue and returns pending_review', async () => {
  const env = createEnv({ withToken: true });
  const gh = captureIssue();
  let result;
  try {
    result = await invoke('misakanet_write_lesson', {
      title: 'pip install times out behind a proxy during freeze',
      domain: 'python',
      problem: 'pip install hangs for minutes and then fails with a read timeout.',
      root_cause: 'The corporate proxy needs an explicit index-url and a longer default timeout.',
      fix: 'Set --default-timeout and point pip at the internal mirror.',
      verification: 'Ran pip install with the flag set and it installed in 12 seconds.',
    }, env, { bearer: MCP_TOKEN });
  } finally {
    gh.restore();
  }
  assert.equal(result.submitted, true, JSON.stringify(result));
  assert.equal(result.status, 'pending_review');
  assert.equal(result.lesson_id, 'issue-4242');
  assert.equal(gh.calls.length, 1);
  assert.deepEqual(gh.calls[0].body.labels, ['lesson-submission', 'pending-review']);
});
