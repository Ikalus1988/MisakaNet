// Hardening for worker input validation, rate limiting and request-size limits (2026-12-27 scan
// A1–A8). Each test drives the real `worker.fetch` path, positive and negative, so removing a
// guard turns the corresponding assertion red instead of merely leaving a string absent.
//
// Run: node --test workers/preflight-intake-hardening.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import worker, {
  BM25_INDEX_KEY,
  buildBM25Index,
  invalidateBM25Memo,
  resetReadBurstMemo,
  resetLessonsReadState,
} from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';

const LESSONS = [
  { id: 'pip-timeout-mirror', title: 'pip install timeout', domain: 'python',
    tags: ['pip', 'timeout'], path: 'lessons/core/pip-timeout-mirror.md' },
];

function createEnv({ lessons = [], seed = {} } = {}) {
  const store = new Map(Object.entries(seed));
  if (lessons.length) {
    store.set('proxy:lessons', JSON.stringify({ ts: Date.now(), data: lessons }));
  }
  const gets = [];
  const puts = [];
  const env = {
    MCP_TOKEN: testToken('hardening-mcp'),
    REGISTER_TOKEN: testToken('hardening-register'),
    __store: store,
    __gets: gets,
    __puts: puts,
    MISAKANET_KV: {
      async get(key, type) {
        gets.push(String(key));
        if (!store.has(key)) return null;
        const raw = store.get(key);
        if (type === 'json') return JSON.parse(raw);
        return raw;
      },
      async put(key, value) {
        puts.push(String(key));
        store.set(String(key), String(value));
      },
      async delete(key) { store.delete(String(key)); },
    },
  };
  return env;
}

const utf8Bytes = (s) => new TextEncoder().encode(String(s)).byteLength;

function mcpRequest(name, args, { ip = '203.0.113.200', id = 1, headers = {}, sse = false } = {}) {
  return new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      Origin: 'https://misakanet.org',
      'CF-Connecting-IP': ip,
      ...(sse ? { Accept: 'application/json, text/event-stream' } : {}),
      ...headers,
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id, method: 'tools/call',
      params: { name, arguments: args },
    }),
  });
}

async function toolResult(response) {
  const body = await response.json();
  return JSON.parse(body.result?.content?.[0]?.text || '{}');
}

function sseFrames(text) {
  return text.split('\n')
    .filter((line) => line.startsWith('data: '))
    .map((line) => JSON.parse(line.slice('data: '.length)));
}

// ── A1: preflight anonymous read quota ───────────────────────────────────────────────────────────

