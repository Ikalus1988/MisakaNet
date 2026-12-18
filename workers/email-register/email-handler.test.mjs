import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { registerHooks } from 'node:module';
import test from 'node:test';

// `cloudflare:email` and JSON import attributes are Cloudflare/Node runtime differences. Stub only
// the transport class and load the protocol JSON as a plain JS module so the real worker module
// (src/index.js) can be exercised offline with node --test, without npm dependencies.
const protocolJson = await readFile(new URL('../../misaka-protocol.json', import.meta.url), 'utf8');
const emailShim = 'data:text/javascript,' + encodeURIComponent(`
  export class EmailMessage {
    constructor(from, to, raw) {
      this.from = from;
      this.to = to;
      this.raw = raw;
    }
  }
`);
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === 'cloudflare:email') {
      return { url: emailShim, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url.endsWith('/misaka-protocol.json')) {
      return { format: 'module', source: `export default ${protocolJson};`, shortCircuit: true };
    }
    return nextLoad(url, context);
  },
});

const { default: worker, isValidEmail, renderPage } = await import('./src/index.js');

class FakeKV {
  constructor(initial = {}) {
    this.store = new Map(Object.entries(initial));
    this.puts = [];
  }

  async get(key) {
    return this.store.has(key) ? this.store.get(key) : null;
  }

  async put(key, value, options) {
    const stored = String(value);
    this.store.set(key, stored);
    this.puts.push({ key, value: stored, options });
  }
}

function makeEnv({ kv = new FakeKV(), env = {} } = {}) {
  return {
    kv,
    env: {
      MISAKANET_KV: kv,
      ...env,
    },
  };
}

function makeMessage({
  from,
  to = 'bot@misakanet.org',
  subject = 'Hello',
  messageId = `<${crypto.randomUUID()}@example.com>`,
  raw = 'Please register my agent',
} = {}) {
  const headers = new Map([
    ['subject', subject],
    ['message-id', messageId],
  ]);
  return {
    from,
    to,
    headers: { get: (name) => headers.get(String(name).toLowerCase()) ?? null },
    raw,
    replies: [],
    forwards: [],
    async reply(reply) {
      this.replies.push(reply);
    },
    async forward(address, replyHeaders) {
      this.forwards.push({ address, replyHeaders });
    },
  };
}

function formRequest(fields, headers = {}) {
  const form = new FormData();
  for (const [key, value] of Object.entries(fields)) form.set(key, value);
  return new Request('https://misakanet.org/register', {
    method: 'POST',
    headers,
    body: form,
  });
}

function storedIntakes(kv) {
  return [...kv.store.entries()]
    .filter(([key]) => key.startsWith('email-intake:') && !key.startsWith('email-intake-seen:'))
    .map(([, value]) => JSON.parse(value));
}

test('web registration does not poison the email intake rate limit', async () => {
  const { env, kv } = makeEnv();
  const webResponse = await worker.fetch(
    formRequest({ email: 'alice@example.com', name: 'alice' }, { 'CF-Connecting-IP': '203.0.113.1' }),
    env,
  );
  assert.equal(webResponse.status, 200);
  assert.match(kv.store.get('rate:web-email:alice@example.com'), /^\d{13,}$/);
  assert.equal(kv.store.get('rate:email:alice@example.com'), undefined);

  const message = makeMessage({ from: 'alice@example.com' });
  await worker.email(message, env, {});

  assert.equal(message.replies.length, 1, 'email intake must still run after web registration');
  assert.equal(storedIntakes(kv).length, 1);
  assert.equal(kv.store.get('rate:email-intake:alice@example.com'), '1');
  assert.match(
    kv.store.get('rate:web-email:alice@example.com'),
    /^\d{13,}$/,
    'email intake must not overwrite the web timestamp with a small counter',
  );
});

