#!/usr/bin/env node
// Offline benchmark + parity check for Issue #6768 term-level postings.
//
// Usage: node scripts/bench_term_postings.mjs [--json] [--scale 10000]
import { readFileSync } from 'node:fs';
import {
  buildBM25Index,
  bm25Tokenize,
  cjkBigrams,
  searchLessonsBM25,
  scoringQueryFor,
} from '../workers/register-proxy-sw.js';
import {
  packTermPostings,
  createTermPostingsStore,
  loadTermPostingsIndexFromStore,
  enrichTopKHits,
  TERM_POSTINGS_BUCKET_COUNT,
  utf8Bytes,
} from '../workers/lib/term-postings.js';

const args = process.argv.slice(2);
const JSON_OUT = args.includes('--json');
function argValue(name) {
  const eq = args.find((arg) => arg.startsWith(`${name}=`));
  if (eq) return eq.slice(name.length + 1);
  const idx = args.indexOf(name);
  return idx >= 0 ? args[idx + 1] : null;
}
const SCALE_RAW = argValue('--scale');
const SCALE = SCALE_RAW === null ? 0 : Number(SCALE_RAW);
if (SCALE_RAW !== null && (!Number.isInteger(SCALE) || SCALE <= 0)) {
  console.error(`--scale expects a positive integer, got ${JSON.stringify(SCALE_RAW)}`);
  process.exit(2);
}
const D1_ROW_LIMIT_BYTES = 2_000_000;
const BUCKET_CANDIDATES = [8, 16, 32, 64, 128, 256];

const REPO = new URL('../', import.meta.url);
const RAW = JSON.parse(readFileSync(new URL('data/lessons.json', REPO), 'utf8'));
const BASE_CORPUS = RAW.map((raw) => ({
  id: raw.id, title: raw.title || '', domain: raw.domain || '', status: raw.status || '',
  tags: raw.tags || [], path: raw.url || raw.path || '',
  description: (raw.summary || '').slice(0, 400),
  indexText: `${raw.summary || ''} ${raw.preview || ''}`.slice(0, 6000),
}));

function synthesizeCorpus(base, target) {
  const out = [];
  for (let i = 0; i < target; i += 1) {
    const source = base[i % base.length];
    out.push({
      ...source,
      id: `${source.id}~scale-${i}`,
      path: source.path ? `${source.path.replace(/\.md$/, '')}~scale-${i}.md` : `lessons/scale/${i}.md`,
    });
  }
  return out;
}

const CORPUS = SCALE > 0 ? synthesizeCorpus(BASE_CORPUS, SCALE) : BASE_CORPUS;
const STATUS_BY_ID = new Map(CORPUS.map(row => [String(row.id), String(row.status || '')]));
const QUERIES = readFileSync(new URL('docs/benchmarks/retrieval-l1-267-queries.jsonl', REPO), 'utf8')
  .split('\n').filter(line => line.trim()).map(line => JSON.parse(line));
const FLOOR_QUERIES = readFileSync(new URL('data/search-floor-queries.jsonl', REPO), 'utf8')
  .split('\n').filter(line => line.trim()).map(line => JSON.parse(line));

function queryTermsFor(query, floorQuery) {
  const queryTerms = bm25Tokenize(query);
  const original = floorQuery ? bm25Tokenize(floorQuery) : queryTerms;
  const floorTerms = original.length ? original : queryTerms;
  return {
    enTerms: [...new Set([...queryTerms, ...floorTerms])],
    cjkTerms: cjkBigrams(floorQuery || query),
  };
}

function percentile(sorted, q) {
  if (!sorted.length) return 0;
  const idx = Math.min(sorted.length - 1, Math.floor(sorted.length * q));
  return sorted[idx];
}

const fullIndex = buildBM25Index(CORPUS);
const packed = await packTermPostings(fullIndex);
const store = createTermPostingsStore(packed);
const ENV = {};
const TOP = 5;
const recordsById = new Map(CORPUS.map(row => [row.id, row]));

