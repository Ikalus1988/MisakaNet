// semanticFallbackHits used to clamp the Vectorize topK to 10 even though callers ask for
// candidateTop (up to 120 under kind-filter overfetch). With returnMetadata: true Vectorize caps
// matches at 20, so the internal clamp must be 20 while preserving small requests and the default.
//
// Run: node --test workers/semantic-fallback-topk.test.mjs
import assert from 'node:assert/strict';
import test, { beforeEach } from 'node:test';
import worker, {
  buildBM25Index,
  invalidateBM25Memo,
  resetFaqMemo,
  resetLessonsReadState,
  resetReadBurstMemo,
  semanticFallbackHits,
} from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';

const TOKEN = testToken('semantic-topk');

const LIVE_VECTOR_LESSON = {
  id: 'vector-live', title: 'Paraphrase recovered lesson', domain: 'ops', status: 'published',
  tags: ['vector', 'paraphrase'], path: 'lessons/core/vector-live.md',
  problem: 'a paraphrase-only query finds this lesson through the vector channel',
  root_cause: 'the same failure described without the original error text',
  solution: 'match by embedding similarity and enrich the public row',
  summary: 'vector channel recovers paraphrased failures',
  verification: 'the returned row has a title and a path',
  evidence_level: 'E3',
  updated: '2026-12-17', created: '2026-12-01',
};

const LIVE_CJK_LESSON = {
  id: 'landlock-sandbox-lesson', title: 'wsl2 landlock 文件系统沙箱无法启动', domain: 'linux',
  status: 'published', tags: ['wsl2', 'landlock'], path: 'lessons/core/landlock.md',
  problem: '在 wsl2 里启用 landlock 文件系统沙箱后进程无法启动',
  root_cause: '内核不支持 landlock 或挂载选项错误',
  solution: '检查内核支持与挂载选项',
  summary: 'wsl2 landlock 文件系统沙箱启动失败',
  verification: 'sandbox starts and the process keeps running',
  evidence_level: 'E3',
  updated: '2026-12-16', created: '2026-12-01',
};

function resetIsolate() {
  invalidateBM25Memo();
  resetFaqMemo();
  resetLessonsReadState();
  resetReadBurstMemo();
}

beforeEach(resetIsolate);

function kvStore(rows) {
  const map = new Map(rows);
  return {
    async get(key, type) {
      if (!map.has(key)) return null;
      const raw = map.get(key);
      return type === 'json' ? JSON.parse(raw) : raw;
    },
    async put(key, value) { map.set(key, String(value)); },
    async delete(key) { map.delete(key); },
  };
}

function directEnv(vectorIds = ['vector-live']) {
  const queryCalls = [];
  const matches = vectorIds.map((id, index) => ({
    score: 0.9 - index * 0.6,
    metadata: { lesson_id: id },
  }));
  return {
    queryCalls,
    env: {
      AI: { async run() { return { data: [new Array(1024).fill(0.01)] }; } },
      VECTORIZE: {
        async query(_vector, options) {
          queryCalls.push(options);
          return { matches };
        },
      },
    },
  };
}

function searchEnv({ lessons, vectorIds, aliases = true }) {
  const queryCalls = [];
  const matches = vectorIds.map((id, index) => ({
    score: Math.max(0.45, 0.9 - index * 0.1),
    metadata: { lesson_id: id },
  }));
  const env = {
    MCP_TOKEN: TOKEN,
    queryCalls,
    ...(aliases ? {} : { MISAKANET_QUERY_ALIASES: '0' }),
    MISAKANET_KV: kvStore([
      ['worker_search_index', JSON.stringify(buildBM25Index(lessons, { textMode: 'rich' }))],
      ['proxy:lessons', JSON.stringify({ ts: Date.now(), data: lessons })],
    ]),
    AI: { async run() { return { data: [new Array(1024).fill(0.01)] }; } },
    VECTORIZE: {
      async query(_vector, options) {
        queryCalls.push(options);
        return { matches };
      },
    },
  };
  return env;
}

async function mcpSearch(env, query, { top = 5, detail = 'full', ...extra } = {}) {
  const response = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      'Origin': 'https://misakanet.org',
      'CF-Connecting-IP': '198.51.100.29',
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_search', arguments: { query, top, detail, ...extra } },
    }),
  }), env);
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.equal(body.error, undefined, JSON.stringify(body.error));
  return JSON.parse(body.result.content[0].text);
}

test('semanticFallbackHits asks Vectorize for 20 candidates when top is 20', async () => {
  const { env, queryCalls } = directEnv(['vector-live', 'vector-low']);
  const hits = await semanticFallbackHits(env, 'paraphrase query', 20, 0.4);
  assert.equal(queryCalls.length, 1);
  assert.equal(queryCalls[0].topK, 20, 'the old hard cap of 10 would fail here');
  assert.equal(queryCalls[0].returnMetadata, true);
  assert.deepEqual(hits, [{ id: 'vector-live', score: 0.9 }],
    'score floor and response projection stay unchanged');
});

test('semanticFallbackHits passes a small top through unchanged', async () => {
  const { env, queryCalls } = directEnv();
  await semanticFallbackHits(env, 'paraphrase query', 3, 0.4);
  assert.equal(queryCalls[0].topK, 3);
});

test('semanticFallbackHits falls back to 5 when top is omitted or zero', async () => {
  const { env, queryCalls } = directEnv();
  await semanticFallbackHits(env, 'paraphrase query');
  await semanticFallbackHits(env, 'paraphrase query', 0, 0.4);
  assert.deepEqual(queryCalls.map((call) => call.topK), [5, 5]);
});

test('semanticFallbackHits clamps high top at 20 and low top at 1', async () => {
  const { env, queryCalls } = directEnv();
  await semanticFallbackHits(env, 'paraphrase query', 25, 0.4);
  await semanticFallbackHits(env, 'paraphrase query', -4, 0.4);
  assert.deepEqual(queryCalls.map((call) => call.topK), [20, 1]);
});

test('MCP semantic fallback with large top and kind filter requests 20 vector candidates', async () => {
  const env = searchEnv({ lessons: [LIVE_VECTOR_LESSON], vectorIds: ['vector-live'] });
  const payload = await mcpSearch(env, 'qzxvector paraphraseonly', {
    top: 10, kind: 'evidence', detail: 'full',
  });
  assert.equal(env.queryCalls.length, 1);
  assert.equal(env.queryCalls[0].topK, 20, 'candidateTop=30 must reach the vector arm as the 20 cap, not 10');
  assert.equal(payload.source, 'worker-bm25+semantic');
  assert.deepEqual(payload.results.map((row) => row.id), ['vector-live']);
});

test('MCP CJK fusion with large top and kind filter requests 20 vector candidates', async () => {
  const env = searchEnv({
    lessons: [LIVE_CJK_LESSON],
    vectorIds: ['landlock-sandbox-lesson'],
    aliases: false,
  });
  const payload = await mcpSearch(env, 'wsl2 landlock 文件系统沙箱', {
    top: 10, kind: 'evidence', detail: 'full',
  });
  assert.equal(env.queryCalls.length, 1);
  assert.equal(env.queryCalls[0].topK, 20, 'CJK fusion candidateTop=30 must reach the vector arm as 20');
  assert.equal(payload.source, 'worker-bm25+cjk-fuse');
  assert.ok(payload.results.some((row) => row.id === 'landlock-sandbox-lesson'),
    JSON.stringify(payload.results));
});
