// Final search ranking, explicit rank/rank_score, and evidence-aware E0 downweight (2027-01-01).
//
// Live reproduction: misakanet_search("ChromaDB 重建 RAG 索引 删除 collection 批量导入 2000 条教训")
// returned results in RRF-fusion order while each row still carried its original BM25 score, so the
// list read 14.61 → 18.68 → 17.5 → 11.89 (not descending) and a weakly anchored E0 lesson sat at #1
// ahead of the E3 build SOP. The fixture below is a snapshot of the real D1 `lessons` rows involved
// (extracted read-only from misakanet-db on 2027-01-01; no synthetic lesson text).
//
// Run: node --test workers/search-rank-evidence.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import worker, {
  BM25_INDEX_KEY,
  buildBM25Index,
  invalidateBM25Memo,
  rerankSearchResults,
  assignResultRanks,
} from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';

const TOKEN = testToken('search-rank-evidence');
const LESSONS = JSON.parse(readFileSync(
  new URL('./fixtures/search-rank-evidence-lessons.json', import.meta.url), 'utf8'));

function createEnv({ withVector = false } = {}) {
  invalidateBM25Memo();
  const store = new Map([
    [BM25_INDEX_KEY, JSON.stringify(buildBM25Index(LESSONS))],
    ['proxy:lessons', JSON.stringify({ ts: Date.now(), data: LESSONS })],
  ]);
  const env = {
    MCP_TOKEN: TOKEN,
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
  if (withVector) {
    // Production Vectorize ordering observed 2027-01-01 for the review query (scores are the
    // cosine sims; order is what RRF consumes). Only fixture ids are returned so the mock is
    // self-contained, but the relative order reproduces the production failure: chroma is the
    // top vector hit yet old rerank dropped it below off-topic E2 neighbors.
    const vectorOrder = [
      ['chroma-rebuild-no-checkpoint-cn', 0.5506],
      ['disk-space-cleanup', 0.5326],
      ['rag-brand-contamination-detection-and-fix', 0.5150],
      ['rag-retrieval-sink-multilayer-cutoff', 0.50423],
      ['rag-retrieval-six-layer-silent-degradation', 0.49150],
      ['rag-kb-build-sop-anti-bsod', 0.48300],
    ];
    const known = new Set(LESSONS.map((l) => l.id));
    env.AI = { async run() { return { data: [new Array(1024).fill(0.01)] }; } };
    env.VECTORIZE = {
      async query() {
        return {
          matches: vectorOrder.filter(([id]) => known.has(id))
            .map(([id, score]) => ({ id, score, metadata: { lesson_id: id } })),
        };
      },
    };
  }
  return env;
}

let ipCounter = 0;
async function callTool(env, name, args) {
  ipCounter += 1;
  const response = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      Origin: 'https://misakanet.org',
      'CF-Connecting-IP': `198.51.100.${(ipCounter % 200) + 1}`,
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name, arguments: args },
    }),
  }), env);
  const body = await response.json();
  return JSON.parse(body.result.content[0].text);
}

function assertRankContract(results, label = '') {
  assert.ok(Array.isArray(results) && results.length > 0, `${label}: expected results`);
  assert.deepEqual(results.map((r) => r.rank), results.map((_, i) => i + 1),
    `${label}: rank must be 1..N in result order`);
  for (const r of results) {
    assert.equal(typeof r.rank_score, 'number', `${label}: ${r.id} rank_score missing`);
    assert.ok(Number.isFinite(r.rank_score), `${label}: ${r.id} rank_score not finite`);
  }
  for (let i = 1; i < results.length; i += 1) {
    assert.ok(results[i - 1].rank_score >= results[i].rank_score,
      `${label}: rank_score must be non-increasing (${results[i - 1].id}=${results[i - 1].rank_score} `
      + `before ${results[i].id}=${results[i].rank_score})`);
  }
}

const CHROMA_QUERY = 'ChromaDB 重建 RAG 索引 删除 collection 批量导入 2000 条教训';
const REVIEW_QUERY = 'ChromaDB 重建索引 批量导入 向量库 重复数据 collection 删除';

