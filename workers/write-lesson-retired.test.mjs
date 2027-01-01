// `misakanet_write_lesson` is retired (owner decision D2: only anonymous structured
// `misakanet_submit_intake` remains). A request carrying the old tool name must not be
// dispatched, even with a valid Bearer token.
import assert from 'node:assert/strict';
import test from 'node:test';
import worker from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';

const TOKEN = 'mcp_' + testToken('write-lesson-retired');

function createEnv() {
  return {
    REGISTER_TOKEN: testToken('write-lesson-retired-register'),
    MCP_TOKEN: TOKEN,
  };
}

test('tools/list no longer advertises misakanet_write_lesson', async () => {
  const res = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      Origin: 'https://misakanet.org',
    },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/list' }),
  }), createEnv());
  assert.equal(res.status, 200);
  const body = await res.json();
  const names = body.result.tools.map((tool) => tool.name);
  assert.ok(!names.includes('misakanet_write_lesson'), JSON.stringify(names));
  assert.equal(names.length, 7, JSON.stringify(names));
  assert.ok(names.includes('misakanet_submit_intake'));
});

test('tools/call for misakanet_write_lesson is refused as an unknown tool', async () => {
  const res = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      Origin: 'https://misakanet.org',
      'CF-Connecting-IP': '198.51.100.42',
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_write_lesson', arguments: {
        title: 'x', domain: 'x', problem: 'x', root_cause: 'x', fix: 'x',
      } },
    }),
  }), createEnv());
  const text = await res.text();
  assert.equal(res.status, 200, text);
  const body = JSON.parse(text);
  assert.equal(body.error?.code, -32601, text);
  assert.match(body.error?.message || '', /Tool not found: misakanet_write_lesson/);
  assert.deepEqual(body.error?.available_tools?.slice().sort(), [
    'misakanet_get_lesson', 'misakanet_me_events', 'misakanet_me_inbox',
    'misakanet_preflight', 'misakanet_register', 'misakanet_search',
    'misakanet_submit_intake',
  ]);
});