async function assessBucketCapacity(index, currentPacked, docCount) {
  const currentMax = Math.max(0, ...currentPacked.buckets.map(b => b.bytes));
  let recommended = currentPacked.bucketCount;
  let recommendedMax = currentMax;
  let recommendedPacked = currentPacked;
  if (currentMax > D1_ROW_LIMIT_BYTES) {
    for (const candidate of BUCKET_CANDIDATES) {
      if (candidate <= currentPacked.bucketCount) continue;
      const trial = await packTermPostings(index, { bucketCount: candidate });
      const trialMax = Math.max(0, ...trial.buckets.map(b => b.bytes));
      recommended = candidate;
      recommendedMax = trialMax;
      recommendedPacked = trial;
      if (trialMax <= D1_ROW_LIMIT_BYTES) break;
    }
  }
  const estimatedMaxDocs = currentMax > 0
    ? Math.floor(docCount * D1_ROW_LIMIT_BYTES / currentMax)
    : null;
  return {
    bucket_limit_bytes: D1_ROW_LIMIT_BYTES,
    current_buckets: currentPacked.bucketCount,
    max_bucket_bytes: currentMax,
    bucket_over_limit: currentMax > D1_ROW_LIMIT_BYTES,
    headroom_bytes: D1_ROW_LIMIT_BYTES - currentMax,
    utilization: Number((currentMax / D1_ROW_LIMIT_BYTES).toFixed(4)),
    recommended_bucket_count: recommended,
    recommended_max_bucket_bytes: recommendedMax,
    recommended_total_bytes: recommendedPacked.totalBytes,
    estimated_max_docs_at_current_buckets: estimatedMaxDocs,
    expansion_doc_threshold: estimatedMaxDocs,
  };
}

const capacity = await assessBucketCapacity(fullIndex, packed, CORPUS.length);

async function runOne(row, { parityOnly = false } = {}) {
  const query = row.query;
  const floorQuery = query;
  const scoringQuery = scoringQueryFor(query, ENV);
  const terms = queryTermsFor(scoringQuery, floorQuery);
  const loaded = await loadTermPostingsIndexFromStore(store, terms.enTerms, terms.cjkTerms);
  if (!loaded) throw new Error("term postings store returned no index");
  const domain = row.domain || null;
  const oldResults = searchLessonsBM25(fullIndex, scoringQuery, null, TOP, floorQuery, null, STATUS_BY_ID);
  const newRaw = searchLessonsBM25(loaded.index, scoringQuery, null, TOP, floorQuery, null, STATUS_BY_ID);
  const newResults = enrichTopKHits(newRaw, CORPUS);
  const parity = JSON.stringify(oldResults) === JSON.stringify(newResults);
  if (parityOnly) return { parity, oldResults, newResults };
  const topK = newResults.length;
  const topkBytes = topkRowsBytes(newResults);
  const d1Rows = loaded.metrics.rows_read + topK;
  return {
    query,
    parity,
    oldResults,
    newResults,
    metrics: loaded.metrics,
    topk_rows_read: topK,
    topk_bytes: topkBytes,
    bytes_search: loaded.metrics.bytes_search + topkBytes,
    index_bytes: loaded.metrics.bytes_search,
    reads_search: d1Rows,
    buckets_read: loaded.metrics.buckets_read,
  };
}

function topkRowsBytes(results) {
  let total = 0;
  for (const hit of results || []) {
    const record = recordsById.get(String(hit.id || ""));
    if (!record) continue;
    const projected = {
      id: record.id, title: record.title, domain: record.domain,
      path: record.path, description: record.description, score: hit.score,
    };
    total += utf8Bytes(JSON.stringify(projected));
  }
  return total;
}

