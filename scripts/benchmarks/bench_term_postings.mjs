#!/usr/bin/env node
// Offline benchmark + parity check for Issue #6768 term-level postings.
//
// Usage: node scripts/benchmarks/bench_term_postings.mjs [--json] [--scale 10000] [--buckets N]
import { readFileSync } from 'node:fs';
import {
  buildBM25Index,
  bm25Tokenize,
  cjkBigrams,
  searchLessonsBM25,
  scoringQueryFor,
} from '../../workers/register-proxy-sw.js';
import {
  packTermPostings,
  createTermPostingsStore,
  loadTermPostingsIndexFromStore,
  enrichTopKHits,
  TERM_POSTINGS_BUCKET_COUNT,
  utf8Bytes,
} from '../../workers/lib/term-postings.js';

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
const BUCKETS_RAW = argValue('--buckets');
const BUCKET_COUNT = BUCKETS_RAW === null ? TERM_POSTINGS_BUCKET_COUNT : Number(BUCKETS_RAW);
if (BUCKETS_RAW !== null && (!Number.isInteger(BUCKET_COUNT) || BUCKET_COUNT <= 0)) {
  console.error(`--buckets expects a positive integer, got ${JSON.stringify(BUCKETS_RAW)}`);
  process.exit(2);
}
const D1_ROW_LIMIT_BYTES = 2_000_000;
const BUCKET_CANDIDATES = [8, 16, 32, 64, 128, 256];
// Heaps' Law exponent for the synthetic vocabulary: V(N) = V0 * (N / N0)^beta.
const HEAPS_BETA = 0.55;

const REPO = new URL('../../', import.meta.url);
const RAW = JSON.parse(readFileSync(new URL('data/lessons.json', REPO), 'utf8'));
const BASE_CORPUS = RAW.map((raw) => ({
  id: raw.id, title: raw.title || '', domain: raw.domain || '', status: raw.status || '',
  tags: raw.tags || [], path: raw.url || raw.path || '',
  description: (raw.summary || '').slice(0, 400),
  indexText: `${raw.summary || ''} ${raw.preview || ''}`.slice(0, 6000),
}));

function heapsVocabularyAt(baseVocab, baseDocs, docs) {
  if (!baseDocs || docs <= 0) return 0;
  return Math.round(baseVocab * Math.pow(docs / baseDocs, HEAPS_BETA));
}

