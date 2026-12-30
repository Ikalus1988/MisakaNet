import assert from 'node:assert/strict';
import test from 'node:test';
import { sanitizeQuery, redactText, hasSensitiveResidue } from '../lib/redact.js';

const fakeBearer = ['tok', 'enValue123456'].join('');
const fakeGithub = ['gh', 'p_', 'A'.repeat(24)].join('');
const fakeApiKey = ['sk-', 'B'.repeat(24)].join('');
const fakePassword = 'superSecretValue42';
const fakeEmail = ['dev', 'example.com'].join('@');

test('redaction removes tokens, bearer, password, email, private hosts and home paths', () => {
  const home = 'C:\\Users\\Eric Jia';
  const raw = [
    `Error: EACCES: permission denied, open '${home}\\proj\\secret.txt'`,
    'from 192.168.1.10:8080 and http://localhost:3000/api',
    `password=${fakePassword} Authorization: Bearer ${fakeBearer}`,
    `token=${fakeGithub} API_KEY=${fakeApiKey}`,
    `contact ${fakeEmail} at https://admin:${fakeBearer}@intranet.corp/api`,
  ].join(' ');

  const result = sanitizeQuery(raw, { homeDir: home });
  assert.equal(result.ok, true, JSON.stringify(result));
  const q = result.query;

  for (const forbidden of [
    'Eric',
    fakePassword,
    fakeBearer,
    fakeGithub,
    fakeApiKey,
    fakeEmail,
    '192.168.1.10',
    'localhost',
    'intranet.corp',
    'secret.txt',
  ]) {
    assert.ok(!q.includes(forbidden), `query leaked ${forbidden}: ${q}`);
  }
  assert.ok(q.includes('<HOME>') || q.includes('<REDACTED:path>'));
  assert.ok(q.includes('[REDACTED:'));
  assert.equal(hasSensitiveResidue(q, { homeDir: home }), false);
  assert.ok(Array.from(q).length <= 280);
});

test('home path redaction handles POSIX, Windows-with-space and MSYS variants', () => {
  const posix = sanitizeQuery('Error: EACCES: permission denied, open "/home/alice/work/secret.py"', {
    homeDir: '/home/alice',
  });
  assert.equal(posix.ok, true);
  assert.ok(!posix.query.includes('alice'));
  assert.ok(posix.query.includes('<HOME>'));

  const win = sanitizeQuery('Error: EACCES: permission denied, open C:\\Users\\Eric Jia\\AppData\\x.json', {
    homeDir: 'C:\\Users\\Eric Jia',
  });
  assert.equal(win.ok, true);
  assert.ok(!win.query.includes('Eric'));
  assert.ok(win.query.includes('<HOME>'));

  const msys = sanitizeQuery('Error: EACCES: permission denied, open /c/Users/Eric Jia/MisakaNet/a.js', {
    homeDir: 'C:\\Users\\Eric Jia',
  });
  assert.equal(msys.ok, true);
  assert.ok(!msys.query.includes('Eric'));

  const otherUser = sanitizeQuery('Error: Permission denied: /home/bob/internal-project/secret.env', {});
  assert.equal(otherUser.ok, true);
  assert.ok(!otherUser.query.includes('bob'));
  assert.ok(!otherUser.query.includes('internal-project'));

  // A mixed environment (Git Bash HOME + Windows USERPROFILE) must redact both spellings.
  const mixed = sanitizeQuery('Error: EACCES open /home/alice/a and C:\\Users\\Eric Jia\\b', {
    homeDir: '/home/alice',
    env: { HOME: '/home/alice', USERPROFILE: 'C:\\Users\\Eric Jia' },
  });
  assert.equal(mixed.ok, true);
  assert.ok(!mixed.query.includes('alice'));
  assert.ok(!mixed.query.includes('Eric'));
  assert.ok(!mixed.query.includes('Jia'));
});

test('short text is skipped fail-closed', () => {
  assert.equal(sanitizeQuery('EACCES', {}).ok, false);
  assert.equal(sanitizeQuery('EACCES', {}).reason, 'too_short');
  assert.equal(sanitizeQuery('   ', {}).reason, 'too_short');
  assert.equal(sanitizeQuery(null, {}).reason, 'too_short');
});

test('sanitizer fails closed if conversion/redaction throws', () => {
  const hostile = {
    toString() {
      throw new Error('cannot stringify');
    },
  };
  const result = sanitizeQuery(hostile, {});
  assert.equal(result.ok, false);
  assert.equal(result.reason, 'redaction_failed');
  assert.equal(hasSensitiveResidue(hostile, {}), true);
});

test('residue detector catches raw secrets/hosts but accepts placeholders', () => {
  assert.equal(hasSensitiveResidue(`Bearer ${fakeBearer}`, {}), true);
  assert.equal(hasSensitiveResidue(`password=${fakePassword}`, {}), true);
  assert.equal(hasSensitiveResidue('10.0.0.9', {}), true);
  assert.equal(hasSensitiveResidue('http://localhost:8080', {}), true);
  assert.equal(hasSensitiveResidue('user@example.com', {}), true);
  assert.equal(hasSensitiveResidue('[REDACTED:bearer_token] password=[REDACTED:secret]', {}), false);
});