test('A1: anonymous preflight is rate-limited with the read burst and a verified token bypasses it', async () => {
  resetReadBurstMemo();
  resetLessonsReadState();
  const env = createEnv({ lessons: LESSONS });
  const anonIp = '203.0.113.201';
  let refused = null;
  let allowed = 0;
  for (let i = 0; i < 60 && !refused; i += 1) {
    const res = await worker.fetch(mcpRequest('misakanet_preflight',
      { intent: 'pip install timeout' }, { ip: anonIp, id: i + 1 }), env);
    assert.equal(res.status, 200, 'MCP tool refusal rides as a tool result');
    const result = await toolResult(res);
    if (/Too many requests/.test(String(result.error || ''))) refused = result;
    else if (!result.error) allowed += 1;
  }
  assert.ok(refused, '60 anonymous preflight calls all succeeded — the branch has no quota');
  assert.ok(allowed >= 1, 'control: preflight worked before the burst limit fired');
  assert.match(String(refused.error), /Too many requests: max \d+ reads per \d+s/);
  assert.match(String(refused.hint || ''), /retry after|no registration needed/);
  assert.ok(refused.trust_notice, 'a refusal is still a read response and keeps trust_notice');

  // A registered token is exempt even when the burst counter is already over the limit.
  const regEnv = createEnv({ lessons: LESSONS });
  const reg = await toolResult(await worker.fetch(
    mcpRequest('misakanet_register', { agent_type: 'claude-code', client_id: 'preflight-token-client' },
      { ip: '203.0.113.202', id: 100 }), regEnv));
  assert.ok(String(reg.token || '').startsWith('mcp_'), JSON.stringify(reg));
  const burst = `burst-${new Date().toISOString().slice(0, 16).replace(':', '-')}`;
  const tokenIp = '203.0.113.202';
  regEnv.__store.set(`rate:read:${tokenIp}:${burst}`, '999');
  resetReadBurstMemo();
  const withToken = await worker.fetch(mcpRequest('misakanet_preflight',
    { intent: 'pip install timeout' },
    { ip: tokenIp, id: 101, headers: { Authorization: `Bearer ${reg.token}` } }), regEnv);
  const tokenResult = await toolResult(withToken);
  assert.equal(tokenResult.error, undefined,
    `a registered token was still refused: ${JSON.stringify(tokenResult)}`);
  assert.ok(['low', 'medium', 'high'].includes(tokenResult.risk_level));
  assert.ok(Array.isArray(tokenResult.matched_lessons));

  // Control: the same seeded address without a token is refused.
  resetReadBurstMemo();
  const anonAgain = await toolResult(await worker.fetch(mcpRequest('misakanet_preflight',
    { intent: 'pip install timeout' }, { ip: tokenIp, id: 102 }), regEnv));
  assert.match(String(anonAgain.error || ''), /Too many requests/);
});

test('A1: the quota check happens before loadLessons', async () => {
  resetReadBurstMemo();
  resetLessonsReadState();
  const env = createEnv({ lessons: LESSONS });
  const ip = '203.0.113.203';

  // Control: an allowed call reads the cached corpus.
  env.__gets.length = 0;
  const first = await toolResult(await worker.fetch(
    mcpRequest('misakanet_preflight', { intent: 'pip install timeout' }, { ip, id: 1 }), env));
  assert.equal(first.error, undefined, JSON.stringify(first));
  assert.ok(env.__gets.some((key) => /lesson/i.test(key)),
    `control: preflight did not read the corpus, saw ${JSON.stringify(env.__gets)}`);

  let refused = null;
  let refusedGets = [];
  for (let i = 0; i < 60 && !refused; i += 1) {
    env.__gets.length = 0;
    const result = await toolResult(await worker.fetch(
      mcpRequest('misakanet_preflight', { intent: 'pip install timeout' }, { ip, id: i + 2 }), env));
    if (/Too many requests/.test(String(result.error || ''))) {
      refused = result;
      refusedGets = [...env.__gets];
    }
  }
  assert.ok(refused, 'the burst never fired');
  assert.equal(refusedGets.some((key) => /lesson/i.test(key)), false,
    `a refused call still read the corpus: ${JSON.stringify(refusedGets)}`);
});

// ── A2: preflight argument type validation ───────────────────────────────────────────────────────

test('A2: non-string intent/context is -32602 with the JSON-RPC id on the JSON path', async () => {
  resetReadBurstMemo();
  const env = createEnv({ lessons: LESSONS });
  const badArgs = [
    { intent: 123 },
    { intent: { a: 1 } },
    { intent: null },
    { intent: 'pip install timeout', context: { trace: 'x' } },
    { intent: 'pip install timeout', context: 7 },
  ];
  for (let i = 0; i < badArgs.length; i += 1) {
    const id = `json-${i}`;
    const res = await worker.fetch(mcpRequest('misakanet_preflight', badArgs[i],
      { ip: `203.0.113.${210 + i}`, id }), env);
    const body = await res.json();
    assert.equal(body.id, id, `id lost: ${JSON.stringify(body)}`);
    assert.equal(body.error?.code, -32602, JSON.stringify(body));
    assert.match(String(body.error?.message), /Invalid params/);
    assert.equal(body.result, undefined, 'invalid params must not be wrapped as a tool result');
    assert.doesNotMatch(JSON.stringify(body), /-32603|toLowerCase|internal error/);
  }
});