test('fixture carries the real lesson records the regression depends on', () => {
  const byId = new Map(LESSONS.map((l) => [l.id, l]));
  for (const id of [
    'chroma-rebuild-no-checkpoint-cn',
    'rag-kb-build-sop-anti-bsod',
    'rag-brand-contamination-detection-and-fix',
    'rag-retrieval-sink-multilayer-cutoff',
  ]) assert.ok(byId.has(id), `${id} missing from the fixture`);
  assert.equal(byId.get('chroma-rebuild-no-checkpoint-cn').evidence_level, 'E0');
  assert.equal(byId.get('rag-kb-build-sop-anti-bsod').evidence_level, 'E3');
  assert.equal(byId.get('rag-brand-contamination-detection-and-fix').evidence_level, 'E0');
  assert.equal(byId.get('rag-retrieval-sink-multilayer-cutoff').evidence_level, 'E2');
  assert.ok(byId.get('rag-kb-build-sop-anti-bsod').indexText.length > 500,
    'rich body needed to reproduce the production ranking');
});

test('Chroma rebuild intent: final order is global by rank_score, SOP in Top3, off-topic E0 out', async () => {
  const env = createEnv();
  const payload = await callTool(env, 'misakanet_search', {
    query: CHROMA_QUERY, top: 5, detail: 'compact',
  });
  const results = payload.results || [];
  assertRankContract(results, 'chroma intent');
  const ids = results.map((r) => r.id);
  const top3 = ids.slice(0, 3);
  assert.ok(top3.includes('rag-kb-build-sop-anti-bsod'),
    `strong E3 SOP missing from Top3: ${JSON.stringify(results.map((r) => [r.rank, r.id, r.rank_score, r.evidence_level]))}`);
  assert.ok(!top3.includes('rag-brand-contamination-detection-and-fix'),
    `off-topic E0 brand contamination must not be Top3: ${JSON.stringify(top3)}`);
  assert.ok(!top3.includes('rag-retrieval-sink-multilayer-cutoff'),
    `off-topic retrieval-sink must not be Top3: ${JSON.stringify(top3)}`);
  // The callers used to see a list where raw `score` was not descending (14.61 → 18.68 → …).
  // `score` stays the raw channel score for compatibility, so the ordering explanation lives in
  // `rank` / `rank_score`; assert that split is real on this fixture.
  assert.equal(results[0].id, 'rag-kb-build-sop-anti-bsod');
  assert.equal(results[0].evidence_level, 'E3');
  assert.ok(results.some((r, i) => i > 0 && results[i - 1].score < r.score),
    'fixture should still show a raw-score inversion after fusion (the honesty contract)');
});

test('rank and rank_score are present and identical across compact / summary / full', async () => {
  const env = createEnv();
  const levels = {};
  for (const detail of ['compact', 'summary', 'full']) {
    const payload = await callTool(env, 'misakanet_search', {
      query: CHROMA_QUERY, top: 3, detail,
    });
    levels[detail] = payload.results || [];
    assertRankContract(levels[detail], `detail=${detail}`);
    assert.deepEqual(levels[detail].map((r) => r.rank), [1, 2, 3], `detail=${detail}: top=3 slice ranks`);
    assert.ok(levels[detail].every((r) => typeof r.rank_score === 'number'), `detail=${detail} rank_score`);
  }
  const signature = (rows) => rows.map((r) => [r.id, r.rank, r.rank_score]);
  assert.deepEqual(signature(levels.compact), signature(levels.summary));
  assert.deepEqual(signature(levels.compact), signature(levels.full));

  const top2 = await callTool(env, 'misakanet_search', { query: CHROMA_QUERY, top: 2, detail: 'compact' });
  assert.deepEqual((top2.results || []).map((r) => r.rank), [1, 2], 'top slice re-numbers from 1');
});

test('kind filter keeps ranks consistent after filtering and slicing', async () => {
  const env = createEnv();
  const evidenceOnly = await callTool(env, 'misakanet_search', {
    query: CHROMA_QUERY, top: 5, detail: 'compact', kind: 'evidence',
  });
  const rows = evidenceOnly.results || [];
  assert.ok(rows.length > 0, 'expected at least the E3 SOP under kind=evidence');
  assertRankContract(rows, 'kind=evidence');
  assert.ok(rows.every((r) => !['lessons'].includes(r.kind) || r.kind === 'evidence'));
  assert.equal(rows[0].id, 'rag-kb-build-sop-anti-bsod');
});

test('relevant E0 (chroma checkpoint) and E3 (build SOP) both stay in Top3', async () => {
  const env = createEnv();
  const payload = await callTool(env, 'misakanet_search', {
    query: 'Chroma 建库 checkpoint collection 重建 批量导入', top: 5, detail: 'compact',
  });
  const results = payload.results || [];
  assertRankContract(results, 'relevant E0/E3');
  const top3 = results.slice(0, 3).map((r) => r.id);
  assert.ok(top3.includes('chroma-rebuild-no-checkpoint-cn'),
    `relevant E0 dropped out of Top3: ${JSON.stringify(results.map((r) => [r.id, r.rank_score, r.evidence_level]))}`);
  assert.ok(top3.includes('rag-kb-build-sop-anti-bsod'),
    `relevant E3 dropped out of Top3: ${JSON.stringify(results.map((r) => [r.id, r.rank_score, r.evidence_level]))}`);
  assert.ok(!top3.includes('rag-brand-contamination-detection-and-fix'));
});

