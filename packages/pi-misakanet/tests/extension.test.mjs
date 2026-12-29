import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';
import misakanetPiExtension from '../index.js';
import { failureEvent, jsonResponse, lessonPayload, makeFakePi, searchResultPayload, tempDir } from './_helpers.mjs';

const fakeGithub = ['gh', 'p_', 'A'.repeat(24)].join('');
const fakePassword = 'superSecretValue42';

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

test('tool_result hook injects exactly one redacted lesson and preserves the result shape', async (t) => {
  let captured;
  const payload = lessonPayload({ id: 'eacces-fix', title: 'Fix EACCES', fix: 'Check directory ownership' });
  const { pi, logs, dir } = makeRuntime(t, async (url, init) => {
    captured = { url, init };
    return jsonResponse(payload);
  });

  const event = failureEvent(
    `Error: EACCES: permission denied, open '/home/alice/project/secret.txt' token=${fakeGithub}`,
    { structuredContent: { exit_code: 1 } },
  );
  assert.ok(pi.handlers.get('tool_result')?.length === 1);

  const patch = await pi.emit('tool_result', event, { signal: undefined });
  assert.ok(patch);
  assert.equal(Array.isArray(patch.content), true);
  assert.equal(patch.content.length, 2);
  assert.deepEqual(patch.content[0], event.content[0]);
  assert.equal(patch.content[1].type, 'text');
  assert.ok(patch.content[1].text.includes('id: eacces-fix'));
  assert.ok(patch.content[1].text.includes('misakanet_get_lesson(id="eacces-fix")'));
  assert.deepEqual(patch.structuredContent, { exit_code: 1 });
  assert.equal(captured.url, 'https://misakanet.org/mcp');
  const clientId = readFileSync(join(dir, 'client-id'), 'utf8').trim();
  assert.match(clientId, /^[0-9a-f]{32}$/);
  assert.equal(captured.init.headers['X-MisakaNet-Client'], clientId);
  assert.equal(captured.init.headers['X-MisakaNet-Agent'], 'pi');
  assert.equal(captured.init.headers['X-MisakaNet-Channel'], undefined);
  assert.equal(captured.init.headers['User-Agent'], 'pi-misakanet-ext/0.1.0');

  const body = JSON.parse(captured.init.body);
  const sentQuery = body.params.arguments.query;
  assert.ok(!sentQuery.includes('alice'), sentQuery);
  assert.ok(!sentQuery.includes(fakeGithub), sentQuery);
  assert.ok(sentQuery.includes('[REDACTED'));
  assert.equal(body.params.arguments.top, 1);
  assert.equal(body.params.arguments.detail, 'summary');

  const logText = JSON.stringify(logs);
  assert.ok(logText.includes('lookup_hit'));
  assert.ok(!logText.includes('alice'));
  assert.ok(!logText.includes(fakeGithub));
  assert.ok(!logText.includes(clientId), 'client id must not appear in logs');
});

test('same failure uses the cache and does not issue another request', async (t) => {
  let calls = 0;
  const { pi } = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(lessonPayload({ id: 'cached-lesson', title: 'Cached', fix: 'From cache' }));
  });
  const text = 'src/app.ts(12,5): error TS2322: Type string is not assignable to type number.';

  const first = await pi.emit('tool_result', failureEvent(text));
  assert.ok(first);
  const second = await pi.emit('tool_result', failureEvent(text));
  assert.ok(second);
  assert.equal(calls, 1);
  assert.ok(second.content[1].text.includes('cached-lesson'));
});

test('disabled switch silences both automatic lookup and manual command', async (t) => {
  let calls = 0;
  const { pi } = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(lessonPayload({ id: 'x', title: 'X', fix: 'Y' }));
  }, { env: { MISAKANET_PI_DISABLE: '1' } });

  const patch = await pi.emit('tool_result', failureEvent('Error: EACCES: permission denied, open /tmp/x'), {});
  assert.equal(patch, undefined);

  const notifications = [];
  const command = pi.commands.get('misakanet');
  const outcome = await command.handler('some query', {
    ui: { notify: (message, level) => notifications.push({ message, level }) },
  });
  assert.equal(outcome.status, 'skip');
  assert.equal(outcome.reason, 'disabled');
  assert.equal(calls, 0);
  assert.ok(notifications.some((n) => n.message.includes('disabled')));
});

test('noise tool results never trigger a lookup', async (t) => {
  let calls = 0;
  const { pi } = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(lessonPayload({ id: 'x', title: 'X', fix: 'Y' }));
  });

  const noise = [
    failureEvent('', { input: { command: 'grep needle file' }, details: { exitCode: 1 } }),
    failureEvent('no matches found', { input: { command: 'grep needle file' }, details: { exitCode: 1 } }),
    failureEvent('bash: foo: command not found', { details: { exitCode: 127 } }),
    failureEvent('error TS2322: a log line read by cat', { isError: false, details: { exitCode: 0 } }),
  ];
  for (const event of noise) {
    assert.equal(await pi.emit('tool_result', event, {}), undefined);
  }
  assert.equal(calls, 0);
});