test('A2: non-string intent/context is -32602 with the id preserved on the SSE path too', async () => {
  resetReadBurstMemo();
  const env = createEnv({ lessons: LESSONS });
  for (const [i, args, id] of [[0, { intent: 123 }, 71], [1, { intent: 'x', context: {} }, 72]]) {
    const res = await worker.fetch(mcpRequest('misakanet_preflight', args,
      { ip: `203.0.113.${220 + i}`, id, sse: true }), env);
    assert.equal(res.status, 200);
    assert.equal(res.headers.get('content-type'), 'text/event-stream');
    const frames = sseFrames(await res.text());
    assert.equal(frames.length, 1, 'exactly one data frame');
    const body = frames[0];
    assert.equal(body.id, id, `SSE lost the request id: ${JSON.stringify(body)}`);
    assert.equal(body.error?.code, -32602, JSON.stringify(body));
    assert.match(String(body.error?.message), /Invalid params/);
    assert.doesNotMatch(JSON.stringify(body), /-32603|toLowerCase|internal error/);
  }
  // Control: a valid string intent still produces a normal result on the SSE path.
  const okRes = await worker.fetch(mcpRequest('misakanet_preflight', { intent: 'pip install timeout' },
    { ip: '203.0.113.225', id: 73, sse: true }), env);
  const okFrames = sseFrames(await okRes.text());
  assert.equal(okFrames[0].id, 73);
  assert.equal(okFrames[0].result?.isError, undefined);
  const okResult = JSON.parse(okFrames[0].result.content[0].text);
  assert.equal(okResult.error, undefined, JSON.stringify(okResult));
  assert.ok(['low', 'medium', 'high'].includes(okResult.risk_level));
});

test('A2: valid string intent/context still answers normally on the JSON path', async () => {
  resetReadBurstMemo();
  resetLessonsReadState();
  const env = createEnv({ lessons: LESSONS });
  const res = await worker.fetch(mcpRequest('misakanet_preflight',
    { intent: 'pip install timeout', context: 'python mirror' }, { ip: '203.0.113.226', id: 81 }), env);
  const body = await res.json();
  assert.equal(body.id, 81);
  assert.equal(body.error, undefined);
  const result = JSON.parse(body.result.content[0].text);
  assert.equal(result.error, undefined, JSON.stringify(result));
  assert.equal(result.intent, 'pip install timeout');
  assert.ok(Array.isArray(result.guards));
});

// ── A2b: preflight uses search-quality matching + risky verbs are never "low" ───────────────────

const PREFLIGHT_CORPUS = [
  {
    id: 'chroma-rebuild-no-checkpoint',
    title: 'Chroma 建库无 Checkpoint — 进程一死全部丢失',
    domain: 'rag',
    tags: ['chroma', 'checkpoint', 'rebuild', 'vector'],
    description: 'ChromaDB 重建索引 批量导入 向量库 collection 删除前先备份 checkpoint。',
    indexText: 'ChromaDB 重建索引 批量导入 向量库 collection 删除 rag 知识库 checkpoint chromadb vector index rebuild bulk import delete',
  },
  {
    id: 'rag-kb-build-sop-anti-bsod',
    title: 'FANUC RAG 知识库重建 SOP：Anti-BSOD / Anti-Full-Loss',
    domain: 'fanuc',
    tags: ['rag', 'rebuild', 'bulk-import', 'checkpoint'],
    description: '重建 RAG 知识库、删除 collection、批量导入向量库前先查教训并分批验证。',
    indexText: 'FANUC RAG 知识库 重建 批量导入 向量库 collection 删除 checkpoint anti-bsod 教训 vector index',
  },
];

