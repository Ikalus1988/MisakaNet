// Unit tests for the public lesson coverage dashboard (Issue #905).
import assert from 'node:assert/strict';
import test from 'node:test';

import worker, {
  buildLessonCoverage,
  buildUnsolvedMap,
  handleLessonCoverage,
} from './register-proxy-sw.js';

const LESSONS = [
  { id: 'python-pip', title: 'Python pip timeout recovery', domain: 'devops', tags: ['pip', 'venv'], status: 'published' },
  { id: 'github-auth', title: 'GitHub token 401 recovery', domain: 'devops', tags: ['github', 'token'], status: 'published' },
  { id: 'draft-docker', title: 'Docker draft', domain: 'devops', tags: ['docker'], status: 'draft' },
];

const SIGNALS = {
  families: [
    { taskFamily: 'python-env', unsolved7d: 2, unsolved30d: 3, lastSeen: '2026-08-13' },
  ],
  staleLessons: [{ lessonId: 'python-pip', notHelpful30d: 2, lastSeen: '2026-08-12' }],
};

test('coverage classifies covered, review, and uncovered families', () => {
  const report = buildLessonCoverage(LESSONS, SIGNALS);
  assert.equal(report.metrics.totalLessons, 3);
  assert.equal(report.metrics.publishedLessons, 2);
  assert.equal(report.metrics.coveredFamilies, 2);
  assert.equal(report.metrics.coveragePercent, 16.7);
  assert.equal(report.metrics.gapCount, 11);

  const python = report.families.find((family) => family.taskFamily === 'python-env');
  assert.equal(python.coverageStatus, 'needs-review');
  assert.equal(python.lessonCount, 1);
  assert.equal(python.unsolved30d, 3);

  const glama = report.families.find((family) => family.taskFamily === 'glama-release');
  assert.equal(glama.coverageStatus, 'uncovered');
  assert.ok(report.gaps.some((family) => family.taskFamily === 'glama-release'));
});

test('handler returns valid JSON with explicit privacy metadata', async () => {
  const response = await handleLessonCoverage({
    LESSON_DATA: LESSONS,
    UNSOLVED_DATA: SIGNALS,
  });
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.equal(body.success, true);
  assert.equal(body.meta.lessonSource, 'data/lessons.json');
  assert.equal(body.meta.raw_query, false);
  assert.equal(body.meta.pii, false);
  assert.equal(body.staleLessons[0].lessonId, 'python-pip');
});

test('public worker route works without REGISTER_TOKEN or KV', async () => {
  const response = await worker.fetch(
    new Request('https://misakanet.org/api/insights/lesson-coverage'),
    { LESSON_DATA: LESSONS, UNSOLVED_DATA: SIGNALS },
  );
  assert.equal(response.status, 200);
});


/**
 * `caches.default` does not exist under `node --test`; install the two methods the route uses so
 * the edge-cache half can be asserted.
 */
function withFakeCache(run) {
  const store = new Map();
  const before = Object.getOwnPropertyDescriptor(globalThis, 'caches');
  globalThis.caches = {
    default: {
      async match(key) {
        const hit = store.get(key.url);
        return hit ? hit.clone() : undefined;
      },
      async put(key, response) { store.set(key.url, response.clone()); },
    },
  };
  return Promise.resolve().then(run).finally(() => {
    if (before) Object.defineProperty(globalThis, 'caches', before);
    else delete globalThis.caches;
  });
}

function createFakeKV(seed = {}) {
  const store = new Map(Object.entries(seed));
  const state = { lists: 0, maxConcurrentGets: 0, activeGets: 0 };
  return {
    state,
    async get(key, type) {
      state.activeGets += 1;
      state.maxConcurrentGets = Math.max(state.maxConcurrentGets, state.activeGets);
      await new Promise((resolve) => setTimeout(resolve, 5));
      state.activeGets -= 1;
      if (!store.has(key)) return null;
      const raw = store.get(key);
      return type === 'json' ? JSON.parse(raw) : raw;
    },
    async put(key, value) { store.set(key, value); },
    async delete(key) { store.delete(key); },
    async list({ prefix = '' } = {}) {
      state.lists += 1;
      const keys = [...store.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name }));
      return { keys, list_complete: true, cursor: null };
    },
  };
}

test('handler serves the coverage payload with shared cache headers and edge cache', async () => {
  await withFakeCache(async () => {
    const env = { LESSON_DATA: LESSONS, UNSOLVED_DATA: SIGNALS };
    const first = await handleLessonCoverage(env);
    assert.equal(first.status, 200);
    assert.match(first.headers.get('cache-control') || '', /public, max-age=60, s-maxage=600/);
    const firstBody = await first.json();

    // A different env on the same URL is served from the edge entry: the second response does
    // not recompute, which is the point of the shared cache.
    const second = await handleLessonCoverage({
      LESSON_DATA: LESSONS.slice(0, 1),
      UNSOLVED_DATA: SIGNALS,
    });
    assert.equal(second.status, 200);
    const secondBody = await second.json();
    assert.equal(secondBody.metrics.totalLessons, firstBody.metrics.totalLessons);
  });
});

test('handler caches the computed coverage in the durable store instead of rereading KV', async () => {
  const kv = createFakeKV({
    'unsolved:family:python-env': JSON.stringify({
      days: { [new Date().toISOString().slice(0, 10)]: { reasons: { no_match: 2 } } },
    }),
  });
  const env = { LESSON_DATA: LESSONS, MISAKANET_KV: kv };
  const first = await handleLessonCoverage(env);
  assert.equal(first.status, 200);
  const listsAfterFirst = kv.state.lists;
  assert.equal(listsAfterFirst, 1);

  const second = await handleLessonCoverage(env);
  assert.equal(second.status, 200);
  assert.equal(kv.state.lists, listsAfterFirst,
    'the cached entry should answer before buildUnsolvedMap lists KV again');
  const body = await second.json();
  assert.equal(body.families.find((f) => f.taskFamily === 'python-env').unsolved30d, 2);
});

test('buildUnsolvedMap reads families concurrently', async () => {
  const kv = createFakeKV();
  await buildUnsolvedMap({ MISAKANET_KV: kv });
  assert.ok(kv.state.maxConcurrentGets > 1,
    'family reads are still serial — a cold miss pays one round trip per family');
});
