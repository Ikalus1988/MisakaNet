// GHSA-72x8-jmpv-9ww2: the anonymous MCP intake publishes its body as a PUBLIC GitHub issue, and
// every caller-controlled field must be redacted before it gets there. `verification` (and the
// other metadata fields: trigger, contributor, matched_lesson_id, source) were the ones pushed
// raw / only length-clipped, so a credential a submitter pasted into "how I confirmed the fix"
// reached the issue verbatim. This pins the fix: the secret is gone, the placeholder is there.
//
// Run: node --test workers/intake-verification-redaction.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import worker from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';

const TOKEN = testToken('intake-verification-redaction');

function createEnv() {
  const store = new Map();
  return {
    MCP_TOKEN: TOKEN,
    MCP_VERSION: 'intake-verification-redaction-test',
    REGISTER_TOKEN: TOKEN,
    MISAKANET_KV: {
      async get(key, type) {
        if (!store.has(key)) return null;
        const raw = store.get(key);
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) {
        store.set(key, value);
      },
      async delete(key) {
        store.delete(key);
      },
    },
  };
}

function intakeRequest(args) {
  return new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      Origin: 'https://misakanet.org',
      'CF-Connecting-IP': '198.51.100.' + (Math.floor(Math.random() * 200) + 1),
    },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call',
                           params: { name: 'misakanet_submit_intake', arguments: args } }),
  });
}

/** Run one intake while capturing the GitHub issue-creation payload. */
async function submit(args) {
  const captured = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, init = {}) => {
    const href = String(url);
    if (href.includes('/issues') && (init.method || 'GET').toUpperCase() === 'POST') {
      captured.push(JSON.parse(init.body));
      return new Response(JSON.stringify({ html_url: 'https://github.com/Ikalus1988/MisakaNet/issues/9999', number: 9999 }),
        { status: 201, headers: { 'content-type': 'application/json' } });
    }
    return new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } });
  };
  try {
    const resp = await worker.fetch(intakeRequest(args), createEnv());
    const body = await resp.json();
    return { captured, body };
  } finally {
    globalThis.fetch = originalFetch;
  }
}

const githubToken = 'ghp_' + 'A'.repeat(24);
const slackToken = 'xoxb-' + 'B'.repeat(20);

test('a credential in `verification` is redacted before it reaches the public issue body', async () => {
  const { captured, body } = await submit({
    kind: 'missing_lesson',
    problem: 'pip install times out behind the corporate proxy\n## Root Cause\nthe proxy drops long TLS handshakes\n## Fix\nraise the read timeout',
    trigger: 'pip install timeout corporate proxy',
    // The credential lives in `verification` — the field that used to be pushed raw.
    verification: `re-run pip install: it completes; verified with token ${githubToken}`,
    source: 'test-client',
  });

  assert.equal(captured.length, 1,
    `expected one issue creation, got ${captured.length} (rpc: ${JSON.stringify(body).slice(0, 300)})`);
  const issueBody = captured[0].body;
  assert.ok(issueBody.includes('## Verification'), 'the Verification section should still be present');
  assert.ok(!issueBody.includes(githubToken),
    'the raw GitHub token from `verification` leaked into the public issue body');
  assert.match(issueBody, /\[REDACTED:github_token\]/, 'expected the token to be replaced by its placeholder');
});

test('a credential in `trigger` is redacted too', async () => {
  const { captured } = await submit({
    kind: 'missing_lesson',
    problem: 'build fails after the webhook step\n## Root Cause\nthe bot token in the trigger expired\n## Fix\nrotate the token',
    trigger: `slack notify failed, token was ${slackToken}`,
    verification: 're-run the build: the webhook returns 200',
    source: 'test-client',
  });

  assert.equal(captured.length, 1);
  const issueBody = captured[0].body;
  assert.ok(!issueBody.includes(slackToken),
    'the raw Slack token from `trigger` leaked into the public issue body');
  assert.match(issueBody, /\[REDACTED:slack_token\]/);
});

test('the intake body builder pushes `verification` and `trigger` through redactIntake', () => {
  // Structural guard: the fields must be wrapped, not merely present. A future edit that drops the
  // wrapper would pass the behavioural tests above only if the fixture text happened to change too.
  const source = readFileSync(new URL('./register-proxy-sw.js', import.meta.url), 'utf8');
  assert.ok(source.includes('"## Verification", redactIntake(args.verification)'),
    'verification must be pushed through redactIntake');
  assert.ok(!source.includes('"## Verification", args.verification'),
    'verification is being pushed raw again (GHSA-72x8-jmpv-9ww2)');
  assert.ok(source.includes('"## Trigger", inlineMetadataValue(redactIntake(args.trigger)'),
    'trigger must be redacted as well as length-clipped');
});

test('write_lesson redacts and flattens every metadata field and scans domain/tags (GHSA-72x8-jmpv-9ww2)', () => {
  // The authenticated `misakanet_write_lesson` path shares `inlineMetadataValue`/`redactSecrets` with
  // the anonymous intake. These fields land in the same public issue body, so the wrapper must be on
  // `source`/`contributor` (redact — a token used to reach the body verbatim) and `domain`/`tags`
  // (redact + flatten — a heading/fence used to reach the body as structure). `domain`/`tags` must
  // also be in the L4 scan list, which the old code omitted.
  const source = readFileSync(new URL('./register-proxy-sw.js', import.meta.url), 'utf8');
  assert.ok(source.includes('source: inlineMetadataValue(redactSecrets(rawMeta.source), 60)'),
    'source must be redacted before it lands in the body');
  assert.ok(source.includes('inlineMetadataValue(redactSecrets(rawMeta.contributor), 120)'),
    'contributor must be redacted before it lands in the body');
  assert.ok(source.includes('domain: inlineMetadataValue(redactSecrets(rawMeta.domain), 120)'),
    'domain must be redacted and flattened before it lands in the body');
  assert.ok(source.includes('tags: rawMeta.tags ? inlineMetadataValue(redactSecrets(rawMeta.tags), 200) : ""'),
    'tags must be redacted and flattened before it lands in the body');
  assert.ok(source.includes('domain ? String(domain) : "", tags ? String(tags) : ""'),
    'domain and tags must be in the L4 injection scan list');
});

test('a credential in every other intake field is redacted before the public issue body', async () => {
  // GHSA-72x8-jmpv-9ww2 was one raw field (`verification`); this sweeps every caller-controlled
  // field the body builder currently forwards, so adding a field that skips redactIntake fails
  // here instead of reaching a public GitHub issue verbatim.
  const fields = [
    'problem', 'error', 'what_tried', 'fix', 'verification',
    'trigger', 'contributor', 'source', 'matched_lesson_id',
  ];
  for (const field of fields) {
    const token = 'ghp_' + 'C'.repeat(24);
    const args = {
      kind: 'missing_lesson',
      problem: `build fails for the ${field} probe\n## Root Cause\nthe proxy dropped TLS handshakes\n## Fix\nraise the read timeout`,
      trigger: `build fails ${field} probe`,
      verification: 're-run the build: it passes',
      source: 'test-client',
    };
    args[field] = field === 'problem'
      ? `${args.problem}\ncredential ${token}`
      : `probe credential ${token}`;
    const { captured } = await submit(args);
    assert.equal(captured.length, 1, `field ${field}: expected one issue creation`);
    const payload = JSON.stringify(captured[0]);
    assert.ok(!payload.includes(token),
      `the raw token from \`${field}\` leaked into the public issue: ${payload.slice(0, 200)}`);
    assert.match(payload, /\[REDACTED:github_token\]/,
      `field ${field}: expected the redaction placeholder`);
  }
});
