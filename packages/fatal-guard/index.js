#!/usr/bin/env node
/**
 * @misaka-net/fatal-guard
 *
 * Zero-dependency non-invasive fatal error guard.
 *
 * This module exports:
 *   - buildPayload(reason)  — Build a 4-field JSON payload
 *   - runHandler(reason)    — Fire the external handler (if FATAL_HANDLER is set)
 *   - FatalPayload          — Type signature (JSDoc)
 *
 * For automatic hook registration, use:
 *   node -r @misaka-net/fatal-guard/register ./app.js
 *
 * Or import and attach manually:
 *   const { runHandler } = require('@misaka-net/fatal-guard');
 *   process.on('uncaughtException', (err) => runHandler('uncaught_exception'));
 */

const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { redact } = require('./src/lib/redact');
const {
  buildSpawnSpec,
  isWindowsScriptCommand,
  splitCommand,
  HANDLER_TIMEOUT_MS,
} = require('./src/lib/spawn-command');

/**
 * @typedef {Object} FatalPayload
 * @property {number} schemaVersion — Payload format version (always 1)
 * @property {string} reason — "uncaught_exception" | "unhandled_rejection" | "exit_code"
 * @property {string} timestamp — ISO 8601 timestamp
 * @property {number} pid — Process ID
 * @property {string} [errorName] — Error constructor name (v0.3+)
 * @property {string} [message] — Redacted error message (v0.3+)
 * @property {string} [stackSnippet] — Redacted stack trace snippet (v0.3+)
 * @property {number} [exit_code] — Process exit code (#3645)
 */

/**
 * Build a JSON payload string with diagnostic fields.
 * @param {string} reason
 * @param {Error|string} [error] — optional error object or message
 * @param {number} [exitCode] — optional process exit code (adds `exit_code`)
 * @returns {string}
 */
function buildPayload(reason, error, exitCode) {
  const payload = {
    schemaVersion: 1,
    reason,
    timestamp: new Date().toISOString(),
    pid: process.pid,
  };

  if (error) {
    const err = typeof error === 'string' ? { message: error } : error;
    payload.errorName = err.name || 'Error';
    payload.message = redact(String(err.message || '').slice(0, 500)).slice(0, 500);
    if (err.stack) {
      payload.stackSnippet = redact(String(err.stack).slice(0, 1000)).slice(0, 1000);
    }
  }

  if (exitCode !== undefined && exitCode !== null) {
    payload.exit_code = exitCode;
  }

  return JSON.stringify(payload);
}

/**
 * Fire-and-forget external handler invocation.
 * Reads FATAL_HANDLER env var (or fallback chain), spawns with JSON payload as argv[1].
 * Never throws. Never blocks shutdown.
 *
 * @param {string} reason
 * @param {Error|string} [error] — optional error object for diagnostic payload
 * @param {string} [customPayload] — optional pre-built JSON payload (wrapper mode passes extra fields)
 */
function runHandler(reason, error, customPayload) {
  const handler = (
    process.env.FATAL_HANDLER ||
    process.env.MISAKANET_ERROR_HANDLER ||
    process.env.VITE_ERROR_HANDLER ||
    process.env.E2B_ERROR_HANDLER ||
    process.env.OPENCLAW_ERROR_HANDLER ||
    ''
  ).trim();
  if (!handler) return;

  try {
    const payload = customPayload || buildPayload(reason, error);
    let handlerArgs = [];
    if (process.env.FATAL_HANDLER_ARGS) {
      try {
        const parsed = JSON.parse(process.env.FATAL_HANDLER_ARGS);
        if (Array.isArray(parsed) && parsed.every((arg) => typeof arg === 'string')) {
          handlerArgs = parsed;
        }
      } catch (_) {}
    }
    // `FATAL_HANDLER` may carry the program *and* its arguments
    // ("node /opt/bin/handler.js"). Tokenizing it here — the way the CLI
    // wrapper always has — is what keeps that form from being rejected as a
    // shell interpreter with arguments, which dropped the report silently
    // (#3645). The payload is the last argv entry except for Windows
    // `.cmd`/`.bat` handlers, which get it through the environment instead.
    const [command, ...commandArgs] = splitCommand(handler);
    if (!command) return;
    // A `.cmd`/`.bat` handler runs through cmd.exe, which cannot carry a JSON
    // payload (quotes, `&`, `%`) through its command line safely. Deliver the
    // payload through FATAL_PAYLOAD and FATAL_PAYLOAD_FILE instead and keep
    // untrusted bytes out of the cmd.exe argument string.
    const payloadArg = isWindowsScriptCommand(command) ? [] : [payload];
    const invocation = buildSpawnSpec(command, [...commandArgs, ...handlerArgs, ...payloadArg]);
    // Default to non-blocking detached/unref on POSIX so handlers can finish
    // after process.exit(). On Windows the parent kills the job object on
    // exit, so we must block until the handler finishes via spawnSync (matches
    // bin/fatal-guard.js). Without this, the handler dies with `process.exit()`
    // and never writes the tombstone (#1373 problem 4).
    if (process.platform === 'win32') {
      // sanitizeCommand rejects shell metacharacters before any spawn, so the
      // env-derived FATAL_HANDLER can never smuggle a shell command. shell:
      // false is a literal at the call site (CodeQL sees a non-shell spawn).
      if (invocation.rejected) return;
      // mkdtemp (not a fixed-name tmp file) — CodeQL js/insecure-temporary-file.
      let payloadTmp = path.join(os.tmpdir(), `fatal-guard-${process.pid}.json`);
      let payloadDir = "";
      try {
        payloadDir = fs.mkdtempSync(path.join(os.tmpdir(), "fatal-guard-"));
        payloadTmp = path.join(payloadDir, "payload.json");
        fs.writeFileSync(payloadTmp, payload);
      } catch (_) {}
      spawnSync(invocation.command, invocation.args, {
        timeout: HANDLER_TIMEOUT_MS,
        stdio: 'ignore',
        shell: false,
        env: {
          ...process.env,
          // Avoid UnicodeEncodeError on Windows cp1252 when the handler is a
          // Python script that prints the tombstone. PYTHONIOENCODING=utf-8
          // forces UTF-8 stdio regardless of the active code page (#1373
          // problem 3).
          PYTHONIOENCODING: 'utf-8',
          FATAL_PAYLOAD_FILE: payloadTmp,
          FATAL_PAYLOAD: payload,
        },
        ...invocation.options,
      });
    } else {
      // sanitizeCommand rejects shell metacharacters before any spawn; shell:
      // false is a literal here so CodeQL does not treat this as a shell sink.
      if (invocation.rejected) return;
      const child = spawn(invocation.command, invocation.args, {
        stdio: 'ignore',
        detached: true,
        shell: false,
        env: {
          ...process.env,
          PYTHONIOENCODING: 'utf-8',
        },
        ...invocation.options,
      });
      child.on('error', () => {});
      child.unref();
    }
  } catch (_) {}
}

module.exports = { buildPayload, runHandler };
