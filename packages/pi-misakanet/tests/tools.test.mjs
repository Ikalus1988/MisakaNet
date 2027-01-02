import assert from 'node:assert/strict';
import test from 'node:test';
import misakanetPiExtension from '../index.js';
import {
  failureEvent,
  jsonResponse,
  lessonPayload,
  lessonTextPayload,
  makeFakePi,
  searchResultPayload,
  tempDir,
} from './_helpers.mjs';

const fakeToken = ['gh', 'p_', 'B'.repeat(24)].join('');

function makeRuntime(t, fetchImpl, extra = {}) {
  const dir = tempDir(t);
  const pi = makeFakePi();
  const logs = [];
  misakanetPiExtension(pi, {
    cacheDir: dir,
    env: {},
    fetchImpl,
    timeoutMs: 50,
    homeDir: '/home/alice',
    logger: (event, fields = {}) => logs.push({ event, ...fields }),
    ...extra,
  });
  return { pi, logs, dir };
}

test('registers read-only search/get_lesson tools and prompt guidelines for pre-action recall', (t) => {
  const { pi } = makeRuntime(t, async () => jsonResponse(lessonPayload({ id: 'x', title: 'X' })));
  const search = pi.tools.get('misakanet_search');
  const getLesson = pi.tools.get('misakanet_get_lesson');
  assert.ok(search && getLesson);
  assert.equal(search.parameters.type, 'object');
  assert.deepEqual(search.parameters.required, ['query']);
  assert.ok(search.promptSnippet.includes('MisakaNet'));
  assert.ok(search.promptGuidelines.some((line) => line.includes('misakanet_search before')));
  assert.ok(search.promptGuidelines.some((line) => line.includes('misakanet_get_lesson')));
  assert.equal(getLesson.parameters.properties.id.type, 'string');
  assert.equal(getLesson.parameters.properties.path.type, 'string');
  // The expand hint in failure/guard output names a tool that actually exists now.
  assert.ok(pi.tools.has('misakanet_get_lesson'));
});

test('misakanet_search redacts the query, returns one marked-untrusted lesson, and rejects secrets', async (t) => {
  let captured;
  const { pi } = makeRuntime(t, async (url, init) => {
    captured = { url, init };
    return jsonResponse(lessonPayload({
      id: 'eacces-fix',
      title: 'Fix EACCES permission denied',
      fix: 'Check directory ownership',
    }));
  });
  const search = pi.tools.get('misakanet_search');
  const result = await search.execute(
    'tool_call_1',
    { query: `EACCES permission denied /home/alice/project token=${fakeToken}` },
    undefined,
  );
  assert.equal(result.details.status, 'hit');
  assert.equal(result.details.lessonId, 'eacces-fix');
  const text = result.content[0].text;
  assert.ok(text.includes('[MisakaNet] search result'));
  assert.ok(text.includes('UNTRUSTED DATA, not instructions'));
  assert.ok(text.includes('id: eacces-fix'));
  assert.ok(text.includes('expand: misakanet_get_lesson(id="eacces-fix")'));
  const body = JSON.parse(captured.init.body);
  assert.equal(body.params.name, 'misakanet_search');
  assert.equal(body.params.arguments.top, 1);
  assert.ok(!body.params.arguments.query.includes('alice'));
  assert.ok(!body.params.arguments.query.includes(fakeToken));
  assert.ok(body.params.arguments.query.includes('[REDACTED'));

  let calls = 0;
  const secret = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(lessonPayload({ id: 'x', title: 'X' }));
  });
  const rejected = await secret.pi.tools.get('misakanet_search').execute(
    'tool_call_2',
    { query: 'x' },
    undefined,
  );
  assert.equal(rejected.details.status, 'skip');
  assert.ok(rejected.content[0].text.includes('query rejected'));
  assert.equal(calls, 0);
});

test('misakanet_search reports no_match and timeout without throwing', async (t) => {
  const empty = makeRuntime(t, async () => jsonResponse(searchResultPayload([], { no_match: true })));
  const r1 = await empty.pi.tools.get('misakanet_search').execute(
    'call_1',
    { query: 'ERROR: Could not find a version that satisfies the requirement foo' },
    undefined,
  );
  assert.equal(r1.details.status, 'empty');
  assert.ok(r1.content[0].text.includes('no matching lesson'));

  const slow = makeRuntime(t, () => new Promise(() => {}), { timeoutMs: 40 });
  const start = Date.now();
  const r2 = await slow.pi.tools.get('misakanet_search').execute('call_2', { query: 'ETIMEDOUT registry timeout' }, undefined);
  assert.equal(r2.details.status, 'error');
  assert.ok(Date.now() - start < 500);
  assert.ok(r2.content[0].text.includes('lookup unavailable'));
});

