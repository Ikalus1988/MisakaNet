// `misakanet_get_lesson` when D1 cannot answer (Stage 5: D1 is the only serving source).
//
// History: after a 2026-10-17 D1 quota refusal the tool answered `internal_error`, so the fix was to
// fall through to the same file on GitHub `main`. Stage 5 deleted the Git `lessons/` tree, which made
// that fallback six 404s followed by `lesson_not_found` — a service fault reported as "no such lesson
// (do not retry)", plus up to six billed GitHub contents requests per call.
//
// Current contract:
//   * D1 bound + D1 read throws (quota/outage) -> typed `service_unavailable`, no GitHub request;
//   * D1 bound + D1 answers with no row          -> `lesson_not_found` (truthful), no GitHub request;
//   * D1 bound + row                              -> the lesson, cap still reported not silent;
//   * no D1 binding                               -> legacy GitHub path still reads a public file.
//
// Run: node --test workers/get-lesson-fallback.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import worker, { fetchLessonContent } from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';

const TOKEN = testToken('get-lesson');

const QUOTA = new Error(
  "D1_ERROR: Your account has exceeded D1's free tier daily row read limit. Upgrade to a paid plan or "
  + 'wait until tomorrow (midnight UTC) to continue.',
);

const refusingD1 = () => {
  const refused = async () => { throw QUOTA; };
  const stmt = { bind() { return stmt; }, all: refused, run: refused, first: refused, raw: refused };
  return { prepare() { return stmt; }, exec: refused, batch: refused };
};

const rowsD1 = (rows) => {
  const stmt = { bind() { return stmt; }, all: async () => ({ results: rows }) };
  return { prepare() { return stmt; }, exec: async () => {}, batch: async () => {} };
};

const bodyOf = (n) => '---\ntitle: x\n---\n' + 'line\n'.repeat(n);

function withGitHubFile(path, content, fn) {
  const calls = [];
  const real = globalThis.fetch;
  globalThis.fetch = async (url) => {
    calls.push(String(url));
    if (String(url).includes(encodeURIComponent(path)) || String(url).includes(path)) {
      return new Response(JSON.stringify({
        content: Buffer.from(content).toString('base64'), encoding: 'base64',
      }), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }
    return new Response('{}', { status: 404, headers: { 'Content-Type': 'application/json' } });
  };
  return Promise.resolve().then(fn).finally(() => { globalThis.fetch = real; }).then((out) => ({ out, calls }));
}

const githubCounter = (fn) => {
  const calls = [];
  const real = globalThis.fetch;
  globalThis.fetch = async (url) => {
    calls.push(String(url));
    return new Response('{}', { status: 404, headers: { 'Content-Type': 'application/json' } });
  };
  return Promise.resolve().then(fn).finally(() => { globalThis.fetch = real; }).then((out) => ({ out, calls }));
};

function mcpGetLesson(args, env) {
  return worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      'CF-Connecting-IP': '203.0.113.91',
      Authorization: `Bearer ${TOKEN}`,
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_get_lesson', arguments: args },
    }),
  }), env);
}

test('a D1 quota refusal is service_unavailable, not a missing lesson and not a GitHub round-trip', async () => {
  const { calls } = await githubCounter(() => assert.rejects(
    () => fetchLessonContent({ MISAKANET_D1: refusingD1(), REGISTER_TOKEN: TOKEN }, null, 'demo'),
    (error) => {
      assert.equal(error.code, 'service_unavailable');
      assert.doesNotMatch(error.message, /D1_ERROR|daily row read/i, 'no quota internals leak');
      return true;
    },
  ));
  assert.deepEqual(calls, [], `the deleted Git lessons/ tree must not be queried: ${calls}`);
});

test('MCP get_lesson answers code=service_unavailable when D1 is down (not lesson_not_found)', async () => {
  const env = { MCP_TOKEN: TOKEN, REGISTER_TOKEN: TOKEN, MISAKANET_D1: refusingD1() };
  const { out: payload, calls } = await githubCounter(async () => {
    const body = await (await mcpGetLesson({ id: 'demo' }, env)).json();
    return JSON.parse(body.result.content[0].text);
  });
  assert.equal(payload.code, 'service_unavailable', JSON.stringify(payload));
  assert.match(payload.error, /temporarily unavailable/i);
  assert.equal(calls.length, 0, `GitHub contents was called: ${calls}`);
});

test('D1 answering with no row is lesson_not_found and makes zero GitHub requests', async () => {
  const env = { MISAKANET_D1: rowsD1([]), REGISTER_TOKEN: TOKEN };
  const { out, calls } = await githubCounter(() => assert.rejects(
    () => fetchLessonContent(env, null, 'no-such-lesson'),
    (error) => error.code === 'lesson_not_found',
  ));
  void out;
  assert.deepEqual(calls, [], `GitHub contents was called: ${calls}`);

  const payload = await githubCounter(async () => {
    const body = await (await mcpGetLesson({ path: 'lessons/core/no-such-lesson.md' }, { MCP_TOKEN: TOKEN, ...env })).json();
    return JSON.parse(body.result.content[0].text);
  });
  assert.equal(payload.out.code, 'lesson_not_found', JSON.stringify(payload.out));
  assert.deepEqual(payload.calls, []);
});

test('an invalid reference is still invalid_lesson_path when D1 is bound', async () => {
  const env = { MISAKANET_D1: rowsD1([]), REGISTER_TOKEN: TOKEN };
  for (const [path, id] of [['docs/CI.md', undefined], [undefined, '../../data/lessons'], [undefined, undefined]]) {
    await assert.rejects(
      () => fetchLessonContent(env, path, id),
      (error) => error.code === 'invalid_lesson_path',
    );
  }
});

test('a D1 row still serves the body and the 5,000-character cap is reported, not silent', async () => {
  const row = {
    path: 'lessons/core/long.md',
    content_md: bodyOf(1200),
    frontmatter: 'title: long',
  };
  const lesson = await fetchLessonContent({ MISAKANET_D1: rowsD1([row]) }, null, 'long');
  assert.equal(lesson.path, 'lessons/core/long.md');
  assert.equal(lesson.content.length, 5000, 'the returned body is the cap');
  assert.ok(lesson.content_length > 5000, 'the full length travels with it');
});

test('without a D1 binding the legacy GitHub path still reads the public file', () =>
  withGitHubFile('lessons/core/demo.md', bodyOf(3), async () => {
    const lesson = await fetchLessonContent({ REGISTER_TOKEN: TOKEN }, null, 'demo');
    assert.equal(lesson.path, 'lessons/core/demo.md');
    assert.match(lesson.content, /^---/);
  }));

test('without a D1 binding and without a GitHub token the failure still leaks no D1 internals', async () => {
  await assert.rejects(
    () => fetchLessonContent({ MISAKANET_D1: null }, null, 'demo'),
    (error) => !/D1_ERROR|daily row read/i.test(String(error.message)),
  );
});