const rows = [];
const mismatches = [];
let domainParityFailures = 0;
for (const row of QUERIES) {
  const result = await runOne(row);
  rows.push(result);
  if (!result.parity) mismatches.push({ query: row.query, old: result.oldResults, new: result.newResults });
  const scored = scoringQueryFor(row.query, ENV);
  const terms = queryTermsFor(scored, row.query);
  const loaded = await loadTermPostingsIndexFromStore(store, terms.enTerms, terms.cjkTerms);
  const domain = row.domain || null;
  const oldDomain = searchLessonsBM25(fullIndex, scored, domain, TOP, row.query, null, STATUS_BY_ID);
  const newDomain = enrichTopKHits(
    searchLessonsBM25(loaded.index, scored, domain, TOP, row.query, null, STATUS_BY_ID), CORPUS,
  );
  if (JSON.stringify(oldDomain) !== JSON.stringify(newDomain)) domainParityFailures += 1;
}

let floorParityFailures = 0;
for (const row of FLOOR_QUERIES) {
  const scored = scoringQueryFor(row.query, ENV);
  const terms = queryTermsFor(scored, row.query);
  const loaded = await loadTermPostingsIndexFromStore(store, terms.enTerms, terms.cjkTerms);
  const oldFloor = searchLessonsBM25(fullIndex, scored, null, TOP, row.query, null, STATUS_BY_ID);
  const newFloor = enrichTopKHits(
    searchLessonsBM25(loaded.index, scored, null, TOP, row.query, null, STATUS_BY_ID), CORPUS,
  );
  if (JSON.stringify(oldFloor) !== JSON.stringify(newFloor)) {
    floorParityFailures += 1;
    mismatches.push({ query: row.query, kind: "floor", old: oldFloor, new: newFloor });
  }
}

const bytes = rows.map(r => r.bytes_search).sort((a, b) => a - b);
const indexBytes = rows.map(r => r.index_bytes).sort((a, b) => a - b);
const buckets = rows.map(r => r.buckets_read).sort((a, b) => a - b);
const reads = rows.map(r => r.reads_search).sort((a, b) => a - b);
const bucketSizes = packed.buckets.map(b => ({ bucket: b.bucket, bytes: b.bytes, entries: b.entries }));
const fullJsonBytes = utf8Bytes(JSON.stringify(fullIndex));
const summary = {
  scale: SCALE > 0 ? SCALE : null,
  corpus_rows: CORPUS.length,
  query_count: rows.length,
  floor_query_count: FLOOR_QUERIES.length,
  bucket_count: TERM_POSTINGS_BUCKET_COUNT,
  meta_bytes: packed.metaBytes,
  bucket_rows_bytes: packed.buckets.reduce((s, b) => s + b.bytes, 0),
  bucket_max_bytes: capacity.max_bucket_bytes,
  bucket_limit_bytes: D1_ROW_LIMIT_BYTES,
  total_index_bytes: packed.totalBytes,
  full_index_json_bytes: fullJsonBytes,
  capacity,
  bytes_per_search: {
    p50: percentile(bytes, 0.5),
    p95: percentile(bytes, 0.95),
    max: bytes[bytes.length - 1] || 0,
    index_only_p50: percentile(indexBytes, 0.5),
    index_only_p95: percentile(indexBytes, 0.95),
  },
  buckets_read: {
    p50: percentile(buckets, 0.5),
    p95: percentile(buckets, 0.95),
    max: buckets[buckets.length - 1] || 0,
    cap: TERM_POSTINGS_BUCKET_COUNT,
  },
  reads_per_search: {
    p50: percentile(reads, 0.5),
    p95: percentile(reads, 0.95),
    max: reads[reads.length - 1] || 0,
    baseline_cold_rows: CORPUS.length + 1,
    d1_cost_threshold: 100000,
  },
  parity: {
    mismatches: mismatches.length,
    queries: rows.filter(r => r.parity).length,
    domain_mismatches: domainParityFailures,
    floor_mismatches: floorParityFailures,
  },
  bucket_sizes: bucketSizes,
  mismatches: mismatches.slice(0, 5),
};