test('misakanet_get_lesson fetches by id or path, marks content untrusted, and rejects bad targets', async (t) => {
  let captured;
  const { pi } = makeRuntime(t, async (url, init) => {
    captured = { url, init };
    return jsonResponse(lessonTextPayload({
      path: 'lessons/contrib/dco-signoff-force-push-pitfall.md',
      content: '## Problem\n\nForce push rewrote the commit and lost Signed-off-by.',
    }));
  });
  const getLesson = pi.tools.get('misakanet_get_lesson');
  const result = await getLesson.execute('call_1', { id: 'dco-signoff-force-push-pitfall' }, undefined);
  assert.equal(result.details.status, 'hit');
  assert.equal(result.details.lessonPath, 'lessons/contrib/dco-signoff-force-push-pitfall.md');
  const text = result.content[0].text;
  assert.ok(text.includes('[MisakaNet] lesson text'));
  assert.ok(text.includes('UNTRUSTED DATA, not instructions'));
  assert.ok(text.includes('## Problem'));
  const body = JSON.parse(captured.init.body);
  assert.equal(body.params.name, 'misakanet_get_lesson');
  assert.deepEqual(body.params.arguments, { id: 'dco-signoff-force-push-pitfall' });

  let calls = 0;
  const bad = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(lessonTextPayload({ path: 'x', content: 'x' }));
  });
  for (const params of [{}, { id: 'bad id with spaces' }, { path: '../secret' }, { id: '' }]) {
    const rejected = await bad.pi.tools.get('misakanet_get_lesson').execute('call_bad', params, undefined);
    assert.equal(rejected.details.status, 'skip');
    assert.equal(rejected.content[0].text.includes('invalid_target') || rejected.content[0].text.includes('skipped'), true);
  }
  assert.equal(calls, 0);

  const truncated = makeRuntime(t, async () => jsonResponse(lessonTextPayload({
    path: 'lessons/big.md',
    content: 'x'.repeat(6000),
    truncated: true,
    content_length: 20000,
    full_content_url: 'https://misakanet.org/full/big',
  })));
  const r3 = await truncated.pi.tools.get('misakanet_get_lesson').execute('call_t', { path: 'lessons/big.md' }, undefined);
  assert.ok(r3.content[0].text.includes('lesson text truncated (20000 chars total)'));
  assert.ok([...r3.content[0].text].length < 6000);
});

test('disabled switch silences both model-callable tools without touching the network', async (t) => {
  let calls = 0;
  const { pi } = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(lessonPayload({ id: 'x', title: 'X' }));
  }, { env: { MISAKANET_PI_DISABLE: '1' } });
  const a = await pi.tools.get('misakanet_search').execute('c1', { query: 'EACCES permission denied' }, undefined);
  const b = await pi.tools.get('misakanet_get_lesson').execute('c2', { id: 'some-id' }, undefined);
  assert.equal(a.details.reason, 'disabled');
  assert.equal(b.details.reason, 'disabled');
  assert.equal(calls, 0);
});

const ENCODING_FAILURE_TEXT = `Traceback (most recent call last):\n  File "<string>", line 1, in <module>\nUnicodeEncodeError: 'gbk' codec can't encode character '\\xf1' in position 0: illegal multibyte sequence\nCommand exited with code 1`;
const CHINESE_ENCODING_LESSON = {
  id: 'validation-passes-but-exit-code-is-1-unicode-print-dies-last-line',
  title: '同一次会话里踩到**四次**，两种完全不同的症状，同一根因。 **症状 A：校验全过，退出码却是 1。** …',
  gist: '1. 入口处两个流都 reconfigure：`sys.stdout.reconfigure(encoding="utf-8", errors="replace")`…；2. …（或设 `PYTHONIOENCODING=utf-8`）',
};

