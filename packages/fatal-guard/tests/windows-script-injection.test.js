/**
 * Regression tests for the Windows `.cmd`/`.bat` route.
 *
 * `buildSpawnSpec` used to splice the untrusted JSON crash payload into a
 * `cmd.exe /d /s /c` command line. Quotes in the payload closed the quoted
 * argument early, so characters after them (`&`, `|`, `>`, `<`) executed as
 * cmd.exe syntax (RCE). Windows script arguments must be rejected, the payload
 * must travel through FATAL_PAYLOAD/FATAL_PAYLOAD_FILE, and cmd.exe must never
 * be resolved from a poisoned ComSpec.
 */
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { mkdtemp, readFile, rm, writeFile } = require('node:fs/promises');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');

const { buildSpawnSpec } = require('../src/lib/spawn-command');
const { run } = require('./helpers');

const PACKAGE_ROOT = path.join(__dirname, '..');
const WRAPPER = path.join(PACKAGE_ROOT, 'bin', 'fatal-guard.js');
const REGISTER = path.join(PACKAGE_ROOT, 'register.js');
const INJECTION_MARK = 'CMD_INJECTED_PROOF';
const PAYLOAD_WITH_INJECTION = JSON.stringify({
  message: `boom&echo ${INJECTION_MARK}&rem `,
});

function restoreEnv(name, value) {
  if (value === undefined) delete process.env[name];
  else process.env[name] = value;
}

async function writeCmdHandler(dir, outName, markerName) {
  const handler = path.join(dir, 'handler.cmd');
  await writeFile(handler, [
    '@echo off',
    'setlocal',
    `type "%FATAL_PAYLOAD_FILE%" > "${outName}"`,
    `echo ran>"${markerName}"`,
    'exit /b 0',
  ].join('\r\n') + '\r\n');
  return handler;
}

test('Windows .cmd/.bat payload arguments are rejected instead of quoted into cmd.exe', () => {
  const origPlatform = process.platform;
  const origComSpec = process.env.ComSpec;
  const origSystemRoot = process.env.SystemRoot;
  Object.defineProperty(process, 'platform', { value: 'win32' });
  try {
    process.env.SystemRoot = 'C:\\Windows';
    process.env.ComSpec = 'C:\\evil\\fake-cmd.exe';
    for (const ext of ['cmd', 'bat']) {
      const script = `C:\\Users\\test\\handler.${ext}`;
      const spec = buildSpawnSpec(script, [PAYLOAD_WITH_INJECTION]);
      assert.equal(spec.rejected, true, `${ext}: untrusted payload argument was accepted`);
      assert.equal(spec.command, '');
      assert.deepEqual(spec.args, []);
      if (!spec.rejected) {
        const spawned = spawnSync(spec.command, spec.args, { encoding: 'utf8' });
        assert.doesNotMatch(spawned.stdout || '', new RegExp(INJECTION_MARK));
      }
      const safe = buildSpawnSpec(script, ['arg1']);
      assert.equal(safe.rejected, undefined);
      assert.equal(safe.command, 'C:\\Windows\\System32\\cmd.exe');
    }
  } finally {
    Object.defineProperty(process, 'platform', { value: origPlatform });
    restoreEnv('ComSpec', origComSpec);
    restoreEnv('SystemRoot', origSystemRoot);
  }
});

test('Windows CLI delivers .cmd handler payload by env/file without command injection', {
  skip: process.platform !== 'win32',
}, async () => {
  const tmp = await mkdtemp(path.join(os.tmpdir(), 'fatal-guard-cmd-injection-'));
  try {
    const handler = await writeCmdHandler(tmp, 'payload-out.json', 'handler-ran.txt');
    const crashLine = `Error: boom&echo ${INJECTION_MARK}>cmd-injected-proof.txt&rem `;
    const result = await run(process.execPath, [
      WRAPPER, '--', process.execPath, '-e',
      `process.stderr.write(${JSON.stringify(crashLine)}); process.exit(1);`,
    ], {
      cwd: tmp,
      env: {
        ...process.env,
        FATAL_HANDLER: handler,
        FATAL_CRASH_OUT: path.join(tmp, 'crash.json'),
      },
    });
    assert.equal(result.code, 1, result.stderr);
    assert.ok(fs.existsSync(path.join(tmp, 'handler-ran.txt')), 'the .cmd handler never ran');
    assert.ok(
      !fs.existsSync(path.join(tmp, 'cmd-injected-proof.txt')),
      'the crash payload escaped into cmd.exe and executed',
    );
    assert.doesNotMatch(result.stdout, new RegExp(INJECTION_MARK));
    const payload = JSON.parse(await readFile(path.join(tmp, 'payload-out.json'), 'utf8'));
    assert.equal(payload.reason, 'process_crash');
    assert.match(payload.message, new RegExp(INJECTION_MARK));
  } finally {
    await rm(tmp, { recursive: true, force: true });
  }
});

test('Windows preload path delivers .cmd handler payload by env/file without command injection', {
  skip: process.platform !== 'win32',
}, async () => {
  const tmp = await mkdtemp(path.join(os.tmpdir(), 'fatal-guard-cmd-preload-'));
  try {
    const handler = await writeCmdHandler(tmp, 'payload-out.json', 'handler-ran.txt');
    const errorMessage = `boom&echo ${INJECTION_MARK}>cmd-injected-proof.txt&rem `;
    const result = await run(process.execPath, [
      '-r', REGISTER, '-e', `throw new Error(${JSON.stringify(errorMessage)});`,
    ], {
      cwd: tmp,
      env: {
        ...process.env,
        FATAL_HANDLER: handler,
        FATAL_CRASH_OUT: path.join(tmp, 'crash.json'),
      },
    });
    assert.equal(result.code, 1, result.stderr);
    assert.ok(fs.existsSync(path.join(tmp, 'handler-ran.txt')), 'the .cmd handler never ran');
    assert.ok(
      !fs.existsSync(path.join(tmp, 'cmd-injected-proof.txt')),
      'the crash payload escaped into cmd.exe and executed',
    );
    assert.doesNotMatch(result.stdout, new RegExp(INJECTION_MARK));
    const payload = JSON.parse(await readFile(path.join(tmp, 'payload-out.json'), 'utf8'));
    assert.equal(payload.reason, 'uncaught_exception');
    assert.match(payload.message, new RegExp(INJECTION_MARK));
  } finally {
    await rm(tmp, { recursive: true, force: true });
  }
});
