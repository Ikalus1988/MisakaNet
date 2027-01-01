// `misakanet_get_lesson` when D1 is unavailable must say so — never fall back to the deleted Git
// `lessons/` tree and call a service outage `lesson_not_found` (OCR P1-5, fixed 2027-01-02).
//
// Before: on a D1 quota refusal the worker asked GitHub contents for six retired `lessons/` paths
// (all 404 after Stage 5) and answered `lesson_not_found`. That told callers a lesson that may
// exist does not, and burned six authenticated GitHub requests per call during an outage.
//
// Run: node --test workers/get-lesson-fallback.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { fetchLessonContent } from './register-proxy-sw.js';

const QUOTA = new Error(
  "D1_ERROR: Your account has exceeded D1's free tier daily row read limit. Upgrade to a paid plan or "
  + 'wait until tomorrow (midnight UTC) to continue.',
);

const refusingD1 = () => {
  const refused = async () => { throw QUOTA; };
  const stmt = { bind() { return stmt; }, all: refused, run: refused, first: refused, raw: refused };
  return { prepare() { return stmt; }, exec: refused, batch: refused };
};

const servingD1 = (rows) => ({
  prepare() {
    const stmt = {
      bind() { return stmt; },
      async all() { return { results: rows }; },
    };
    return stmt;
  },
});

test('a D1 quota refusal is service_unavailable, not lesson_not_found', async () => {
  const originalFetch = globalThis.fetch;
  let fetched = 0;
  globalThis.fetch = async () => { fetched += 1; return new Response('{}', { status: 404 }); };
  try {
    await assert.rejects(
      () => fetchLessonContent({ MISAKANET_D1: refusingD1(), REGISTER_TOKEN: 'tok' }, null, 'demo'),
      (error) => {
        assert.equal(error.code, 'service_unavailable');
        assert.doesNotMatch(String(error.message), /D1_ERROR|daily row read/);
        return true;
      });
    assert.equal(fetched, 0, 'must not fall back to the retired Git lessons tree');
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('D1 down for a path is service_unavailable too, and touches no GitHub path', async () => {
  const originalFetch = globalThis.fetch;
  let fetched = 0;
  globalThis.fetch = async () => { fetched += 1; return new Response('{}', { status: 404 }); };
  try {
    await assert.rejects(
      () => fetchLessonContent(
        { MISAKANET_D1: refusingD1(), REGISTER_TOKEN: 'tok' },
        'lessons/core/demo.md', null),
      (error) => error.code === 'service_unavailable');
    assert.equal(fetched, 0);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('a D1 miss with the store healthy is lesson_not_found, not service_unavailable', async () => {
  await assert.rejects(
    () => fetchLessonContent({ MISAKANET_D1: servingD1([]), REGISTER_TOKEN: 'tok' }, null, 'demo'),
    (error) => error.code === 'lesson_not_found');
});

test('the 5,000-character cap is reported, not silent', async () => {
  const body = '---\ntitle: x\n---\n' + 'line\n'.repeat(1200);
  const lesson = await fetchLessonContent(
    {
      MISAKANET_D1: servingD1([{ path: 'lessons/core/long.md', content_md: body, frontmatter: '' }]),
    },
    null, 'long');
  assert.equal(lesson.content.length, 5000, 'the returned body is the cap');
  assert.ok(lesson.content_length > 5000, 'the full length travels with it');
});

test('without a D1 binding the failure is a reason, not a quota leak', async () => {
  await assert.rejects(
    () => fetchLessonContent({}, null, 'demo'),
    (error) => {
      assert.equal(error.code, 'service_unavailable');
      assert.doesNotMatch(String(error.message), /D1_ERROR|daily row read|binding/i);
      return true;
    });
});