test('query clipping never leaves a half-cut placeholder', () => {
  const raw = `Error: EACCES permission denied ${'x'.repeat(240)} password=${fakePassword}`;
  const result = sanitizeQuery(raw, { maxChars: 200, homeDir: '/home/alice' });
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.ok(Array.from(result.query).length <= 200);
  assert.equal(result.query.endsWith('<'), false);
  assert.equal(result.query.includes('superSecret'), false);
  assert.equal(hasSensitiveResidue(result.query, { homeDir: '/home/alice' }), false);
});

test('redactText returns null only on failure and leaves safe error words intact', () => {
  const safe = redactText('npm ERR! code ERESOLVE could not resolve dependency', {});
  assert.equal(typeof safe, 'string');
  assert.ok(safe.includes('ERESOLVE'));
  assert.ok(safe.includes('could not resolve dependency'));
});

test('quoted JSON/YAML keys are redacted and caught as residue', () => {
  const cases = [
    '{"password": "hunter2"}',
    "{'token': 'tok_value_123456'}",
    '{"client_secret": "s3cr3t value with spaces"}',
    "'password': 'another-secret'",
    // Low-entropy fixture: gitleaks generic-api-key flags the old high-entropy placeholder.
    '{"api_key": "aaaa-bbbb-cccc"}',
  ];
  for (const raw of cases) {
    assert.equal(hasSensitiveResidue(raw, {}), true, `residue missed: ${raw}`);
    const redacted = redactText(raw, {});
    assert.equal(redacted.includes('hunter2'), false, redacted);
    assert.equal(redacted.includes('tok_value_123456'), false, redacted);
    assert.equal(redacted.includes('s3cr3t'), false, redacted);
    assert.equal(redacted.includes('another-secret'), false, redacted);
    assert.equal(redacted.includes('aaaa-bbbb-cccc'), false, redacted);
    assert.ok(redacted.includes('[REDACTED:secret]'), redacted);
    assert.equal(hasSensitiveResidue(redacted, {}), false, redacted);
  }
  const result = sanitizeQuery('Error: config {"client_secret": "s3cr3t value"} rejected', {});
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.ok(!result.query.includes('s3cr3t'));
  assert.equal(hasSensitiveResidue(result.query, {}), false);
});

test('URL credentials with an empty username are redacted and caught as residue', () => {
  const raw = 'Error: redis://:s3cr3t@10.0.0.1:6379 connection refused after timeout';
  assert.equal(hasSensitiveResidue(raw, {}), true);
  const redacted = redactText(raw, {});
  assert.ok(!redacted.includes('s3cr3t'), redacted);
  assert.ok(redacted.includes('[REDACTED:userinfo]@'), redacted);
  assert.ok(redacted.includes('<REDACTED:private_ip>'), redacted);
  assert.equal(hasSensitiveResidue(redacted, {}), false);

  const publicHost = redactText('Error: https://:hiddenPass@example.com/api failed', {});
  assert.ok(!publicHost.includes('hiddenPass'), publicHost);
  assert.equal(hasSensitiveResidue(publicHost, {}), false, publicHost);
});

test('space/equals separated CLI credential arguments are redacted and caught as residue', () => {
  const raw = [
    'Error: deploy failed --password hunter2 --token abcdef123',
    '--api-key=keyMaterial99 --secret "my secret" -p supersecret12',
  ].join(' ');
  assert.equal(hasSensitiveResidue(raw, {}), true);
  const redacted = redactText(raw, {});
  for (const forbidden of ['hunter2', 'abcdef123', 'keyMaterial99', 'my secret', 'supersecret12']) {
    assert.ok(!redacted.includes(forbidden), `credential leaked ${forbidden}: ${redacted}`);
  }
  assert.ok(redacted.includes('--password [REDACTED:secret]'), redacted);
  assert.ok(redacted.includes('--secret "[REDACTED:secret]"'), redacted);
  assert.ok(redacted.includes('-p [REDACTED:secret]'), redacted);
  assert.equal(hasSensitiveResidue(redacted, {}), false);

  assert.equal(hasSensitiveResidue('run --password [REDACTED:secret] now', {}), false);
  const result = sanitizeQuery('Error: credentials rejected --password hunter2 and --token abcdef123', {});
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.ok(!result.query.includes('hunter2'));
  assert.ok(!result.query.includes('abcdef123'));
});

test('residue detector fail-closes on uncleaned credential-shaped text', () => {
  for (const raw of [
    '{"password": "hunter2"}',
    'redis://:s3cr3t@10.0.0.1:6379',
    'start --api-key hunter222 --secret abcdef12',
  ]) {
    assert.equal(hasSensitiveResidue(raw, {}), true, raw);
  }
});