test('general evidence rule: weakly anchored E0 ranks below relevant E0 and verified E2-E4 (no id cases)', () => {
  // Arbitrary ids/shapes: the rule is evidence level + topical anchor support, not a lesson-id list.
  const query = 'chromadb rebuild checkpoint collection delete bulk import';
  const rows = [
    { id: 'weak-e0', title: 'Brand contamination detection', tags: ['brand'], evidence_level: 'E0', score: 10 },
    { id: 'relevant-e0', title: 'Chroma rebuild checkpoint', tags: ['chroma', 'rebuild', 'checkpoint'], evidence_level: 'E0', score: 8 },
    { id: 'verified-e3', title: 'Chroma rebuild SOP', tags: ['chroma', 'rebuild', 'checkpoint'], evidence_level: 'E3', score: 8 },
    { id: 'unverified-neutral', title: 'Chroma rebuild notes', tags: ['chroma'], score: 8 },
  ];
  const ranked = rerankSearchResults(rows, { query, expandedQuery: query });
  const order = ranked.map((r) => r.id);
  assert.ok(order.indexOf('verified-e3') < order.indexOf('weak-e0'),
    `verified E3 must outrank weak E0: ${JSON.stringify(ranked.map((r) => [r.id, r.rank_score]))}`);
  assert.ok(order.indexOf('relevant-e0') < order.indexOf('weak-e0'),
    `anchored E0 must outrank weak E0: ${JSON.stringify(ranked.map((r) => [r.id, r.rank_score]))}`);
  assert.equal(order[order.length - 1], 'weak-e0',
    `weak E0 should be last: ${JSON.stringify(ranked.map((r) => [r.id, r.rank_score]))}`);
  // Rows without an evidence level keep their base score (legacy shape is neutral).
  const neutral = ranked.find((r) => r.id === 'unverified-neutral');
  assert.equal(neutral.rank_score, 8);

  assignResultRanks(ranked);
  assert.deepEqual(ranked.map((r) => r.rank), [1, 2, 3, 4]);
  assert.ok(!('rank' in rows[0]), 'rerank must not mutate the caller\'s raw rows in place');
});

test('simple English query carries rank/rank_score and sorts by rank_score even without CJK fusion', async () => {
  const env = createEnv();
  const payload = await callTool(env, 'misakanet_search', {
    query: 'chromadb checkpoint rebuild', top: 5, detail: 'compact',
  });
  const rows = payload.results || [];
  assertRankContract(rows, 'english');
  assert.equal(rows[0].id, 'rag-kb-build-sop-anti-bsod');
  // The E0 row has a higher raw lexical score in this fixture, but the verified/relevant ordering
  // is explained by rank_score — the explicit field a caller should sort/read (not raw score).
  assert.ok(rows.some((r, i) => i > 0 && rows[i - 1].score < r.score));
  for (const row of rows) {
    assert.equal(typeof row.rank, 'number');
    assert.equal(typeof row.rank_score, 'number');
  }
});

test('review query with mock vector arm: chroma + SOP Top3, brand/sink excluded, preflight same order', async () => {
  const env = createEnv({ withVector: true });
  const payload = await callTool(env, 'misakanet_search', {
    query: REVIEW_QUERY, top: 5, detail: 'compact',
  });
  const results = payload.results || [];
  assert.equal(payload.source, 'worker-bm25+cjk-fuse', 'mock vector arm must have fused');
  assertRankContract(results, 'review+vector');
  const top3 = results.slice(0, 3).map((r) => r.id);
  assert.ok(top3.includes('chroma-rebuild-no-checkpoint-cn'),
    `chroma missing from review Top3: ${JSON.stringify(results.map((r) => [r.rank, r.id, r.evidence_level, r.rank_score]))}`);
  assert.ok(top3.includes('rag-kb-build-sop-anti-bsod'),
    `SOP missing from review Top3: ${JSON.stringify(top3)}`);
  assert.ok(!top3.includes('rag-brand-contamination-detection-and-fix'),
    `brand contamination must not be Top3: ${JSON.stringify(top3)}`);
  assert.ok(!top3.includes('rag-retrieval-sink-multilayer-cutoff'),
    `off-topic E2 sink must not outrank the relevant E0 via the vector arm: ${JSON.stringify(top3)}`);

  const preflight = await callTool(env, 'misakanet_preflight', { intent: REVIEW_QUERY });
  assert.equal(preflight.risk_level, 'high', JSON.stringify(preflight));
  const matched = preflight.matched_lessons || [];
  assert.ok(matched.some((m) => m.id === 'chroma-rebuild-no-checkpoint-cn'),
    `preflight must include chroma: ${JSON.stringify(matched)}`);
  assert.deepEqual(matched.map((m) => m.id), top3,
    'preflight matched_lessons must use the same ordering + vector fusion as search');
  assert.ok(!matched.some((m) => m.id === 'rag-brand-contamination-detection-and-fix'),
    `preflight must not surface brand contamination: ${JSON.stringify(matched)}`);
});