function synthesizeCorpus(base, target) {
  if (target <= base.length) {
    return {
      corpus: base.slice(0, target).map((row) => ({ ...row })),
      meta: {
        method: "base-slice", heaps_beta: null, base_docs: base.length,
        base_vocab_terms: null, target_vocab_terms: null, injected_terms: 0,
        base_cjk_vocab_terms: null, target_cjk_vocab_terms: null, injected_cjk_terms: 0,
      },
    };
  }
  const baseIndex = buildBM25Index(base);
  const baseVocab = Object.keys(baseIndex.terms || {}).length;
  const baseCjkTerms = Object.keys((baseIndex.cjk && baseIndex.cjk.terms) || {});
  const baseCjkVocab = baseCjkTerms.length;
  const baseCjkSet = new Set(baseCjkTerms);
  const targetVocab = heapsVocabularyAt(baseVocab, base.length, target);
  const targetCjkVocab = heapsVocabularyAt(baseCjkVocab, base.length, target);
  const out = base.map((row) => ({ ...row }));
  let injected = 0;
  let injectedCjk = 0;
  let cjkCandidate = 0;
  const nextCjkBigram = () => {
    while (true) {
      const low = cjkCandidate % 20900;
      const high = Math.floor(cjkCandidate / 20900);
      cjkCandidate += 1;
      if (high >= 20900) throw new Error("CJK synthetic vocabulary exhausted");
      // Two CJK chars form exactly one bigram; pairs are separated by spaces so no cross-pair
      // bigram appears. Skip pairs already present in the real corpus so new vocab is truly new.
      const pair = String.fromCharCode(0x4E00 + low) + String.fromCharCode(0x4E00 + high);
      if (!baseCjkSet.has(pair)) return pair;
    }
  };
  for (let i = base.length; i < target; i += 1) {
    const source = base[i % base.length];
    const wanted = Math.max(0, heapsVocabularyAt(baseVocab, base.length, i + 1) - baseVocab);
    const novel = [];
    while (injected < wanted) {
      novel.push(`zzsyn${injected.toString(36).padStart(6, "0")}`);
      injected += 1;
    }
    const wantedCjk = Math.max(0, heapsVocabularyAt(baseCjkVocab, base.length, i + 1) - baseCjkVocab);
    const novelCjk = [];
    while (injectedCjk < wantedCjk) {
      novelCjk.push(nextCjkBigram());
      injectedCjk += 1;
    }
    const parts = [source.indexText];
    if (novel.length) parts.push(novel.join(' '));
    if (novelCjk.length) parts.push(novelCjk.join(' '));
    out.push({
      ...source,
      id: `${source.id}~scale-${i}`,
      path: source.path ? `${source.path.replace(/\.md$/, '')}~scale-${i}.md` : `lessons/scale/${i}.md`,
      indexText: parts.join(' '),
    });
  }
  return {
    corpus: out,
    meta: {
      method: "heaps-law", heaps_beta: HEAPS_BETA, base_docs: base.length,
      base_vocab_terms: baseVocab, target_vocab_terms: targetVocab, injected_terms: injected,
      base_cjk_vocab_terms: baseCjkVocab, target_cjk_vocab_terms: targetCjkVocab,
      injected_cjk_terms: injectedCjk,
    },
  };
}

const SYNTHESIZED = SCALE > 0
  ? synthesizeCorpus(BASE_CORPUS, SCALE)
  : {
      corpus: BASE_CORPUS,
      meta: { method: "real-corpus", heaps_beta: null, base_docs: BASE_CORPUS.length,
        base_vocab_terms: null, target_vocab_terms: null, injected_terms: 0,
        base_cjk_vocab_terms: null, target_cjk_vocab_terms: null, injected_cjk_terms: 0 },
    };
