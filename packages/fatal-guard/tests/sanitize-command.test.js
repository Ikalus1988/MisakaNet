/**
 * Tests for sanitizeCommand — the security gate that rejects shell
 * metacharacters / shell interpreters in env-derived handler commands
 * (CodeQL js/shell-command-injection-from-environment, 2026-08-31).
 */
const assert = require('node:assert/strict');
const { test } = require('node:test');

const { sanitizeCommand, buildSpawnSpec } = require('../src/lib/spawn-command');

test('legal commands pass through unchanged', () => {
  assert.equal(sanitizeCommand('/usr/bin/logger'), '/usr/bin/logger');
  assert.equal(sanitizeCommand('python3'), 'python3');
  assert.equal(sanitizeCommand('node'), 'node'); // args come via FATAL_HANDLER_ARGS
  assert.equal(sanitizeCommand('/opt/alert-to-slack.sh'), '/opt/alert-to-slack.sh');
  assert.equal(sanitizeCommand('/usr/bin/curl'), '/usr/bin/curl');
  // Windows paths with spaces are fine (not a shell interpreter)
  assert.equal(sanitizeCommand('C:\\Program Files\\node\\node.exe'), 'C:\\Program Files\\node\\node.exe');
  assert.equal(sanitizeCommand('C:\\Users\\test\\handler.cmd'), 'C:\\Users\\test\\handler.cmd');
});

test('shell metacharacters are rejected', () => {
  assert.equal(sanitizeCommand('echo; rm -rf /'), null);
  assert.equal(sanitizeCommand('$(curl evil)'), null);
  assert.equal(sanitizeCommand('a|b'), null);
  assert.equal(sanitizeCommand('a&&b'), null);
  assert.equal(sanitizeCommand('a>b'), null);
  assert.equal(sanitizeCommand('a`b`'), null);
  assert.equal(sanitizeCommand('a"b'), null);
  assert.equal(sanitizeCommand('a!b'), null);
});

test('NUL and Windows ComSpec metacharacters are rejected', () => {
  // NUL cannot survive a native command line.
  assert.equal(sanitizeCommand('logger\0evil'), null);
  // cmd.exe expands %VAR% and treats ^ as an escape even inside the
  // ComSpec wrapper that routes .cmd/.bat files.
  assert.equal(sanitizeCommand('C:\\Users\\test\\100%.cmd'), null);
  assert.equal(sanitizeCommand('%COMSPEC% /c evil'), null);
  assert.equal(sanitizeCommand('C:\\Users\\test\\handler^&calc.cmd'), null);
  assert.equal(sanitizeCommand('a^b'), null);
  const spec = buildSpawnSpec('C:\\Users\\test\\100%.cmd', ['arg']);
  assert.equal(spec.rejected, true);
  assert.equal(spec.command, '');
  assert.deepEqual(spec.args, []);
});

test('shell interpreters with arguments are rejected', () => {
  // `cmd /c evil`, `sh -c evil` etc. would execute arbitrary commands even
  // with no metacharacters — they must be refused.
  assert.equal(sanitizeCommand('cmd /c evil'), null);
  assert.equal(sanitizeCommand('cmd.exe /c evil'), null);
  assert.equal(sanitizeCommand('sh -c evil'), null);
  assert.equal(sanitizeCommand('bash -c evil'), null);
  assert.equal(sanitizeCommand('zsh -c evil'), null);
  assert.equal(sanitizeCommand('powershell -Command evil'), null);
  assert.equal(sanitizeCommand('pwsh -Command evil'), null);
  assert.equal(sanitizeCommand('node -e evil'), null);
  assert.equal(sanitizeCommand('python3 -c evil'), null);
  assert.equal(sanitizeCommand('perl -e evil'), null);
  assert.equal(sanitizeCommand('ruby -e evil'), null);
});