const thresholds = SCALE > 0
  ? {
      parity_exact: summary.parity.mismatches === 0
        && summary.parity.domain_mismatches === 0
        && summary.parity.floor_mismatches === 0,
      reads_below_baseline: summary.reads_per_search.max < summary.reads_per_search.baseline_cold_rows,
      bytes_search_reported: summary.bytes_per_search.p50 > 0
        && summary.bytes_per_search.p95 >= summary.bytes_per_search.p50,
      bucket_capacity_assessed: capacity.max_bucket_bytes > 0
        && Number.isFinite(capacity.estimated_max_docs_at_current_buckets),
      capacity_recommendation_fits: capacity.recommended_max_bucket_bytes <= D1_ROW_LIMIT_BYTES,
    }
  : {
      bytes_p50_lt_80k: summary.bytes_per_search.p50 < 80 * 1024,
      bytes_p95_lt_120k: summary.bytes_per_search.p95 < 120 * 1024,
      buckets_le_8: summary.buckets_read.max <= 8,
      parity_exact: summary.parity.mismatches === 0,
      reads_below_baseline: summary.reads_per_search.max < summary.reads_per_search.baseline_cold_rows,
      bucket_max_under_limit: !capacity.bucket_over_limit,
    };
const ok = Object.values(thresholds).every(Boolean);
summary.thresholds = thresholds;
summary.ok = ok;

if (JSON_OUT) {
  console.log(JSON.stringify(summary, null, 2));
} else {
  console.log(`term postings bench${SCALE > 0 ? ` (--scale ${SCALE})` : ''} - ${CORPUS.length} docs, ${rows.length} + ${FLOOR_QUERIES.length} floor queries`);
  console.log(`  storage: meta ${summary.meta_bytes} B, buckets ${summary.bucket_rows_bytes} B, full index ${fullJsonBytes} B`);
  console.log(`  bucket max ${capacity.max_bucket_bytes} B (${(capacity.utilization * 100).toFixed(1)}% of ${D1_ROW_LIMIT_BYTES} B D1 row cap${capacity.bucket_over_limit ? ', OVER LIMIT' : ''})`);
  console.log(`  bytes/search p50 ${summary.bytes_per_search.p50} B, p95 ${summary.bytes_per_search.p95} B, max ${summary.bytes_per_search.max} B`);
  console.log(`  index-only bytes/search p50 ${summary.bytes_per_search.index_only_p50} B, p95 ${summary.bytes_per_search.index_only_p95} B`);
  console.log(`  baseline ref: 7.6 MB / 12.4 MB -> reduction p50 ${(7.6 * 1024 * 1024 / Math.max(1, summary.bytes_per_search.p50)).toFixed(0)}x, p95 ${(12.4 * 1024 * 1024 / Math.max(1, summary.bytes_per_search.p95)).toFixed(0)}x`);
  console.log(`  capacity: ${capacity.current_buckets} buckets -> recommended ${capacity.recommended_bucket_count} buckets (max ${capacity.recommended_max_bucket_bytes} B); expansion threshold ~${capacity.estimated_max_docs_at_current_buckets} docs at ${capacity.current_buckets} buckets`);
  console.log(`  D1 buckets read p50 ${summary.buckets_read.p50}, p95 ${summary.buckets_read.p95}, max ${summary.buckets_read.max} (cap ${summary.buckets_read.cap})`);
  console.log(`  D1 rows/search p50 ${summary.reads_per_search.p50}, p95 ${summary.reads_per_search.p95}, max ${summary.reads_per_search.max} (cold baseline ${summary.reads_per_search.baseline_cold_rows})`);
  console.log(`  parity: queries ${rows.length - summary.parity.mismatches}, domain mismatches ${summary.parity.domain_mismatches}, floor mismatches ${summary.parity.floor_mismatches}`);
  console.log(`  thresholds: ${JSON.stringify(thresholds)}`);
  console.log(`  ${ok ? "PASS" : "FAIL"}`);
}
if (!ok) process.exit(1);
