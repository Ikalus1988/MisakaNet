const assert = require('node:assert/strict');
const r = require('../src/lib/redact');

const projKey = 'sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_abcdef';
const antKey = 'sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-abcdef';
const githubPat = `github_pat_${'A'.repeat(22)}_${'b'.repeat(59)}`;
const pemBody = 'MIIEowIBAAKCAQEA1234567890abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ';
const awsSecret = 'AbCdEfGhIjKlMnOpQrStUvWxYz0123456789+/AB'; // 40 chars, includes / and +

const secretCases = [
  {
    name: 'jwt',
    input: 'Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozw',
    forbidden: ['eyJhbGciOiJIUzI1NiJ9'],
  },
  {
    name: 'dsn',
    input: 'postgres://user:pass@localhost:5432/db',
    forbidden: ['user:pass@localhost'],
  },
  {
    name: 'aws_key',
    input: 'AKIA1234567890123456',
    forbidden: ['AKIA1234567890123456'],
  },
  {
    name: 'gcp_key',
    input: 'AIza12345678901234567890123456789012345',
    forbidden: ['AIza12345678901234567890123456789012345'],
  },
  {
    name: 'github_token',
    input: 'ghp_abcdefghijklmnopqrstuvwxyz1234567890',
    forbidden: ['ghp_abcdefghijklmnopqrstuvwxyz1234567890'],
  },
  {
    name: 'github_pat',
    input: githubPat,
    forbidden: [githubPat, githubPat.slice(-20)],
  },
  {
    name: 'openai_legacy',
    input: 'sk-abcdefghijklmnopqrstuvwxyz123456',
    forbidden: ['sk-abcdefghijklmnopqrstuvwxyz123456'],
  },
  {
    name: 'openai_proj',
    input: projKey,
    forbidden: [projKey, projKey.slice(-20)],
  },
  {
    name: 'openai_ant',
    input: antKey,
    forbidden: [antKey, antKey.slice(-20)],
  },
  {
    name: 'pem_rsa_private_key',
    input: `before\n-----BEGIN RSA PRIVATE KEY-----\n${pemBody}\n-----END RSA PRIVATE KEY-----\nafter`,
    expect: 'before\n[REDACTED:private_key]\nafter',
  },
  {
    name: 'pem_openssh_private_key',
    input: `-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----`,
    expect: '[REDACTED:private_key]',
  },
  {
    name: 'pem_truncated_private_key',
    input: `prefix -----BEGIN PRIVATE KEY-----\n${pemBody}`,
    forbidden: ['-----BEGIN PRIVATE KEY-----', pemBody],
  },
  {
    name: 'long_token',
    input: 'x' .repeat(45),
    forbidden: ['x'.repeat(45)],
  },
  {
    name: 'authz_header',
    input: 'authorization: Bearer somevalue',
    forbidden: ['somevalue'],
  },
  {
    name: 'authz_header_short_bearer',
    input: 'Authorization: Bearer abc123XYZ\nnext line',
    expect: '[REDACTED:authz]\nnext line',
  },
  {
    name: 'authz_header_short_bearer_tabs',
    input: 'authorization:\tBearer  tok_short_9',
    forbidden: ['tok_short_9', 'Bearer'],
  },
  {
    name: 'x_api_key_short',
    input: 'x-api-key: k-123',
    forbidden: ['k-123'],
  },
  {
    name: 'json_authorization_bearer',
    input: '{"authorization": "Bearer json-secret-token"}',
    forbidden: ['json-secret-token', 'Bearer json-secret-token'],
  },
  {
    name: 'json_x_api_key',
    input: '{"x-api-key": "json-api-key-secret"}',
    forbidden: ['json-api-key-secret'],
  },
  {
    name: 'https_url_credentials',
    input: 'https://alice:s3cr3t@example.com/path',
    forbidden: ['alice:s3cr3t', 's3cr3t'],
  },
  {
    name: 'rediss_url',
    input: 'rediss://alice:s3cr3t@redis.example.com:6379/0',
    forbidden: ['alice:s3cr3t', 's3cr3t'],
  },
  {
    name: 'mongodb_srv_url',
    input: 'mongodb+srv://alice:s3cr3t@cluster0.example.net/db',
    forbidden: ['alice:s3cr3t', 's3cr3t'],
  },
  {
    name: 'amqps_url',
    input: 'amqps://alice:s3cr3t@mq.example.com/vhost',
    forbidden: ['alice:s3cr3t', 's3cr3t'],
  },
  {
    name: 'aws_asia_key',
    input: 'ASIA1234567890123456',
    forbidden: ['ASIA1234567890123456'],
  },
  {
    name: 'aws_secret_key_slash_plus',
    input: `secret ${awsSecret} end`,
    forbidden: [awsSecret, awsSecret.slice(0, 20)],
  },
  {
    name: 'db_password_env',
    input: 'DB_PASSWORD=supersecret123',
    forbidden: ['supersecret123'],
  },
  {
    name: 'json_db_password',
    input: '{"DB_PASSWORD": "json-password-secret"}',
    forbidden: ['json-password-secret'],
  },
];

const unchanged = [
  ['plain prose', 'fatal error: connection refused'],
  ['authorization prose', 'authorization is required before proceeding'],
  ['short sk- word', 'sk-short'],
  ['short github_pat_ word', 'github_pat_short'],
  ['windows path', 'C:\\Program Files\\nodejs\\node.exe'],
  ['sql function', 'SELECT coalesce(a, b) FROM t'],
];

let passed = 0;
let total = 0;

for (const c of secretCases) {
  total++;
  const result = r.redact(c.input);
  let ok = result.includes('[REDACTED:');
  const leaked = [];
  if (c.expect !== undefined && result !== c.expect) {
    ok = false;
    leaked.push(`expected ${JSON.stringify(c.expect)}, got ${JSON.stringify(result)}`);
  }
  for (const secret of c.forbidden || []) {
    if (result.includes(secret)) leaked.push(secret);
  }
  if (leaked.length) ok = false;
  if (ok) passed++;
  console.log(`${ok ? 'PASS' : 'FAIL'} ${c.name}: ${result.slice(0, 90)}${leaked.length ? ` (leaked: ${leaked.join(', ')})` : ''}`);
}

for (const [name, input] of unchanged) {
  total++;
  const result = r.redact(input);
  const ok = result === input;
  if (ok) passed++;
  console.log(`${ok ? 'PASS' : 'FAIL'} negative:${name}: ${result.slice(0, 90)}`);
}

// Non-string and empty inputs are returned untouched.
total += 2;
assert.equal(r.redact(''), '');
assert.equal(r.redact(null), null);
passed += 2;

console.log(`\n${passed}/${total} redaction cases passed`);
process.exit(passed === total ? 0 : 1);