test('email intake does not disable the web 24h registration limit', async () => {
  const { env, kv } = makeEnv();
  const message = makeMessage({ from: 'alice@example.com' });
  await worker.email(message, env, {});
  assert.equal(message.replies.length, 1);
  assert.equal(kv.store.get('rate:email-intake:alice@example.com'), '1');

  const first = await worker.fetch(
    formRequest({ email: 'alice@example.com', name: 'alice' }, { 'CF-Connecting-IP': '203.0.113.2' }),
    env,
  );
  assert.equal(first.status, 200);
  assert.match(kv.store.get('rate:web-email:alice@example.com'), /^\d{13,}$/);
  assert.equal(kv.store.get('rate:email-intake:alice@example.com'), '1');

  const second = await worker.fetch(
    formRequest({ email: 'alice@example.com', name: 'alice' }, { 'CF-Connecting-IP': '203.0.113.3' }),
    env,
  );
  assert.equal(second.status, 429);
  assert.match(await second.text(), /already registered recently/);
});

test('legacy shared rate key is interpreted by value shape, not blindly', async () => {
  // A legacy web timestamp must not look like an email count >= 5.
  {
    const kv = new FakeKV({ 'rate:email:alice@example.com': '1766000000000' });
    const { env } = makeEnv({ kv });
    const message = makeMessage({ from: 'alice@example.com' });
    await worker.email(message, env, {});
    assert.equal(message.replies.length, 1);
    assert.equal(kv.store.get('rate:email-intake:alice@example.com'), '1');
    assert.equal(kv.store.get('rate:email:alice@example.com'), '1766000000000');
  }

  // A legacy email count must not look like a recent millisecond timestamp.
  {
    const kv = new FakeKV({ 'rate:email:alice@example.com': '1' });
    const { env } = makeEnv({ kv });
    const response = await worker.fetch(
      formRequest({ email: 'alice@example.com', name: 'alice' }, { 'CF-Connecting-IP': '203.0.113.4' }),
      env,
    );
    assert.equal(response.status, 200);
    assert.match(kv.store.get('rate:web-email:alice@example.com'), /^\d{13,}$/);
    assert.equal(kv.store.get('rate:email:alice@example.com'), '1');
  }

  // A legacy email count at the cap still blocks email intake.
  {
    const kv = new FakeKV({ 'rate:email:alice@example.com': '5' });
    const { env } = makeEnv({ kv });
    const message = makeMessage({ from: 'alice@example.com' });
    await worker.email(message, env, {});
    assert.equal(message.replies.length, 0);
    assert.equal(storedIntakes(kv).length, 0);
  }
});

test('email addresses are normalized and case variants share the same node ID', async () => {
  const { env, kv } = makeEnv();
  const first = makeMessage({ from: 'Alice@Example.com' });
  const second = makeMessage({ from: '  alice@example.com  ' });
  await worker.email(first, env, {});
  await worker.email(second, env, {});

  assert.equal(first.replies.length, 1);
  assert.equal(second.replies.length, 1);
  assert.equal(kv.store.get('rate:email-intake:alice@example.com'), '2');
  assert.equal(kv.store.has('rate:email-intake:Alice@Example.com'), false);
  assert.ok(kv.store.has('email-node:alice@example.com'));
  assert.equal(kv.store.has('email-node:Alice@Example.com'), false);

  const records = storedIntakes(kv);
  assert.equal(records.length, 2);
  assert.equal(records[0].from, 'alice@example.com');
  assert.equal(records[1].from, 'alice@example.com');
  assert.equal(records[0].nodeId, records[1].nodeId);
});

test('web registration normalizes case/whitespace and enforces one registration per address', async () => {
  const { env, kv } = makeEnv();
  const first = await worker.fetch(
    formRequest({ email: ' Alice@Example.com ', name: 'Alice' }, { 'CF-Connecting-IP': '203.0.113.5' }),
    env,
  );
  assert.equal(first.status, 200);
  assert.ok(kv.store.has('rate:web-email:alice@example.com'));
  assert.equal(kv.store.has('rate:web-email:Alice@Example.com'), false);

  const node = JSON.parse(kv.store.get('node:Misaka10053'));
  assert.equal(node.email, 'alice@example.com');

  const second = await worker.fetch(
    formRequest({ email: 'alice@example.com', name: 'Alice again' }, { 'CF-Connecting-IP': '203.0.113.6' }),
    env,
  );
  assert.equal(second.status, 429);
  assert.equal(kv.store.get('node_counter'), '10053');
});