test('topical-anchor rule: an off-topic verified E2/E3 neighbor cannot outrank a relevant E2 (no id cases)', () => {
  const query = 'chromadb rebuild checkpoint collection delete bulk import';
  const rows = [
    { id: 'relevant-e2', title: 'Chroma rebuild checkpoint', tags: ['chroma', 'rebuild'], evidence_level: 'E2', score: 8 },
    { id: 'offtopic-e2', title: 'Brand contamination detection', tags: ['brand'], evidence_level: 'E2', score: 10 },
    { id: 'partial-e3', title: 'Chroma notes', tags: ['chroma'], evidence_level: 'E3', score: 10 },
  ];
  const ranked = rerankSearchResults(rows, { query, expandedQuery: query });
  const order = ranked.map((r) => r.id);
  assert.equal(order[0], 'relevant-e2',
    `relevant E2 must be first: ${JSON.stringify(ranked.map((r) => [r.id, r.rank_score]))}`);
  assert.ok(order.indexOf('relevant-e2') < order.indexOf('offtopic-e2'));
  assert.ok(order.indexOf('partial-e3') < order.indexOf('offtopic-e2'),
    `zero-anchor E2 must not beat a partial-anchor E3: ${JSON.stringify(ranked.map((r) => [r.id, r.rank_score]))}`);
});

test('review query finds chroma lexically via alias expansion + product-variant floor credit', async () => {
  const env = createEnv();
  const payload = await callTool(env, 'misakanet_search', {
    query: REVIEW_QUERY, top: 5, detail: 'compact',
  });
  const results = payload.results || [];
  assertRankContract(results, 'review-lexical');
  const top3 = results.slice(0, 3).map((r) => r.id);
  assert.ok(top3.includes('chroma-rebuild-no-checkpoint-cn'),
    `lexical path must recall chroma for the review query: ${JSON.stringify(results.map((r) => [r.id, r.score, r.rank_score]))}`);
  assert.ok(top3.includes('rag-kb-build-sop-anti-bsod'));
  assert.ok(!top3.includes('rag-brand-contamination-detection-and-fix'));
});

test('Chinese high-risk preflight: risk_level is not low and matched_lessons use the search ordering', async () => {
  const env = createEnv();
  const intent = '用 ChromaDB 重建 RAG 索引（删除/重建 collection），并把 2000 条教训批量导入向量库';
  const preflight = await callTool(env, 'misakanet_preflight', { intent });
  assert.notEqual(preflight.risk_level, 'low', JSON.stringify(preflight));
  assert.equal(preflight.risk_level, 'high', JSON.stringify(preflight));
  const matched = preflight.matched_lessons || [];
  assert.ok(matched.length >= 1, `expected matched lessons: ${JSON.stringify(preflight)}`);
  assert.equal(matched[0].id, 'rag-kb-build-sop-anti-bsod',
    `strong SOP must be the top matched lesson: ${JSON.stringify(matched)}`);
  assert.ok(matched.every((m) => m.id !== 'rag-brand-contamination-detection-and-fix'),
    `off-topic E0 must not be in the top matches: ${JSON.stringify(matched)}`);
  assert.equal(matched[0].evidence_level, 'E3');
  assert.deepEqual(matched.map((m) => m.rank), matched.map((_, i) => i + 1));
  for (let i = 1; i < matched.length; i += 1) {
    assert.ok(matched[i - 1].rank_score >= matched[i].rank_score,
      `matched_lessons rank_score must be non-increasing: ${JSON.stringify(matched)}`);
  }

  // Same enrichment + rerank as search: searching the same intent text returns the same Top3.
  const search = await callTool(env, 'misakanet_search', { query: intent, top: 3, detail: 'compact' });
  assert.deepEqual(matched.map((m) => m.id), (search.results || []).map((r) => r.id),
    'preflight matched_lessons must use the same ordering semantics as search');
});