test('A2b: Chinese destructive intent matches lessons via BM25/CJK and is not risk_level=low', async () => {
  resetReadBurstMemo();
  resetLessonsReadState();
  invalidateBM25Memo();
  const env = createEnv({
    lessons: PREFLIGHT_CORPUS,
    seed: { [BM25_INDEX_KEY]: JSON.stringify(buildBM25Index(PREFLIGHT_CORPUS, { textMode: 'rich' })) },
  });
  const intent = '用 ChromaDB 重建 RAG 索引（删除/重建 collection），并把 2000 条教训批量导入向量库';
  const result = await toolResult(await worker.fetch(
    mcpRequest('misakanet_preflight', { intent }, { ip: '203.0.113.227', id: 82 }), env));
  assert.equal(result.error, undefined, JSON.stringify(result));
  assert.notEqual(result.risk_level, 'low', `destructive intent was rated low: ${JSON.stringify(result)}`);
  assert.ok(result.matched_lessons.length > 0,
    `preflight returned no matches for a query search answers: ${JSON.stringify(result)}`);
  const ids = result.matched_lessons.map((m) => m.id);
  assert.ok(ids.includes('chroma-rebuild-no-checkpoint') || ids.includes('rag-kb-build-sop-anti-bsod'),
    `expected a relevant lesson, got ${JSON.stringify(result.matched_lessons)}`);
  assert.ok(result.guards.some((g) => /Check lesson/.test(g)), JSON.stringify(result.guards));
});

test('A2b: a risky intent with zero matching lessons is still not risk_level=low', async () => {
  resetReadBurstMemo();
  resetLessonsReadState();
  invalidateBM25Memo();
  const env = createEnv({
    lessons: LESSONS,
    seed: { [BM25_INDEX_KEY]: JSON.stringify(buildBM25Index(LESSONS, { textMode: 'rich' })) },
  });
  const result = await toolResult(await worker.fetch(
    mcpRequest('misakanet_preflight', { intent: 'rm -rf production database; drop collection and delete all tables' },
      { ip: '203.0.113.228', id: 83 }), env));
  assert.equal(result.error, undefined, JSON.stringify(result));
  assert.notEqual(result.risk_level, 'low',
    `zero matches collapsed a destructive intent to low risk: ${JSON.stringify(result)}`);
  assert.ok(result.guards.some((g) => /not .*safe|Do not treat/i.test(g)), JSON.stringify(result.guards));
});

test('A2b: a benign unmatched intent keeps low risk and the caution guard', async () => {
  resetReadBurstMemo();
  resetLessonsReadState();
  invalidateBM25Memo();
  const env = createEnv({
    lessons: LESSONS,
    seed: { [BM25_INDEX_KEY]: JSON.stringify(buildBM25Index(LESSONS, { textMode: 'rich' })) },
  });
  const result = await toolResult(await worker.fetch(
    mcpRequest('misakanet_preflight', { intent: 'what is the weather today' },
      { ip: '203.0.113.229', id: 84 }), env));
  assert.equal(result.error, undefined, JSON.stringify(result));
  assert.equal(result.risk_level, 'low', JSON.stringify(result));
  assert.equal(result.matched_lessons.length, 0, JSON.stringify(result.matched_lessons));
  assert.match(result.guards.join(' '), /Proceed with caution/);
});

// ── A3: /api/intake context structural truncation + redaction ────────────────────────────────────

const GITHUB_TOKEN = `ghp_${'a1b2c3d4e5'.repeat(3)}`;

function intakeRequest(body, { ip = '198.51.100.10', raw = null, headers = {} } = {}) {
  return new Request('https://misakanet.org/api/intake', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': ip, ...headers },
    body: raw !== null ? raw : JSON.stringify(body),
  });
}

