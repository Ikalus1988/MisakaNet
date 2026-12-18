// Vectorize hits can outlive a lesson row deleted from D1/corpus. Enrichment must drop those
// hits instead of returning empty shells, in both the semantic fallback (empty BM25 result) and the
// CJK fusion arm (BM25 hit present), on the legacy corpus path and the on-mode top-k path.
//
// The main in-mode term-postings path already passes `{ dropMissing: true }` (#6803/#6805). These
// tests cover the remaining Vectorize call sites in `handleMcpToolCall` and assert the real served
// result rows, not just the helper arguments.
//
// Run: node --test workers/search-vector-deleted-docs.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import worker, {
  buildBM25Index,
  invalidateBM25Memo,
  resetFaqMemo,
  resetLessonsReadState,
  resetReadBurstMemo,
} from './register-proxy-sw.js';
import {
  packTermPostings,
  TERM_POSTINGS_META_KEY,
  TERM_POSTINGS_BUCKET_COUNT,
  TERM_POSTINGS_SLOT_STRIDE,
} from './lib/term-postings.js';
import { withKvStore } from './_test-kv-store.mjs';
import { testToken } from './_test-token.mjs';

const TOKEN = testToken('vector-deleted-docs');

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

function vectorEnv({ lessons, vectorIds, onModeD1 = null, aliases = true }) {
  const matches = vectorIds.map((id, index) => ({
    score: Math.max(0.45, 0.9 - index * 0.1),
    metadata: { lesson_id: id },
  }));
  return {
    MCP_TOKEN: TOKEN,
    ...(aliases ? {} : { MISAKANET_QUERY_ALIASES: '0' }),
    MISAKANET_KV: kvStore([
      ['worker_search_index', JSON.stringify(buildBM25Index(lessons, { textMode: 'rich' }))],
      ['proxy:lessons', JSON.stringify({ ts: Date.now(), data: lessons })],
    ]),
    AI: {
      async run() { return { data: [new Array(1024).fill(0.01)] }; },
    },
    VECTORIZE: {
      async query() { return { matches }; },
    },
    ...(onModeD1 ? { MISAKANET_D1: onModeD1, MISAKANET_TERM_POSTINGS: 'on' } : {}),
  };
}

