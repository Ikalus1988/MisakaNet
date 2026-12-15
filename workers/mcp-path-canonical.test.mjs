// `/mcp` is pasted from prose and chat messages with punctuation glued to it. The canonicaliser
// turns `/mcp）`, `/mcp,` and `/mcp/` into `/mcp` without touching the real sub-routes.
import test from 'node:test';
import assert from 'node:assert/strict';

import worker, { canonicalMcpPath } from './register-proxy-sw.js';

test('canonicalMcpPath leaves the endpoint and sub-routes alone', () => {
  for (const path of ['/mcp', '/mcp/connect', '/mcp/pair', '/mcpfoo', '/api/health', '/']) {
    assert.equal(canonicalMcpPath(path), null, path);
  }
});

test('canonicalMcpPath maps trailing punctuation and slash spellings to /mcp', () => {
  for (const path of ['/mcp/', '/mcp%2F', '/mcp,', '/mcp.', '/mcp;', '/mcp:%E3%80%82',
    '/mcp%EF%BC%89%EF%BC%9B%E8%B5%B0', '/mcp%E3%80%82%E5%8F%AA%E6%9C%89']) {
    assert.equal(canonicalMcpPath(path), '/mcp', path);
  }
});

test('canonicalMcpPath fails closed on malformed escapes and non-mcp paths', () => {
  assert.equal(canonicalMcpPath('/mcp%E0%A4%A'), null);
  assert.equal(canonicalMcpPath('/not-mcp），'), null);
});

test('fetch redirects a punctuation-suffixed /mcp with 308 and keeps the query', async () => {
  const response = await worker.fetch(
    new Request('https://misakanet.org/mcp%EF%BC%89%E8%B5%B0?x=1', { method: 'POST' }),
    {},
    {},
  );
  assert.equal(response.status, 308);
  assert.equal(response.headers.get('location'), 'https://misakanet.org/mcp?x=1');
});