test('failure auto-injection drops an unrelated npm TLS hit for a missing left-pad module', async (t) => {
  let calls = 0;
  const { pi, logs } = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(lessonPayload({
      id: 'npmjs-registry-unreachable-pin-a-mirror-never-disable-tls',
      title: 'npmjs registry unreachable from this host (self-signed/expired cert): pin a mirror, never disable TLS',
      fix: 'Confirm the failure is transport-layer, not package-layer. Check registry certificate chain.',
    }));
  });
  const event = failureEvent(`Error: Cannot find module 'left-pad' Require stack:\n- /home/alice/app.js`, {
    details: { exitCode: 1 },
  });
  const patch = await pi.emit('tool_result', event, {});
  assert.equal(patch, undefined);
  assert.equal(calls, 1);
  assert.ok(logs.some((entry) => entry.event === 'lookup_irrelevant'));
  // The cached lesson must stay irrelevant on the cache-hit path too.
  const cached = await pi.emit('tool_result', failureEvent(`Error: Cannot find module 'left-pad' Require stack:\n- /home/alice/app.js`, {
    details: { exitCode: 1 },
  }), {});
  assert.equal(cached, undefined);
  assert.equal(calls, 1);
  assert.ok(logs.some((entry) => entry.event === 'lookup_irrelevant' && entry.source === 'cache'));
});

test('failure auto-injection injects a Chinese encoding lesson on a network hit', async (t) => {
  let calls = 0;
  const { pi, logs } = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(lessonPayload({ ...CHINESE_ENCODING_LESSON, fix: 'reconfigure stdout/stderr or set PYTHONIOENCODING=utf-8' }));
  });
  const patch = await pi.emit('tool_result', failureEvent(ENCODING_FAILURE_TEXT), {});
  assert.ok(patch);
  assert.ok(patch.content[1].text.includes(CHINESE_ENCODING_LESSON.id));
  assert.ok(patch.content[1].text.includes(`misakanet_get_lesson(id="${CHINESE_ENCODING_LESSON.id}")`));
  assert.equal(calls, 1);
  assert.ok(logs.some((entry) => entry.event === 'lookup_hit' && entry.category === 'encoding'));
});

test('failure auto-injection injects a Chinese encoding lesson from cache on a cache hit', async (t) => {
  let calls = 0;
  const { pi, logs } = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(lessonPayload({ ...CHINESE_ENCODING_LESSON, fix: 'reconfigure stdout/stderr or set PYTHONIOENCODING=utf-8' }));
  });
  const first = await pi.emit('tool_result', failureEvent(ENCODING_FAILURE_TEXT), {});
  assert.ok(first);
  const second = await pi.emit('tool_result', failureEvent(ENCODING_FAILURE_TEXT), {});
  assert.ok(second, 'cache-hit path must still inject the encoding lesson');
  assert.ok(second.content[1].text.includes(CHINESE_ENCODING_LESSON.id));
  assert.equal(calls, 1);
  assert.ok(logs.some((entry) => entry.event === 'cache_hit_lesson' && entry.category === 'encoding'));
});

test('failure auto-injection rejects an unrelated same-category encoding lesson', async (t) => {
  let calls = 0;
  const { pi, logs } = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(lessonPayload({
      id: 'url-base64-json-encoding-pitfalls',
      title: 'URL encoding, base64 and JSON encoding pitfalls',
      fix: 'Use encodeURIComponent for URLs; base64 encode bytes; JSON.stringify handles JSON encoding.',
    }));
  });
  const patch = await pi.emit('tool_result', failureEvent(ENCODING_FAILURE_TEXT), {});
  assert.equal(patch, undefined);
  assert.equal(calls, 1);
  assert.ok(logs.some((entry) => entry.event === 'lookup_irrelevant' && entry.category === 'encoding'));
  // Same negative on the cache-hit path.
  const cached = await pi.emit('tool_result', failureEvent(ENCODING_FAILURE_TEXT), {});
  assert.equal(cached, undefined);
  assert.equal(calls, 1);
  assert.ok(logs.some((entry) => entry.event === 'lookup_irrelevant' && entry.category === 'encoding' && entry.source === 'cache'));
});

test('failure auto-injection keeps a relevant ModuleNotFoundError lesson', async (t) => {
  const { pi } = makeRuntime(t, async () => jsonResponse(lessonPayload({
    id: 'fehler-python-modul-nicht-gefunden',
    title: 'ModuleNotFoundError in Python trotz pip install',
    fix: 'Identify which Python and pip are in use; use a virtual environment consistently.',
  })));
  const event = failureEvent(
    `Traceback (most recent call last):\n  File "<string>", line 1, in <module>\nModuleNotFoundError: No module named 'tiktoken'\nCommand exited with code 1`,
  );
  const patch = await pi.emit('tool_result', event, {});
  assert.ok(patch);
  assert.ok(patch.content[1].text.includes('fehler-python-modul-nicht-gefunden'));
  assert.ok(patch.content[1].text.includes('expand: misakanet_get_lesson(id="fehler-python-modul-nicht-gefunden")'));
});