test('Turnstile siteverify form parameters are safely encoded', async () => {
  const { env, kv } = makeEnv({ env: { TURNSTILE_SECRET: 'secret&x=1' } });
  const calls = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    return new Response(JSON.stringify({ success: true }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };
  try {
    const response = await worker.fetch(
      formRequest(
        {
          email: 'bob@example.com',
          name: 'bob',
          'cf-turnstile-response': 'tok&remoteip=1.2.3.4',
        },
        { 'CF-Connecting-IP': '203.0.113.7' },
      ),
      env,
    );
    assert.equal(response.status, 200);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, 'https://challenges.cloudflare.com/turnstile/v0/siteverify');
    assert.match(calls[0].init.body, /%26/, 'injected ampersand must be percent-encoded');
    assert.match(calls[0].init.body, /%3D/i, 'injected equals sign must be percent-encoded');

    const params = new URLSearchParams(calls[0].init.body);
    assert.equal(params.get('secret'), 'secret&x=1');
    assert.equal(params.get('response'), 'tok&remoteip=1.2.3.4');
    assert.equal(params.getAll('remoteip').length, 0, 'token must not create a second form field');
    assert.ok(kv.store.has('rate:web-email:bob@example.com'));
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('Turnstile HTTP 500 and non-JSON responses fail gracefully with an escaped error page', async () => {
  for (const [label, fakeResponse] of [
    ['http 500', () => new Response('upstream failed', { status: 500 })],
    ['non-json 200', () => new Response('not json', { status: 200 })],
  ]) {
    const { env, kv } = makeEnv({ env: { TURNSTILE_SECRET: 'test-turnstile-secret' } });
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async () => fakeResponse();
    try {
      const response = await worker.fetch(
        formRequest(
          { email: 'carol@example.com', name: 'carol', 'cf-turnstile-response': 'token' },
          { 'CF-Connecting-IP': '203.0.113.8' },
        ),
        env,
      );
      assert.equal(response.status, 502, label);
      assert.equal(response.headers.get('X-Content-Type-Options'), 'nosniff', label);
      const html = await response.text();
      assert.match(html, /Verification service unavailable/, label);
      assert.equal(kv.store.has('rate:web-email:carol@example.com'), false, label);
    } finally {
      globalThis.fetch = originalFetch;
    }
  }
});

test('error page escapes HTML and responses carry nosniff', async () => {
  const html = renderPage('error', '<img src=x onerror=1>');
  assert.match(html, /&lt;img src=x onerror=1&gt;/);
  assert.doesNotMatch(html, /<img src=x/);

  const { env } = makeEnv();
  const formResponse = await worker.fetch(new Request('https://misakanet.org/'), env);
  assert.equal(formResponse.status, 200);
  assert.equal(formResponse.headers.get('X-Content-Type-Options'), 'nosniff');
});

test('missing CF-Connecting-IP uses a named IP bucket instead of an empty key', async () => {
  const { env, kv } = makeEnv();
  const first = await worker.fetch(
    formRequest({ email: 'dave@example.com', name: 'dave' }),
    env,
  );
  assert.equal(first.status, 200);
  assert.ok(kv.store.has('rate:ip:unknown'));
  assert.equal(kv.store.has('rate:ip:'), false);

  const second = await worker.fetch(
    formRequest({ email: 'erin@example.com', name: 'erin' }),
    env,
  );
  assert.equal(second.status, 429);
  assert.match(await second.text(), /Too many registrations from this IP/);
});

test('web rejects weak email formats, temp domains, and truncates long names', async () => {
  const { env, kv } = makeEnv();
  let ipSuffix = 50;
  for (const email of ['a@', '@b', 'not-an-email', 'user@mailinator.com', 'USER@MAILINATOR.COM']) {
    const response = await worker.fetch(
      formRequest({ email, name: 'x' }, { 'CF-Connecting-IP': `203.0.113.${ipSuffix++}` }),
      env,
    );
    assert.equal(response.status, 400, email);
  }
  assert.equal(kv.store.has('node_counter'), false);
  assert.equal(isValidEmail('alice@example.com'), true);
  assert.equal(isValidEmail('a@'), false);

  const response = await worker.fetch(
    formRequest(
      { email: 'longname@example.com', name: 'n'.repeat(500) },
      { 'CF-Connecting-IP': '203.0.113.10' },
    ),
    env,
  );
  assert.equal(response.status, 200);
  const node = JSON.parse(kv.store.get('node:Misaka10053'));
  assert.equal(node.name.length, 100);
});

test('non-form and malformed multipart registration bodies return 400, not 500', async () => {
  const { env, kv } = makeEnv();
  const json = await worker.fetch(
    new Request('https://misakanet.org/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': '203.0.113.20' },
      body: JSON.stringify({ email: 'json@example.com' }),
    }),
    env,
  );
  assert.equal(json.status, 400);
  assert.equal(json.headers.get('X-Content-Type-Options'), 'nosniff');
  assert.match(await json.text(), /Invalid registration form/);
  assert.equal(kv.store.has('node_counter'), false);

  const broken = await worker.fetch(
    new Request('https://misakanet.org/register', {
      method: 'POST',
      headers: {
        'Content-Type': 'multipart/form-data; boundary=----missing',
        'CF-Connecting-IP': '203.0.113.21',
      },
      body: 'this is not valid multipart',
    }),
    env,
  );
  assert.equal(broken.status, 400);
  assert.equal(broken.headers.get('X-Content-Type-Options'), 'nosniff');
  assert.match(await broken.text(), /Invalid registration form/);
  assert.equal(kv.store.has('node_counter'), false);
  assert.equal(kv.store.has('rate:web-email:json@example.com'), false);
});

test('File fields never become "[object File]" in email, name, or Turnstile token', async () => {
  // A File in the optional name field is treated as empty; the registration still succeeds.
  {
    const { env, kv } = makeEnv();
    const form = new FormData();
    form.set('email', 'filefield@example.com');
    form.set('name', new File(['x'], 'a.txt'));
    const response = await worker.fetch(
      new Request('https://misakanet.org/register', {
        method: 'POST',
        headers: { 'CF-Connecting-IP': '203.0.113.22' },
        body: form,
      }),
      env,
    );
    assert.equal(response.status, 200);
    const node = JSON.parse(kv.store.get('node:Misaka10053'));
    assert.equal(node.email, 'filefield@example.com');
    assert.equal(node.name, '');
    assert.doesNotMatch(await response.text(), /\[object File\]/);
  }

  // A File in the email field is invalid, never "[object File]".
  {
    const { env, kv } = makeEnv();
    const form = new FormData();
    form.set('email', new File(['x'], 'email.txt'));
    form.set('name', 'file-email');
    const response = await worker.fetch(
      new Request('https://misakanet.org/register', {
        method: 'POST',
        headers: { 'CF-Connecting-IP': '203.0.113.23' },
        body: form,
      }),
      env,
    );
    assert.equal(response.status, 400);
    assert.match(await response.text(), /valid email address/);
    assert.equal(kv.store.has('node_counter'), false);
  }

  // A File as the Turnstile token is treated as missing and never sent to siteverify.
  {
    const { env, kv } = makeEnv({ env: { TURNSTILE_SECRET: 'secret' } });
    const originalFetch = globalThis.fetch;
    let siteverifyCalls = 0;
    globalThis.fetch = async () => {
      siteverifyCalls += 1;
      return new Response(JSON.stringify({ success: true }), { status: 200 });
    };
    try {
      const form = new FormData();
      form.set('email', 'filetoken@example.com');
      form.set('name', 'file-token');
      form.set('cf-turnstile-response', new File(['token'], 'token.txt'));
      const response = await worker.fetch(
        new Request('https://misakanet.org/register', {
          method: 'POST',
          headers: { 'CF-Connecting-IP': '203.0.113.24' },
          body: form,
        }),
        env,
      );
      assert.equal(response.status, 400);
      assert.match(await response.text(), /Verification is required/);
      assert.equal(siteverifyCalls, 0);
      assert.equal(kv.store.has('node_counter'), false);
    } finally {
      globalThis.fetch = originalFetch;
    }
  }
});

test('Turnstile-configured web form rejects missing tokens before probing email state', async () => {
  const kv = new FakeKV({ 'rate:web-email:registered@example.com': String(Date.now() - 1000) });
  const { env } = makeEnv({ kv, env: { TURNSTILE_SECRET: 'secret' } });
  const bodies = [];
  for (const email of ['registered@example.com', 'fresh@example.com']) {
    const response = await worker.fetch(
      formRequest({ email, name: 'probe' }, { 'CF-Connecting-IP': '203.0.113.30' }),
      env,
    );
    assert.equal(response.status, 400);
    assert.equal(response.headers.get('X-Content-Type-Options'), 'nosniff');
    bodies.push(await response.text());
  }
  assert.equal(bodies[0], bodies[1], 'registered and fresh addresses must look identical without a token');
  assert.match(bodies[0], /Verification is required/);
  assert.equal(kv.store.has('node_counter'), false);
  assert.equal(kv.store.has('rate:web-email:fresh@example.com'), false);
});

test('without Turnstile secret, every no-token POST counts toward the IP rate limit', async () => {
  const kv = new FakeKV({ 'rate:web-email:registered@example.com': String(Date.now() - 1000) });
  const { env } = makeEnv({ kv });
  const ip = '203.0.113.31';
  const first = await worker.fetch(
    formRequest({ email: 'registered@example.com', name: 'probe' }, { 'CF-Connecting-IP': ip }),
    env,
  );
  assert.equal(first.status, 429);
  assert.match(await first.text(), /already registered recently/);
  assert.match(kv.store.get(`rate:ip:${ip}`), /^\d{13,}$/);

  const second = await worker.fetch(
    formRequest({ email: 'unregistered@example.com', name: 'probe' }, { 'CF-Connecting-IP': ip }),
    env,
  );
  assert.equal(second.status, 429);
  assert.match(await second.text(), /Too many registrations from this IP/);
  assert.equal(kv.store.has('rate:web-email:unregistered@example.com'), false);

  // A rejected invalid-email attempt also consumes the per-IP window (not just successes/registered probes).
  const invalidIp = '203.0.113.32';
  const invalid = await worker.fetch(
    formRequest({ email: 'not-an-email', name: 'probe' }, { 'CF-Connecting-IP': invalidIp }),
    env,
  );
  assert.equal(invalid.status, 400);
  assert.match(kv.store.get(`rate:ip:${invalidIp}`), /^\d{13,}$/);
  const afterInvalid = await worker.fetch(
    formRequest({ email: 'valid@example.com', name: 'probe' }, { 'CF-Connecting-IP': invalidIp }),
    env,
  );
  assert.equal(afterInvalid.status, 429);
  assert.match(await afterInvalid.text(), /Too many registrations from this IP/);
});

test('legacy rate:email millisecond timestamp blocks web 24h re-registration but old count does not', async () => {
  {
    const kv = new FakeKV({ 'rate:email:alice@example.com': String(Date.now() - 1000) });
    const { env } = makeEnv({ kv });
    const response = await worker.fetch(
      formRequest({ email: 'alice@example.com', name: 'alice' }, { 'CF-Connecting-IP': '203.0.113.40' }),
      env,
    );
    assert.equal(response.status, 429);
    assert.match(await response.text(), /already registered recently/);
    assert.equal(kv.store.has('node_counter'), false);
    assert.equal(kv.store.has('rate:web-email:alice@example.com'), false);
  }

  {
    const kv = new FakeKV({ 'rate:email:bob@example.com': '3' });
    const { env } = makeEnv({ kv });
    const response = await worker.fetch(
      formRequest({ email: 'bob@example.com', name: 'bob' }, { 'CF-Connecting-IP': '203.0.113.41' }),
      env,
    );
    assert.equal(response.status, 200);
    assert.match(kv.store.get('rate:web-email:bob@example.com'), /^\d{13,}$/);
    assert.equal(kv.store.get('rate:email:bob@example.com'), '3');
  }
});

test('email intake enforces its daily count without touching the web namespace', async () => {
  const { env, kv } = makeEnv();
  const repliesBefore = [];
  for (let i = 0; i < 5; i += 1) {
    const message = makeMessage({
      from: 'frank@example.com',
      messageId: `<frank-${i}@example.com>`,
    });
    await worker.email(message, env, {});
    repliesBefore.push(message.replies.length);
  }
  assert.deepEqual(repliesBefore, [1, 1, 1, 1, 1]);
  assert.equal(kv.store.get('rate:email-intake:frank@example.com'), '5');

  const blocked = makeMessage({ from: 'frank@example.com', messageId: '<frank-5@example.com>' });
  await worker.email(blocked, env, {});
  assert.equal(blocked.replies.length, 0);
  assert.equal(kv.store.get('rate:email-intake:frank@example.com'), '5');
  assert.equal(kv.store.has('rate:web-email:frank@example.com'), false);
});
