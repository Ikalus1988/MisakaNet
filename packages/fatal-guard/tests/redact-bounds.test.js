'use strict';

/**
 * Regression bounds for secret redaction (audit P2-1 / P2-2):
 * pattern inputs must stay linear, and bare `Bearer <short-token>` must be
 * redacted even without an `authorization:` prefix.
 */
const assert = require('node:assert/strict');
const { test } = require('node:test');

const { redact } = require('../src/lib/redact');

// The old greedy patterns took ~1.3s on these sizes (slower CI machines even
// more); the bounded patterns finish in a few milliseconds. Keep the budget
// loose enough to avoid scheduler jitter while still catching quadratic blowup.
const BUDGET_MS = 1000;

function assertFast(label, input) {
  const started = performance.now();
  const result = redact(input);
  const elapsed = performance.now() - started;
  assert.ok(
    elapsed < BUDGET_MS,
    `${label}: redact took ${elapsed.toFixed(1)}ms (budget ${BUDGET_MS}ms)`,
  );
  return result;
}

test('url_credentials stays linear on a 50k colon input', () => {
  const input = `https://${':'.repeat(50000)}`;
  const result = assertFast('50k colons', input);
  assert.equal(result, input, 'no credential terminator means nothing should be replaced');
});

test('url_credentials still redacts a bounded credential', () => {
  const result = redact('https://alice:s3cr3t@example.com/path');
  assert.equal(result, '[REDACTED:url_credentials]');
  assert.ok(!result.includes('alice'));
  assert.ok(!result.includes('s3cr3t'));
});

test('env_secret stays linear on 20k PASSWORD inputs and still redacts', () => {
  const keywordOnly = 'PASSWORD'.repeat(2500);
  assertFast('20k PASSWORD keywords', keywordOnly);

  const longValue = `PASSWORD=${'x'.repeat(20000)}`;
  const result = assertFast('20k PASSWORD value', longValue);
  assert.equal(result, '[REDACTED:env_secret]');
});

test('bare Bearer short token is redacted without authorization prefix', () => {
  assert.equal(redact('Bearer short_tok_123'), '[REDACTED:bearer]');
  const embedded = redact('request failed with Bearer short_tok_123 in header');
  assert.ok(!embedded.includes('short_tok_123'));
  assert.match(embedded, /\[REDACTED:bearer\]/);
});

test('normal prose and short non-secret Bearer mentions stay unchanged', () => {
  const samples = [
    'fatal error: connection refused',
    'the bearer of good news arrived',
    'Bearer short',
  ];
  for (const input of samples) {
    assert.equal(redact(input), input);
  }
});