test('option injection and whitespace tricks rejected', () => {
  assert.equal(sanitizeCommand('-n'), null);
  assert.equal(sanitizeCommand('  /usr/bin/logger  '), null);
  assert.equal(sanitizeCommand(''), null);
  assert.equal(sanitizeCommand('   '), null);
});

test('buildSpawnSpec marks rejected commands', () => {
  const spec = buildSpawnSpec('echo; rm -rf /', ['x']);
  assert.equal(spec.rejected, true);
  assert.equal(spec.command, '');
  assert.deepEqual(spec.args, []);
});

test('buildSpawnSpec routes .cmd through the fixed SystemRoot cmd.exe when safe', () => {
  const origPlatform = process.platform;
  const origComSpec = process.env.ComSpec;
  const origSystemRoot = process.env.SystemRoot;
  Object.defineProperty(process, 'platform', { value: 'win32' });
  try {
    process.env.SystemRoot = 'C:\\Windows';
    process.env.ComSpec = 'C:\\Windows\\System32\\cmd.exe';
    const expected = 'C:\\Windows\\System32\\cmd.exe';
    const spec = buildSpawnSpec('C:\\Users\\test\\handler.cmd', ['arg1']);
    assert.equal(spec.rejected, undefined);
    assert.equal(spec.command, expected);
    assert.equal(spec.args[2], '/c');
    assert.ok(spec.args[3].includes('handler.cmd'));

    // A poisoned ComSpec must never become the interpreter.
    process.env.ComSpec = 'C:\\evil\\fake-cmd.exe';
    const poisoned = buildSpawnSpec('C:\\Users\\test\\handler.cmd', ['arg1']);
    assert.equal(poisoned.rejected, undefined);
    assert.equal(poisoned.command, expected);
    assert.notEqual(poisoned.command, process.env.ComSpec);

    // SystemRoot is the trusted root used to resolve cmd.exe.
    process.env.SystemRoot = 'D:\\WinRoot';
    const rooted = buildSpawnSpec('C:\\Users\\test\\handler.cmd', ['arg1']);
    assert.equal(rooted.command, 'D:\\WinRoot\\System32\\cmd.exe');
  } finally {
    Object.defineProperty(process, 'platform', { value: origPlatform });
    if (origComSpec === undefined) delete process.env.ComSpec;
    else process.env.ComSpec = origComSpec;
    if (origSystemRoot === undefined) delete process.env.SystemRoot;
    else process.env.SystemRoot = origSystemRoot;
  }
});

test('Windows .cmd/.bat arguments with metacharacters or crash payload are rejected', () => {
  const origPlatform = process.platform;
  Object.defineProperty(process, 'platform', { value: 'win32' });
  try {
    const script = 'C:\\Users\\test\\handler.cmd';
    for (const char of ['"', '&', '|', '<', '>', '%', '^', '!', '\r', '\n', '\0']) {
      const spec = buildSpawnSpec(script, [`arg${char}evil`]);
      assert.equal(spec.rejected, true, `argument containing ${JSON.stringify(char)} was not rejected`);
      assert.equal(spec.command, '');
      assert.deepEqual(spec.args, []);
    }
    const payload = JSON.stringify({ message: '"&echo CMD_INJECTED_PROOF&rem ' });
    for (const target of [script, 'C:\\Users\\test\\handler.bat']) {
      const spec = buildSpawnSpec(target, [payload]);
      assert.equal(spec.rejected, true, 'crash payload must not be quoted into cmd.exe arguments');
      assert.equal(spec.command, '');
      assert.deepEqual(spec.args, []);
    }
    // Safe arguments (including spaces and paths) still work.
    const safe = buildSpawnSpec(script, ['file with spaces.txt', '--flag=value']);
    assert.equal(safe.rejected, undefined);
    assert.ok(safe.args[3].includes('"file with spaces.txt"'));
  } finally {
    Object.defineProperty(process, 'platform', { value: origPlatform });
  }
});
