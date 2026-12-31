// Replay the 267-query retrieval benchmark against the **local** corpus and handler — offline.
//
// Why this exists next to `scripts/benchmarks/bench_live_267.py`
// ---------------------------------------------------
// The live replay measures one thing well: what a user gets today, semantic fallback and CJK fusion
// included. It cannot say whether the *lexical* path alone regressed, because it cannot turn those
// two off and there is no eval worker to turn them off in. This run can: it drives
// `workers/register-proxy-sw.js` over `data/lessons.json` in-process, the same way
// `workers/search-dual-floor.test.mjs` does, with no network and no deploy.
//
// What it is and is not
// ---------------------
// * It is **not** a re-measurement of the 2026-10-27 report. That run had two arms over a
//   300-lesson eval corpus; this is one arm over whatever `data/lessons.json` holds today, and the
//   ranking has changed three times since (b 0.75→0.5, superseded-lesson demotion, CJK fusion).
// * It **includes the CJK fusion arm** when it runs with no `MISAKANET_CJK_FUSE` override, because
//   that is what the worker does by default. Pass `--no-cjk-fuse` to see the pure-lexical number.
// * It writes nothing and asserts nothing. A floor belongs in a test that fails; this prints a
//   measurement a human reads, which is the same rule `scripts/benchmarks/bench_production_recall.py` follows.
//
// Usage:
//   node scripts/benchmarks/bench_local_267.mjs                  # human-readable
//   node scripts/benchmarks/bench_local_267.mjs --json out.json
//   node scripts/benchmarks/bench_local_267.mjs --no-cjk-fuse    # lexical only
//   node scripts/benchmarks/bench_local_267.mjs --limit 20
import { readFileSync, writeFileSync } from 'node:fs';
import worker, { buildBM25Index, BM25_INDEX_KEY } from '../../workers/register-proxy-sw.js';
import { testToken } from '../../workers/_test-token.mjs';
import { bucketRates, renderBuckets } from './bench_267_buckets.mjs';

const args = process.argv.slice(2);
const flag = (name) => args.includes(name);
const opt = (name, fallback) => {
  const i = args.indexOf(name);
  return i === -1 ? fallback : args[i + 1];
};

const LIMIT = Number(opt('--limit', '0')) || 0;
const TOP = Number(opt('--top', '5')) || 5;
const JSON_OUT = opt('--json', '');

const REPO = new URL('../..', import.meta.url);
const QUERIES = readFileSync(new URL('docs/benchmarks/retrieval-l1-267-queries.jsonl', REPO), 'utf8')
  .split('\n')
  .filter((line) => line.trim())
  .map((line) => JSON.parse(line));
const CORPUS = JSON.parse(readFileSync(new URL('data/lessons.json', REPO), 'utf8'));

