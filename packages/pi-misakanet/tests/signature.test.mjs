import assert from 'node:assert/strict';
import test from 'node:test';
import { classifyFailure, getExitCode } from '../lib/signature.js';
import { failureEvent } from './_helpers.mjs';

test('compile failures are high-confidence signatures', () => {
  const ts = classifyFailure(failureEvent(
    "src/app.ts(12,5): error TS2322: Type 'string' is not assignable to type 'number'.",
  ));
  assert.ok(ts);
  assert.equal(ts.category, 'compile');
  assert.match(ts.signature, /typescript|ts2322/i);
  assert.match(ts.fragment, /error TS2322/);

  const rust = classifyFailure(failureEvent('error[E0308]: mismatched types\n  found `&str`'));
  assert.ok(rust);
  assert.equal(rust.category, 'compile');
});

test('unicode encoding/decoding failures are high-confidence signatures', () => {
  const encode = classifyFailure(failureEvent(
    "UnicodeEncodeError: 'gbk' codec can't encode character '\\xf1' in position 0: illegal multibyte sequence",
  ));
  assert.ok(encode);
  assert.equal(encode.category, 'encoding');
  assert.match(encode.fragment, /UnicodeEncodeError/);

  const decode = classifyFailure(failureEvent(
    "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 0: invalid start byte",
  ));
  assert.ok(decode);
  assert.equal(decode.category, 'encoding');
});

test('dependency resolution failures are high-confidence signatures', () => {
  const result = classifyFailure(failureEvent(
    'ERROR: Could not find a version that satisfies the requirement foo==1.2.3\nERROR: No matching distribution found for foo==1.2.3',
  ));
  assert.ok(result);
  assert.equal(result.category, 'dependency');
});

test('network/proxy timeouts are high-confidence signatures', () => {
  const result = classifyFailure(failureEvent(
    'npm ERR! code ETIMEDOUT\nnpm ERR! request to https://registry.npmjs.org/foo failed, reason: connect ETIMEDOUT',
  ));
  assert.ok(result);
  assert.equal(result.category, 'network_timeout');

  const proxy = classifyFailure(failureEvent(
    'ProxyError: tunneling socket could not be established, statusCode=502',
  ));
  assert.ok(proxy);
  assert.equal(proxy.category, 'network_timeout');
});

test('permission/EACCES failures are high-confidence signatures', () => {
  const result = classifyFailure(failureEvent(
    "Error: EACCES: permission denied, mkdir '/home/alice/project/node_modules'",
  ));
  assert.ok(result);
  assert.equal(result.category, 'permission');
});

test('test/CI failure output is a high-confidence signature only when there is error text', () => {
  const result = classifyFailure(failureEvent(
    'FAILED tests/test_main.py::test_parse - AssertionError: expected 1 got 2\n1 failed, 2 passed',
  ));
  assert.ok(result);
  assert.equal(result.category, 'test_failure');

  assert.equal(classifyFailure(failureEvent('FAILED')), null);
});

test('grep exit 1 / empty / ordinary non-zero commands stay silent', () => {
  assert.equal(classifyFailure(failureEvent('', { input: { command: 'grep needle file' } })), null);
  assert.equal(classifyFailure(failureEvent('no matches found', { details: { exitCode: 1 }, input: { command: 'grep needle file' } })), null);
  assert.equal(classifyFailure(failureEvent('3 matches found in tests/', { details: { exitCode: 1 }, input: { command: 'grep needle file' } })), null);
  assert.equal(classifyFailure(failureEvent('ls: cannot access foo: No such file or directory', { details: { exitCode: 2 } })), null);
  assert.equal(classifyFailure(failureEvent('bash: foo: command not found', { details: { exitCode: 127 } })), null);
  assert.equal(classifyFailure(failureEvent('Command exited with code 1', { details: { exitCode: 1 } })), null);
});

test('successful tool results are ignored even when their output contains error-like text', () => {
  const event = failureEvent('error TS2322: this is just a log line read by cat', {
    isError: false,
    details: { exitCode: 0 },
  });
  assert.equal(classifyFailure(event), null);
});

test('details exit code alone (isError false) is enough to treat the call as failed', () => {
  const event = failureEvent('Error: EACCES: permission denied, open /tmp/x', {
    isError: false,
    details: { exitCode: 1 },
  });
  assert.equal(getExitCode(event), 1);
  assert.equal(classifyFailure(event)?.category, 'permission');
});

test('short error text is skipped fail-closed', () => {
  assert.equal(classifyFailure(failureEvent('EACCES')), null);
  assert.equal(classifyFailure(failureEvent('   ')), null);
  assert.equal(classifyFailure(null), null);
});