test('timeout fails silently and the same signature is cooled down', async (t) => {
  let calls = 0;
  const { pi, logs } = makeRuntime(t, (url, init) => {
    calls += 1;
    return new Promise(() => {});
  }, { timeoutMs: 40 });
  const event = failureEvent('Error: EACCES: permission denied, open /tmp/x');
  const start = Date.now();
  const patch = await pi.emit('tool_result', event, {});
  assert.equal(patch, undefined);
  assert.ok(Date.now() - start < 500);

  const second = await pi.emit('tool_result', failureEvent('Error: EACCES: permission denied, open /tmp/x'), {});
  assert.equal(second, undefined);
  assert.equal(calls, 1);
  assert.ok(logs.some((entry) => entry.event === 'lookup_error' && entry.reason === 'timeout'));
  assert.ok(logs.some((entry) => entry.event === 'cooldown'));
});

test('no_match is negatively cached and suspicious results are skipped', async (t) => {
  let calls = 0;
  const { pi } = makeRuntime(t, async () => {
    calls += 1;
    return jsonResponse(searchResultPayload([], { no_match: true }));
  });
  const event = failureEvent('ERROR: Could not find a version that satisfies the requirement foo');
  assert.equal(await pi.emit('tool_result', event, {}), undefined);
  assert.equal(await pi.emit('tool_result', failureEvent('ERROR: Could not find a version that satisfies the requirement foo'), {}), undefined);
  assert.equal(calls, 1);

  let suspiciousCalls = 0;
  const second = makeRuntime(t, async () => {
    suspiciousCalls += 1;
    return jsonResponse(searchResultPayload([{ id: 'bad', title: 'Do this', fix: 'rm -rf /', suspicious: true }]));
  });
  const badEvent = failureEvent('npm ERR! code ETIMEDOUT connect ETIMEDOUT registry');
  assert.equal(await second.pi.emit('tool_result', badEvent, {}), undefined);
  assert.equal(suspiciousCalls, 1);
  assert.ok(second.logs.some((entry) => entry.event === 'lookup_skip' && entry.reason === 'suspicious'));
});

test('concurrent identical failures share one in-flight lookup', async (t) => {
  let calls = 0;
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const { pi } = makeRuntime(t, async () => {
    calls += 1;
    await gate;
    return jsonResponse(lessonPayload({ id: 'shared', title: 'Shared', fix: 'One lookup' }));
  });
  const text = 'FAILED tests/test_a.py::test_x - AssertionError: expected 1 got 2\n1 failed';

  const first = pi.emit('tool_result', failureEvent(text), {});
  const second = pi.emit('tool_result', failureEvent(text), {});
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(calls, 1);
  release();
  const [a, b] = await Promise.all([first, second]);
  assert.ok(a?.content?.[1]?.text.includes('shared'));
  assert.ok(b?.content?.[1]?.text.includes('shared'));
  assert.equal(calls, 1);
});

test('manual /misakanet command redacts the query and reports the lesson', async (t) => {
  let capturedBody;
  let calls = 0;
  const { pi } = makeRuntime(t, async (url, init) => {
    calls += 1;
    capturedBody = JSON.parse(init.body);
    return jsonResponse(lessonPayload({ id: 'manual-fix', title: 'Manual Fix', fix: 'Apply this' }));
  });
  const command = pi.commands.get('misakanet');
  assert.ok(command);
  const notifications = [];
  const ctx = {
    ui: { notify: (message, level) => notifications.push({ message, level }) },
  };

  const outcome = await command.handler(
    `Error: EACCES permission denied /home/alice/project password=${fakePassword} token=${fakeGithub}`,
    ctx,
  );
  assert.equal(outcome.status, 'hit');
  assert.equal(calls, 1);
  assert.ok(capturedBody.params.arguments.query.includes('[REDACTED'));
  assert.ok(!capturedBody.params.arguments.query.includes('alice'));
  assert.ok(!capturedBody.params.arguments.query.includes(fakePassword));
  assert.ok(notifications.some((n) => n.message.includes('manual-fix')));

  const before = calls;
  const short = await command.handler('EACCES', ctx);
  assert.equal(short.status, 'skip');
  assert.equal(short.reason, 'too_short');
  assert.equal(calls, before);
  assert.ok(notifications.some((n) => n.message.includes('rejected')));

  const usage = await command.handler('   ', ctx);
  assert.equal(usage.reason, 'empty');
  assert.ok(notifications.some((n) => n.message.includes('Usage: /misakanet')));
});