async function mcpSearch(env, query, { top = 5, detail = 'full', ...extra } = {}) {
  const response = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      'Origin': 'https://misakanet.org',
      'CF-Connecting-IP': '198.51.100.23',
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

/** A D1 stand-in for the on-mode path: term-postings sidecar + lessons by id, kv_store wrapper. */
async function onModeD1(liveLessons) {
  const index = buildBM25Index(liveLessons, { textMode: 'rich' });
  const syncStamp = 'sync-2026-12-18-vector-deleted';
  index.syncStamp = syncStamp;
  const packed = await packTermPostings(index, {
    syncStamp,
    slot: 0,
    bucketCount: TERM_POSTINGS_BUCKET_COUNT,
    slotStride: TERM_POSTINGS_SLOT_STRIDE,
  });
  const bucketRows = new Map();
  for (const bucket of packed.buckets) {
    bucketRows.set(Number(bucket.bucket), {
      bucket: Number(bucket.bucket), payload: bucket.text, version: 1, sync_stamp: syncStamp,
    });
  }
  const dbRows = liveLessons.map((lesson) => ({
    ...lesson,
    tags: JSON.stringify(lesson.tags || []),
    frontmatter: JSON.stringify({ evidence_level: lesson.evidence_level || '' }),
  }));

  const inner = {
    prepare(sql) {
      const text = String(sql);
      if (/FROM term_postings_buckets/i.test(text)) {
        const columns = (text.match(/AS v\d+/g) || []).length;
        const stmt = {
          bind(...args) { stmt.args = args; return stmt; },
          async all() {
            const bucket = Number(stmt.args[columns]);
            const expectedSync = String(stmt.args[columns + 1] ?? '');
            const expectedVersion = Number(stmt.args[columns + 2] ?? 1);
            const row = bucketRows.get(bucket);
            if (!row || String(row.sync_stamp) !== expectedSync || Number(row.version) !== expectedVersion) {
              return { results: [], meta: { rows_read: 0 } };
            }
            const map = JSON.parse(row.payload);
            const out = { sync_stamp: row.sync_stamp, version: row.version };
            for (let i = 0; i < columns; i += 1) {
              const path = String(stmt.args[i]);
              const key = path.slice(3, -1).replace(/\\(["\\])/g, '$1');
              out[`v${i}`] = Object.prototype.hasOwnProperty.call(map, key)
                ? JSON.stringify(map[key]) : null;
            }
            return { results: [out], meta: { rows_read: 1 } };
          },
        };
        return stmt;
      }
      if (/FROM lessons/i.test(text) && /WHERE\s+id\s+IN/i.test(text)) {
        const selectMatch = /^SELECT\s+([\s\S]+?)\s+FROM lessons/i.exec(text);
        const columns = (selectMatch ? selectMatch[1] : '').split(',')
          .map((part) => part.trim()).filter(Boolean);
        const idInMatch = /WHERE\s+id\s+IN\s*\(([^)]*)\)/i.exec(text);
        const idCount = idInMatch
          ? idInMatch[1].split(',').map((part) => part.trim()).filter(Boolean).length : 0;
        const limitMatch = /\bLIMIT\s+(\d+)/i.exec(text);
        const limit = limitMatch ? Number(limitMatch[1]) : Number.POSITIVE_INFINITY;
        const stmt = {
          bind(...args) { stmt.args = args; return stmt; },
          async all() {
            const ids = new Set((stmt.args || []).slice(0, idCount).map(String));
            const chosen = dbRows.filter((row) => ids.has(String(row.id)))
              .sort((a, b) => String(b.updated || '').localeCompare(String(a.updated || '')))
              .slice(0, limit);
            return {
              results: chosen.map((row) => {
                const out = {};
                for (const col of columns) out[col] = row[col] == null ? '' : row[col];
                return out;
              }),
              meta: { rows_read: chosen.length },
            };
          },
        };
        return stmt;
      }
      return {
        bind() { return this; },
        async all() { return { results: [], meta: { rows_read: 0 } }; },
        async first() { return null; },
        async run() { return { success: true, meta: { changes: 0 } }; },
      };
    },
  };
  const wrapped = withKvStore(inner);
  wrapped.kvStore.set(TERM_POSTINGS_META_KEY, { value: packed.metaText, expires_at: null });
  return wrapped;
}

test('semantic fallback drops vector hits whose lesson was deleted instead of serving empty shells', async () => {
  resetIsolate();
  const env = vectorEnv({ lessons: [LIVE_VECTOR_LESSON], vectorIds: ['deleted-vector-lesson', 'vector-live'] });
  const payload = await mcpSearch(env, 'qzxvector paraphraseonly');
  assert.equal(payload.source, 'worker-bm25+semantic');
  assert.deepEqual(payload.results.map((row) => row.id), ['vector-live'], JSON.stringify(payload.results));
  const hit = payload.results[0];
  assert.equal(hit.title, LIVE_VECTOR_LESSON.title, 'the live row must be enriched, not a shell');
  assert.equal(hit.path, LIVE_VECTOR_LESSON.path);
  assert.equal(hit.evidence_level, 'E3');
  assert.equal(hit.evidence_label, 'Sandbox / CI verified recovery');
  assert.equal(hit.auto_apply, true);
  assert.ok(!payload.results.some((row) => !row.title || !row.path),
    `empty shell leaked: ${JSON.stringify(payload.results)}`);
});

test('semantic fallback with every vector hit deleted becomes an honest no_match', async () => {
  resetIsolate();
  const env = vectorEnv({ lessons: [LIVE_VECTOR_LESSON], vectorIds: ['deleted-vector-lesson'] });
  const payload = await mcpSearch(env, 'qzxvector paraphraseonly');
  assert.equal(payload.no_match, true, JSON.stringify(payload));
  assert.deepEqual(payload.results, []);
  assert.equal(payload.source, 'worker-bm25',
    'an emptied semantic fallback must not overwrite the lexical source with semantic');
  assert.ok(!payload.source.includes('semantic'), `polluted source: ${payload.source}`);
});

test('CJK fusion drops deleted vector hits before RRF and keeps the lexical answer intact', async () => {
  resetIsolate();
  const env = vectorEnv({
    lessons: [LIVE_CJK_LESSON],
    vectorIds: ['deleted-vector-lesson', 'landlock-sandbox-lesson'],
    aliases: false,
  });
  const payload = await mcpSearch(env, 'wsl2 landlock 文件系统沙箱');
  assert.equal(payload.source, 'worker-bm25+cjk-fuse');
  assert.ok(payload.results.some((row) => row.id === 'landlock-sandbox-lesson'),
    JSON.stringify(payload.results));
  assert.ok(!payload.results.some((row) => row.id === 'deleted-vector-lesson'),
    `deleted vector hit entered the fused answer: ${JSON.stringify(payload.results)}`);
  for (const row of payload.results) assert.ok(row.title && row.path,
    `empty shell leaked: ${JSON.stringify(row)}`);
});

test('on-mode semantic fallback drops a deleted vector hit from the bounded top-k read', async () => {
  resetIsolate();
  const liveLessons = [{ ...LIVE_VECTOR_LESSON, problem: 'paraphrase only vector channel', root_cause: '...', solution: '...' }];
  const d1 = await onModeD1(liveLessons);
  const env = vectorEnv({
    lessons: liveLessons, vectorIds: ['deleted-vector-lesson', 'vector-live'], onModeD1: d1,
  });
  const payload = await mcpSearch(env, 'qzxvector paraphraseonly');
  assert.equal(payload.source, 'worker-bm25+semantic');
  assert.deepEqual(payload.results.map((row) => row.id), ['vector-live'], JSON.stringify(payload.results));
  assert.equal(payload.results[0].title, LIVE_VECTOR_LESSON.title);
  assert.equal(payload.results[0].evidence_label, 'Sandbox / CI verified recovery');
});

test('on-mode CJK fusion drops a deleted top-k vector hit and keeps the fused lesson', async () => {
  resetIsolate();
  const liveLessons = [LIVE_CJK_LESSON];
  const d1 = await onModeD1(liveLessons);
  const env = vectorEnv({
    lessons: liveLessons,
    vectorIds: ['deleted-vector-lesson', 'landlock-sandbox-lesson'],
    onModeD1: d1,
    aliases: false,
  });
  const payload = await mcpSearch(env, 'wsl2 landlock 文件系统沙箱');
  assert.equal(payload.source, 'worker-bm25+cjk-fuse');
  assert.ok(payload.results.some((row) => row.id === 'landlock-sandbox-lesson'),
    JSON.stringify(payload.results));
  assert.ok(!payload.results.some((row) => row.id === 'deleted-vector-lesson'),
    `deleted vector hit entered the fused answer: ${JSON.stringify(payload.results)}`);
  for (const row of payload.results) assert.ok(row.title && row.path,
    `empty shell leaked: ${JSON.stringify(row)}`);
});

// ── kind-before-top alignment with local stdio (#6808) ──────────────────────────────────────────
// A selective kind filter must run before the caller's top slice. The backend over-fetches 3x
// when `kind !== "all"` so a mixed corpus whose first `top` hits are all another kind still fills
// the caller's requested window.
test('kind filtering runs before the top slice on a mixed-kind corpus (#6808 alignment)', async () => {
  resetIsolate();
  const filler = 'filler unrelated words keep the document long for bm25 normalization '.repeat(8);
  const lessons = [];
  for (let i = 1; i <= 3; i += 1) {
    lessons.push({
      id: `plain-high-${i}`, title: `widget signal crash lesson ${i}`, domain: 'ops',
      status: 'published', tags: ['widget'], path: `lessons/core/plain-high-${i}.md`,
      problem: `widget signal crash widget signal crash widget signal crash lesson ${i}`,
      root_cause: 'widget signal crash repeated', solution: 'widget signal crash repeated',
      summary: 'widget signal crash plain lesson',
      indexText: `widget signal crash ${'widget signal crash '.repeat(4)} plain ${i}`,
      updated: '2026-12-17', created: '2026-12-01',
    });
  }
  for (let i = 1; i <= 3; i += 1) {
    lessons.push({
      id: `evidence-low-${i}`, title: `evidence low ${i} widget`, domain: 'ops',
      status: 'published', tags: ['evidence'], path: `lessons/core/evidence-low-${i}.md`,
      problem: `signal crash ${filler}`, root_cause: 'widget', solution: 'oneshot',
      summary: `widget signal crash with ${filler}`,
      indexText: `widget signal crash ${filler}`,
      evidence_level: 'E3',
      updated: '2026-12-16', created: '2026-12-01',
    });
  }
  const env = vectorEnv({ lessons, vectorIds: [], aliases: false });
  // Without over-fetch the first two ranked hits are plain lessons; kind=evidence used to filter
  // them to zero. The refill must return the full top=2 evidence rows.
  const evidence = await mcpSearch(env, 'widget signal crash', {
    top: 2, detail: 'full', kind: 'evidence',
  });
  assert.equal(evidence.results.length, 2, JSON.stringify(evidence));
  assert.deepEqual(evidence.results.map((r) => r.id).sort(), ['evidence-low-1', 'evidence-low-2'],
    JSON.stringify(evidence.results));
  for (const row of evidence.results) {
    assert.equal(row.evidence_level, 'E3');
    assert.equal(row.evidence_label, 'Sandbox / CI verified recovery');
    assert.equal(row.auto_apply, true);
  }
  // The caller's top is still enforced after filtering when kind=all (no over-fetch leak).
  const unfiltered = await mcpSearch(env, 'widget signal crash', { top: 2, detail: 'full' });
  assert.equal(unfiltered.results.length, 2, JSON.stringify(unfiltered.results));
  assert.ok(unfiltered.results.every((r) => r.id.startsWith('plain-high-')),
    JSON.stringify(unfiltered.results.map((r) => r.id)));
});

// ── source pollution when every vector hit was deleted ─────────────────────────────────────────
test('CJK fusion with every vector hit deleted keeps the lexical source and answer', async () => {
  resetIsolate();
  const env = vectorEnv({
    lessons: [LIVE_CJK_LESSON],
    vectorIds: ['deleted-vector-lesson'],
    aliases: false,
  });
  const payload = await mcpSearch(env, 'wsl2 landlock 文件系统沙箱');
  assert.equal(payload.source, 'worker-bm25',
    'a fused list with zero vector survivors must not claim cjk-fuse or semantic');
  assert.ok(!payload.source.includes('semantic') && !payload.source.includes('cjk-fuse'),
    `polluted source: ${payload.source}`);
  assert.deepEqual(payload.results.map((r) => r.id), ['landlock-sandbox-lesson'],
    JSON.stringify(payload.results));
  for (const row of payload.results) assert.ok(row.title && row.path);
});

test('on-mode semantic fallback with every vector hit deleted is no_match without semantic source', async () => {
  resetIsolate();
  const liveLessons = [LIVE_VECTOR_LESSON];
  const d1 = await onModeD1(liveLessons);
  const env = vectorEnv({
    lessons: liveLessons, vectorIds: ['deleted-vector-lesson'], onModeD1: d1,
  });
  const payload = await mcpSearch(env, 'qzxvector paraphraseonly');
  assert.equal(payload.no_match, true, JSON.stringify(payload));
  assert.deepEqual(payload.results, []);
  assert.equal(payload.source, 'worker-bm25');
  assert.ok(!payload.source.includes('semantic'), `polluted source: ${payload.source}`);
});

test('on-mode CJK fusion with every vector hit deleted keeps the lexical source and answer', async () => {
  resetIsolate();
  const liveLessons = [LIVE_CJK_LESSON];
  const d1 = await onModeD1(liveLessons);
  const env = vectorEnv({
    lessons: liveLessons,
    vectorIds: ['deleted-vector-lesson'],
    onModeD1: d1,
    aliases: false,
  });
  const payload = await mcpSearch(env, 'wsl2 landlock 文件系统沙箱');
  assert.equal(payload.source, 'worker-bm25');
  assert.ok(!payload.source.includes('semantic') && !payload.source.includes('cjk-fuse'),
    `polluted source: ${payload.source}`);
  assert.deepEqual(payload.results.map((r) => r.id), ['landlock-sandbox-lesson'],
    JSON.stringify(payload.results));
  for (const row of payload.results) assert.ok(row.title && row.path);
});