const CORPUS = SYNTHESIZED.corpus;
const CORPUS_META = SYNTHESIZED.meta;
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
const packed = await packTermPostings(fullIndex, { bucketCount: BUCKET_COUNT });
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
    bucket_scan_bytes: loaded.metrics.bucket_scan_bytes || 0,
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
const bucketScanBytes = rows.map(r => r.bucket_scan_bytes).sort((a, b) => a - b);
const buckets = rows.map(r => r.buckets_read).sort((a, b) => a - b);
const reads = rows.map(r => r.reads_search).sort((a, b) => a - b);
const bucketSizes = packed.buckets.map(b => ({ bucket: b.bucket, bytes: b.bytes, entries: b.entries }));
const bucketByteValues = packed.buckets.map(b => b.bytes).sort((a, b) => a - b);
const bucketBytesStats = {
  p50: percentile(bucketByteValues, 0.5),
  p95: percentile(bucketByteValues, 0.95),
  max: bucketByteValues[bucketByteValues.length - 1] || 0,
  min: bucketByteValues[0] || 0,
  limit_bytes: D1_ROW_LIMIT_BYTES,
  p50_ratio_of_limit: Number((percentile(bucketByteValues, 0.5) / D1_ROW_LIMIT_BYTES).toFixed(4)),
  p95_ratio_of_limit: Number((percentile(bucketByteValues, 0.95) / D1_ROW_LIMIT_BYTES).toFixed(4)),
  max_ratio_of_limit: Number((capacity.max_bucket_bytes / D1_ROW_LIMIT_BYTES).toFixed(4)),
  max_percent_of_limit: Number((capacity.max_bucket_bytes / D1_ROW_LIMIT_BYTES * 100).toFixed(2)),
};
const fullJsonBytes = utf8Bytes(JSON.stringify(fullIndex));
const enVocabTerms = Object.keys(fullIndex.terms || {}).length;
const cjkVocabTerms = Object.keys((fullIndex.cjk && fullIndex.cjk.terms) || {}).length;
const summary = {
  evidence_source: "offline-synthetic-mock",
  evidence_note: "Pure Node in-memory clone of term_postings_buckets; no SQLite/json_extract, D1 network, Wrangler, or Worker CPU/memory limits are exercised.",
  scale: SCALE > 0 ? SCALE : null,
  corpus_rows: CORPUS.length,
  corpus: {
    real_docs: BASE_CORPUS.length,
    rows: CORPUS.length,
    synthetic: SCALE > 0,
    ...CORPUS_META,
    en_vocab_terms: enVocabTerms,
    cjk_vocab_terms: cjkVocabTerms,
  },
  vocabulary: { en_terms: enVocabTerms, cjk_terms: cjkVocabTerms },
  query_count: rows.length,
  floor_query_count: FLOOR_QUERIES.length,
  bucket_count: BUCKET_COUNT,
  meta_bytes: packed.metaBytes,
  bucket_rows_bytes: packed.buckets.reduce((s, b) => s + b.bytes, 0),
  bucket_max_bytes: capacity.max_bucket_bytes,
  bucket_limit_bytes: D1_ROW_LIMIT_BYTES,
  bucket_bytes: bucketBytesStats,
  total_index_bytes: packed.totalBytes,
  full_index_json_bytes: fullJsonBytes,
  capacity: { ...capacity, bucket_bytes: bucketBytesStats },
  bytes_per_search: {
    p50: percentile(bytes, 0.5),
    p95: percentile(bytes, 0.95),
    max: bytes[bytes.length - 1] || 0,
    index_only_p50: percentile(indexBytes, 0.5),
    index_only_p95: percentile(indexBytes, 0.95),
    basis: "meta + json_extract posting payloads + top-k rows",
  },
  bucket_scan_bytes_per_search: {
    p50: percentile(bucketScanBytes, 0.5),
    p95: percentile(bucketScanBytes, 0.95),
    max: bucketScanBytes[bucketScanBytes.length - 1] || 0,
    basis: "full bucket row bytes scanned by json_extract (excludes meta/top-k)",
  },
  buckets_read: {
    p50: percentile(buckets, 0.5),
    p95: percentile(buckets, 0.95),
    max: buckets[buckets.length - 1] || 0,
    cap: BUCKET_COUNT,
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

const thresholds = {
  bytes_p50_lt_80k: summary.bytes_per_search.p50 < 80 * 1024,
  bytes_p95_lt_120k: summary.bytes_per_search.p95 < 120 * 1024,
  buckets_le_configured: summary.buckets_read.max <= BUCKET_COUNT,
  ...(BUCKET_COUNT === 8 ? { buckets_le_8: summary.buckets_read.max <= 8 } : {}),
  parity_exact: summary.parity.mismatches === 0
    && summary.parity.domain_mismatches === 0
    && summary.parity.floor_mismatches === 0,
  reads_below_baseline: summary.reads_per_search.max < summary.reads_per_search.baseline_cold_rows,
  bucket_max_under_limit: !capacity.bucket_over_limit,
  bucket_scan_bytes_reported: summary.bucket_scan_bytes_per_search.p50 > 0
    && summary.bucket_scan_bytes_per_search.p95 >= summary.bucket_scan_bytes_per_search.p50
    && summary.bucket_scan_bytes_per_search.p50 >= summary.bytes_per_search.index_only_p50,
  capacity_recommendation_fits: capacity.recommended_max_bucket_bytes <= D1_ROW_LIMIT_BYTES,
};
const ok = Object.values(thresholds).every(Boolean);
summary.thresholds = thresholds;
summary.ok = ok;

if (JSON_OUT) {
  console.log(JSON.stringify(summary, null, 2));
} else {
  console.log(`term postings bench${SCALE > 0 ? ` (--scale ${SCALE})` : ''}${BUCKET_COUNT !== TERM_POSTINGS_BUCKET_COUNT ? ` (--buckets ${BUCKET_COUNT})` : ''} - ${CORPUS.length} docs, ${rows.length} + ${FLOOR_QUERIES.length} floor queries`);
  console.log(`  evidence_source: ${summary.evidence_source} (${summary.evidence_note})`);
  console.log(`  corpus: source ${CORPUS_META.method}, real ${BASE_CORPUS.length} -> ${CORPUS.length} docs, en vocab ${enVocabTerms} (injected ${CORPUS_META.injected_terms ?? 0}), cjk vocab ${cjkVocabTerms} (injected ${CORPUS_META.injected_cjk_terms ?? 0})${CORPUS_META.heaps_beta ? `, heaps beta ${CORPUS_META.heaps_beta}` : ''}`);
  console.log(`  storage: meta ${summary.meta_bytes} B, buckets ${summary.bucket_rows_bytes} B, full index ${fullJsonBytes} B`);
  console.log(`  bucket bytes p50 ${bucketBytesStats.p50} B, p95 ${bucketBytesStats.p95} B, max ${bucketBytesStats.max} B (${bucketBytesStats.max_percent_of_limit.toFixed(1)}% of ${D1_ROW_LIMIT_BYTES} B D1 row cap${capacity.bucket_over_limit ? ', OVER LIMIT' : ''})`);
  console.log(`  bytes/search (json_extract+topk) p50 ${summary.bytes_per_search.p50} B, p95 ${summary.bytes_per_search.p95} B, max ${summary.bytes_per_search.max} B`);
  console.log(`  index-only bytes/search p50 ${summary.bytes_per_search.index_only_p50} B, p95 ${summary.bytes_per_search.index_only_p95} B`);
  console.log(`  bucket scan bytes/search (full rows) p50 ${summary.bucket_scan_bytes_per_search.p50} B, p95 ${summary.bucket_scan_bytes_per_search.p95} B, max ${summary.bucket_scan_bytes_per_search.max} B`);
  console.log(`  baseline ref: 7.6 MB / 12.4 MB -> reduction p50 ${(7.6 * 1024 * 1024 / Math.max(1, summary.bytes_per_search.p50)).toFixed(0)}x, p95 ${(12.4 * 1024 * 1024 / Math.max(1, summary.bytes_per_search.p95)).toFixed(0)}x`);
  console.log(`  capacity: ${capacity.current_buckets} buckets -> recommended ${capacity.recommended_bucket_count} buckets (max ${capacity.recommended_max_bucket_bytes} B); expansion threshold ~${capacity.estimated_max_docs_at_current_buckets} docs at ${capacity.current_buckets} buckets`);
  console.log(`  D1 buckets read p50 ${summary.buckets_read.p50}, p95 ${summary.buckets_read.p95}, max ${summary.buckets_read.max} (cap ${summary.buckets_read.cap})`);
  console.log(`  D1 rows/search p50 ${summary.reads_per_search.p50}, p95 ${summary.reads_per_search.p95}, max ${summary.reads_per_search.max} (cold baseline ${summary.reads_per_search.baseline_cold_rows})`);
  console.log(`  parity: queries ${rows.length - summary.parity.mismatches}, domain mismatches ${summary.parity.domain_mismatches}, floor mismatches ${summary.parity.floor_mismatches}`);
  console.log(`  thresholds: ${JSON.stringify(thresholds)}`);
  console.log(`  ${ok ? "PASS" : "FAIL"}`);
}
if (!ok) process.exit(1);