function createEnv() {
  const store = new Map([
    [BM25_INDEX_KEY, JSON.stringify(buildBM25Index(CORPUS))],
    ['proxy:lessons', JSON.stringify({ ts: Date.now(), data: CORPUS })],
  ]);
  const env = {
    MCP_TOKEN: 'mcp_' + testToken('local-267'),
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
  // The live worker runs with fusion on; making that explicit here keeps "default" from meaning
  // "whatever the file happened to say the day this was written".
  env.MISAKANET_CJK_FUSE = flag('--no-cjk-fuse') ? '0' : '1';
  // Semantic fallback needs Vectorize, which an offline run does not have. Leaving it at its
  // default would make the worker try and swallow the failure per query; setting 0 states the
  // difference instead of hiding it.
  env.MISAKANET_SEMANTIC = '0';
  return env;
}

const env = createEnv();
let ip = 0;

async function search(query) {
  ip += 1;
  const response = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${env.MCP_TOKEN}`,
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      Origin: 'https://misakanet.org',
      'CF-Connecting-IP': `198.51.${Math.floor(ip / 200)}.${(ip % 200) + 1}`,
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_search', arguments: { query, top: TOP } },
    }),
  }), env);
  const body = await response.json();
  const payload = JSON.parse(body.result.content[0].text);
  return {
    ids: (payload.results || []).map((row) => row.id),
    noMatch: !!payload.no_match,
    source: String(payload.source || ''),
  };
}

const rows = LIMIT ? QUERIES.slice(0, LIMIT) : QUERIES;
const hits = { 1: 0, 3: 0, 5: 0 };
let rr = 0;
let noMatch = 0;
const sources = new Map();
//: One entry per query, in the shape `bucketRates` expects.
const perQuery = [];

for (const [i, row] of rows.entries()) {
  const { ids, noMatch: miss, source } = await search(row.query);
  sources.set(source, (sources.get(source) || 0) + 1);
  if (miss || ids.length === 0) noMatch += 1;
  for (const k of [1, 3, 5]) {
    if (ids.slice(0, k).includes(row.lesson_id)) hits[k] += 1;
  }
  const index = ids.indexOf(row.lesson_id);
  const rank = index === -1 ? null : index + 1;
  if (rank !== null) rr += 1 / rank;
  perQuery.push({
    lesson_id: row.lesson_id,
    lang: row.lang,
    overlap_bucket: row.overlap_bucket,
    rank,
    no_match: miss || ids.length === 0,
    ids,
    ok: true,   // this arm has no transport: the worker runs in-process
  });
  if ((i + 1) % 50 === 0 || i + 1 === rows.length) {
    const n = i + 1;
    console.log(`  ${n}/${rows.length}  R@1 ${(hits[1] / n).toFixed(3)}  no_match ${(noMatch / n).toFixed(3)}`);
  }
}

const n = rows.length || 1;
const summary = {
  benchmark: 'L1 retrieval (local corpus replay)',
  run_at: new Date().toISOString(),
  corpus_rows: CORPUS.length,
  query_count: rows.length,
  query_artifact: 'retrieval-l1-267-queries.jsonl',
  top: TOP,
  arms: {
    semantic_fallback: 'offline run: Vectorize is not available, so MISAKANET_SEMANTIC=0',
    cjk_fusion: env.MISAKANET_CJK_FUSE === '1' ? 'on (the worker default)' : 'off (--no-cjk-fuse)',
  },
  comparable_to_2026_10_27: false,
  why_not_comparable:
    'different corpus (this reads data/lessons.json as it stands), one arm, and the ranking changed '
    + 'after 2026-10-27 (b 0.75->0.5, superseded-lesson demotion, CJK fusion)',
  'R@1': hits[1] / n,
  'R@3': hits[3] / n,
  'R@5': hits[5] / n,
  MRR: rr / n,
  no_match: noMatch / n,
  errors: 0,
  sources: Object.fromEntries(sources),
  buckets: bucketRates(perQuery),
};
summary.target_met = summary['R@1'] >= 0.46 || summary.no_match <= 0.5;

console.log('');
console.log(`R@1 ${summary['R@1'].toFixed(3)}   R@3 ${summary['R@3'].toFixed(3)}   `
  + `R@5 ${summary['R@5'].toFixed(3)}   MRR ${summary.MRR.toFixed(3)}   `
  + `no_match ${summary.no_match.toFixed(3)}`);
console.log(`corpus ${CORPUS.length} rows · cjk_fuse ${summary.arms.cjk_fusion} · sources ${JSON.stringify(summary.sources)}`);
console.log(renderBuckets(summary.buckets));
console.log(`target (R@1 >= 0.46 or no_match <= 0.50): ${summary.target_met ? 'MET' : 'NOT MET'}`);
console.log('not comparable to the 2026-10-27 report: different corpus, one arm, ranking changed since');

if (JSON_OUT) {
  writeFileSync(JSON_OUT, JSON.stringify(summary, null, 2) + '\n', 'utf8');
  console.log(`wrote ${JSON_OUT}`);
}