test('A3: a >1KB object context is truncated structurally, redacted, and stored as valid JSON', async () => {
  const env = createEnv();
  const res = await worker.fetch(intakeRequest({
    type: 'diagnostic', source: 'mcp', message: 'worker failed',
    context: { trace: 'x'.repeat(1200), secret: GITHUB_TOKEN, nested: { note: 'y'.repeat(900) } },
  }), env);
  assert.equal(res.status, 200, await res.clone().text());
  const json = await res.json();
  assert.equal(json.accepted, true);
  const recordRaw = env.__store.get(`intake:${json.intake_id}`);
  assert.ok(recordRaw, 'intake record was not stored');
  const record = JSON.parse(recordRaw); // must be valid JSON
  assert.equal(typeof record.context, 'object');
  assert.notEqual(record.context, null);
  assert.ok(utf8Bytes(JSON.stringify(record.context)) <= 1000,
    `context exceeded 1KB budget: ${utf8Bytes(JSON.stringify(record.context))}`);
  assert.ok(!JSON.stringify(record.context).includes(GITHUB_TOKEN), 'secret was not redacted');
  assert.match(JSON.stringify(record.context), /REDACTED:github_token/);
  assert.ok(String(record.context.trace).length > 0 && String(record.context.trace).length < 1200);
  assert.doesNotThrow(() => JSON.parse(JSON.stringify(record)));
});

test('A3: JSON-native context values each produce a valid stored record', async () => {
  const env = createEnv();
  const cases = [
    { context: 'z'.repeat(1200), ip: '198.51.100.11' },
    { context: ['z'.repeat(900), 2, true, null], ip: '198.51.100.12' },
    { context: '中文'.repeat(400), ip: '198.51.100.13' },
    { context: null, ip: '198.51.100.14' },
  ];
  for (const { context, ip } of cases) {
    const res = await worker.fetch(intakeRequest({
      type: 'diagnostic', source: 'mcp', message: 'native context', context,
    }, { ip }), env);
    assert.equal(res.status, 200);
    const json = await res.json();
    const record = JSON.parse(env.__store.get(`intake:${json.intake_id}`));
    assert.ok(utf8Bytes(JSON.stringify(record.context)) <= 1000,
      `context over budget for ${typeof context}`);
    if (context === null) assert.deepEqual(record.context, {});
  }
});

// ── A4: /api/intake 8KB limit enforced on actual bytes ───────────────────────────────────────────

test('A4: a 20KB body without Content-Length is 413; exactly 8192 bytes passes', async () => {
  const env = createEnv();
  // A Request built from a string carries no content-length header (the bypass shape).
  const big = intakeRequest(null, {
    ip: '198.51.100.20', headers: { 'Content-Type': 'application/json' },
    raw: JSON.stringify({ type: 'diagnostic', source: 'mcp', message: 'x'.repeat(20000) }),
  });
  assert.equal(big.headers.get('content-length'), null, 'test must exercise the header-less path');
  const bigRes = await worker.fetch(big, env);
  assert.equal(bigRes.status, 413);
  assert.match((await bigRes.json()).error, /too large/i);
  assert.equal([...env.__store.keys()].filter((k) => k.startsWith('intake:')).length, 0,
    'an oversized body must not be stored');

  // UTF-8 is measured in bytes: <8192 characters but >8192 bytes is still too large.
  const cjkRes = await worker.fetch(intakeRequest({
    type: 'diagnostic', source: 'mcp', message: '中'.repeat(3000),
  }, { ip: '198.51.100.21' }), env);
  assert.equal(cjkRes.status, 413);

  // Exactly 8192 bytes is allowed.
  const base = { type: 'diagnostic', source: 'mcp', message: '' };
  const pad = 8192 - utf8Bytes(JSON.stringify(base));
  const exactBody = JSON.stringify({ ...base, message: 'a'.repeat(pad) });
  assert.equal(utf8Bytes(exactBody), 8192);
  const exactReq = intakeRequest(null, {
    ip: '198.51.100.22', raw: exactBody, headers: { 'Content-Type': 'application/json' },
  });
  assert.equal(exactReq.headers.get('content-length'), null);
  const exactRes = await worker.fetch(exactReq, env);
  assert.equal(exactRes.status, 200, await exactRes.clone().text());
  assert.equal((await exactRes.json()).accepted, true);
});

// ── A5: /api/helpful null/array bodies ───────────────────────────────────────────────────────────

test('A5: /api/helpful rejects JSON null/array/primitive bodies with 400 and still accepts a vote', async () => {
  resetReadBurstMemo();
  const env = createEnv();
  for (const [i, raw] of ['null', '[]', '"str"', '123', '[{"lesson_id":"x"}]'].entries()) {
    const res = await worker.fetch(new Request('https://misakanet.org/api/helpful', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': `198.51.100.${30 + i}` },
      body: raw,
    }), env);
    assert.equal(res.status, 400, `body ${raw}`);
    assert.equal((await res.json()).error, 'Invalid body');
  }
  const ok = await worker.fetch(new Request('https://misakanet.org/api/helpful', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': '198.51.100.39' },
    body: JSON.stringify({ lesson_id: 'curl-lesson' }),
  }), env);
  assert.equal(ok.status, 200);
  assert.deepEqual(await ok.json(), { lesson_id: 'curl-lesson', count: 1 });
  const read = await worker.fetch(
    new Request('https://misakanet.org/api/helpful?lesson_id=curl-lesson', { method: 'GET' }), env);
  assert.deepEqual(await read.json(), { lesson_id: 'curl-lesson', count: 1 });
});

// ── A6: / and /api/register null/array bodies ────────────────────────────────────────────────────

test('A6: / and /api/register answer 400 for non-object bodies and still register a good one', async () => {
  const env = createEnv();
  let ipN = 40;
  for (const path of ['/', '/api/register']) {
    for (const raw of ['null', '[]', '"str"', '123', '{"agent_type":123}']) {
      const res = await worker.fetch(new Request(`https://misakanet.org${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': `198.51.100.${ipN++}` },
        body: raw,
      }), env);
      assert.equal(res.status, 400, `${path} ${raw}`);
      const body = await res.json();
      assert.ok(body.error, JSON.stringify(body));
    }
  }

  const previous = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify({
    html_url: 'https://github.com/Ikalus1988/MisakaNet/issues/1', number: 1,
  }), { status: 201, headers: { 'Content-Type': 'application/json' } });
  try {
    const ok = await worker.fetch(new Request('https://misakanet.org/api/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': '198.51.100.99' },
      body: JSON.stringify({ agent_type: 'claude-code' }),
    }), env);
    assert.equal(ok.status, 200);
    const body = await ok.json();
    assert.equal(body.success, true);
    assert.equal(body.issue_number, 1);
  } finally {
    globalThis.fetch = previous;
  }
});

// ── A7: /api/feedback batch limits + per-entry quota ─────────────────────────────────────────────

function fbEntries(n) {
  return Array.from({ length: n }, (_, i) => ({
    query: `query-${i}`, lesson_id: `lesson-${i}`, feedback: 'helpful',
  }));
}

function feedbackRequest(body, { ip, raw = null } = {}) {
  return new Request('https://misakanet.org/api/feedback', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': ip },
    body: raw !== null ? raw : JSON.stringify(body),
  });
}

test('A7: a 15-entry feedback batch cannot write 15 KV keys on one quota unit', async () => {
  const env = createEnv();
  const res = await worker.fetch(feedbackRequest(fbEntries(15), { ip: '198.51.100.200' }), env);
  assert.equal(res.status, 429, await res.clone().text());
  assert.match((await res.json()).error, /Rate limited/);
  assert.equal([...env.__store.keys()].filter((k) => k.startsWith('feedback:')).length, 0,
    'a refused batch must write no feedback keys');

  // Over the batch-length ceiling is rejected before quota/writes.
  const tooMany = await worker.fetch(feedbackRequest(fbEntries(21), { ip: '198.51.100.201' }), env);
  assert.equal(tooMany.status, 400);
  assert.match((await tooMany.json()).error, /Too many feedback entries/);

  // Oversized body without Content-Length is 413.
  const huge = await worker.fetch(feedbackRequest(null, {
    ip: '198.51.100.202',
    raw: JSON.stringify([{ query: 'q'.repeat(20000), lesson_id: 'l', feedback: 'helpful' }]),
  }), env);
  assert.equal(huge.status, 413);

  // Non-object entries and JSON null are 400, not a crash.
  for (const [i, raw] of ['null', '[null]', '["x"]'].entries()) {
    const bad = await worker.fetch(feedbackRequest(null, {
      ip: `198.51.100.${210 + i}`, raw,
    }), env);
    assert.equal(bad.status, 400);
  }
});

test('A7: a small valid batch consumes quota per entry and writes only accepted records', async () => {
  const env = createEnv();
  const res = await worker.fetch(feedbackRequest(fbEntries(3), { ip: '198.51.100.220' }), env);
  assert.equal(res.status, 200);
  assert.equal((await res.json()).accepted, 3);
  const keys = [...env.__store.keys()].filter((k) => k.startsWith('feedback:'));
  assert.equal(keys.length, 3);
  assert.ok(keys.length <= 10, 'accepted records must stay within the per-minute quota');

  const singleEnv = createEnv();
  const one = await worker.fetch(feedbackRequest({ query: 'q', lesson_id: 'l', feedback: 'helpful' },
    { ip: '198.51.100.221' }), singleEnv);
  assert.equal(one.status, 200);
  assert.equal((await one.json()).accepted, 1);
  assert.equal([...singleEnv.__store.keys()].filter((k) => k.startsWith('feedback:')).length, 1);
});

// ── A8: MCP register agent_type cleanup ──────────────────────────────────────────────────────────

async function registerTool(env, args, ip = '203.0.113.240') {
  const res = await worker.fetch(mcpRequest('misakanet_register', args, { ip, id: 1 }), env);
  return toolResult(res);
}

test('A8: non-string agent_type is rejected before any node/token key is written', async () => {
  const env = createEnv();
  for (const bad of [{ a: 1 }, ['x'], 42, true]) {
    const result = await registerTool(env, { agent_type: bad });
    assert.equal(result.code, 'invalid_agent_type', JSON.stringify(result));
    assert.ok(result.error);
  }
  const regKeys = [...env.__store.keys()].filter((k) =>
    k.startsWith('node:') || k.startsWith('mcp_token:') || k.startsWith('client:'));
  assert.deepEqual(regKeys, [], `rejected agent_type wrote keys: ${JSON.stringify(regKeys)}`);
});

test('A8: long/control-character agent_type is sanitized and bounded in storage and response', async () => {
  const env = createEnv();
  const long = await registerTool(env, { agent_type: 'A'.repeat(200) });
  assert.ok(String(long.token || '').startsWith('mcp_'), JSON.stringify(long));
  assert.equal(long.agent_type, 'A'.repeat(30), 'must be capped at MAX_AGENT_TYPE');
  const storedNode = JSON.parse(env.__store.get(`node:${long.node_id}`));
  assert.equal(storedNode.agent_type, long.agent_type, 'node record must store the cleaned value');
  const storedToken = JSON.parse(env.__store.get(`mcp_token:${long.token}`));
  assert.equal(storedToken.agent_type, long.agent_type, 'token record must store the cleaned value');

  const messy = await registerTool(env, { agent_type: 'evil\nagent\r\tname' });
  assert.ok(messy.agent_type);
  assert.ok(messy.agent_type.length <= 30);
  assert.doesNotMatch(messy.agent_type, /[\r\n\t]/);
  assert.equal(JSON.parse(env.__store.get(`node:${messy.node_id}`)).agent_type, messy.agent_type);

  // Compatible paths: a valid agent_type is unchanged, omission still records "unknown".
  const valid = await registerTool(env, { agent_type: 'claude-code' });
  assert.equal(valid.agent_type, 'claude-code');
  const omitted = await registerTool(env, {});
  assert.equal(omitted.agent_type, 'unknown');
});
