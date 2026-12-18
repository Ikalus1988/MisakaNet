/**
 * Build a shell-free child-process invocation for Unix and Windows.
 *
 * Windows `.cmd`/`.bat` files are not directly executable with CreateProcess.
 * Routing only those extensions through the fixed SystemRoot cmd.exe keeps
 * normal commands on the safe direct-spawn path while preserving PATH lookup
 * for PowerShell/cmd workflows used by the CLI. Windows script arguments that
 * contain cmd.exe metacharacters are rejected, never quoted into the command
 * line.
 *
 * Security (CodeQL js/shell-command-injection-from-environment):
 * the `command` may originate from an env var (FATAL_HANDLER). We reject any
 * command containing shell metacharacters before it can reach a shell
 * interpreter, so the env-derived value is never an "uncontrolled command".
 */

const fs = require('node:fs');
const path = require('node:path');

const SHELL_METACHARS = /[;&|<>$`(){}%^"!]|\x00|\r|\n/;
// `.cmd`/`.bat` handlers are invoked as one command line through cmd.exe.
// Any metacharacter in an argument can break out of the quoting and execute
// commands, so Windows script arguments are rejected rather than quoted.
const WINDOWS_SCRIPT_ARG_METACHARS = /["&|<>^%!()]|\x00|\r|\n/;
// A shell interpreter invoked with arguments (spaces) is itself a shell sink:
// `cmd /c evil`, `sh -c evil`, `bash -c evil` would execute arbitrary commands
// even though they contain no metacharacters. Reject those too.
const SHELL_INTERPRETERS = /^(?:cmd(?:\.exe)?|sh|bash|zsh|dash|ksh|powershell(?:\.exe)?|pwsh(?:\.exe)?|python|python3|node|perl|ruby)\b/i;

/**
 * How long a handler may run before it is killed.
 *
 * One budget for the whole package (#3645): the CLI wrapper used 1000 ms while
 * the in-process path used 5000 ms, so the same handler was cut off on Windows
 * depending on how the program was started. A handler that searches the network
 * and writes a draft lesson needs seconds, not one.
 */
const HANDLER_TIMEOUT_MS = 5000;

function quoteWindowsArg(value) {
  const text = String(value);
  if (!/[\s"&|<>^%!()]/.test(text)) return text;
  const escaped = text.replace(/["^%!]/g, (match) => (match === '%' ? '^%' : `^${match}`));
  return `"${escaped}"`;
}

/**
 * Validate a handler command. Returns the command unchanged if safe, or null
 * if it contains shell metacharacters or is a shell interpreter invoked with
 * arguments (which would let an env-derived value smuggle a shell command
 * through the win32 cmd.exe wrapper).
 * @param {string} command
 * @returns {string|null}
 */
function sanitizeCommand(command) {
  if (typeof command !== 'string' || !command.trim()) return null;
  if (command.trim() !== command) return null;           // no leading/trailing whitespace tricks
  if (command.startsWith('-')) return null;               // no option injection
  if (SHELL_METACHARS.test(command)) return null;         // no shell metacharacters
  if (/\s/.test(command) && SHELL_INTERPRETERS.test(command)) return null;
  return command;
}

/**
 * Is this an existing regular file?
 *
 * @param {string} value
 * @returns {boolean}
 */
function isExistingFile(value) {
  try {
    return fs.statSync(value).isFile();
  } catch (_) {
    return false;
  }
}

/**
 * Split a string into tokens, honouring quotes and backslash escapes.
 *
 * @param {string} value
 * @returns {string[]}
 */
function tokenize(value) {
  const isWindows = process.platform === 'win32';
  const parts = [];
  let part = '';
  let quote = '';
  let escaped = false;
  for (const char of value) {
    if (escaped) {
      part += char;
      escaped = false;
    } else if (char === '\\' && !isWindows) {
      escaped = true;
    } else if (quote) {
      if (char === quote) quote = '';
      else part += char;
    } else if (char === '"' || char === "'") {
      quote = char;
    } else if (/\s/.test(char)) {
      if (part) {
        parts.push(part);
        part = '';
      }
    } else {
      part += char;
    }
  }
  if (escaped) part += '\\';
  if (quote) throw new Error('unterminated quote in FATAL_HANDLER');
  if (part) parts.push(part);
  return parts;
}

/**
 * Split a handler command string into program + arguments without a shell.
 *
 * `FATAL_HANDLER` is documented in both forms — `/usr/bin/logger` and
 * `node /opt/bin/handler.js` — so the string has to be tokenized before it is
 * spawned. This mirrors what the CLI wrapper has always done; the in-process
 * path passed the raw string to `sanitizeCommand`, which refused anything with
 * a space (`node /opt/bin/handler.js` looks like a shell interpreter with
 * arguments) and silently dropped the report (#3645).
 *
 * A program path that contains spaces is one program, not two tokens:
 * `C:\Program Files\nodejs\node.exe` is the ordinary Windows node path, and
 * splitting it produced a program that does not exist — a failure with no
 * error message at all. So when the first token is not a file, the longest
 * prefix whose joined path *is* a file becomes the program. Quoting works
 * too (`"C:\Program Files\nodejs\node.exe"` is one token already).
 *
 * The tokens are still validated afterwards: `sanitizeCommand` sees the program
 * only, and the spawn is always `shell: false`, so no token reaches a shell.
 * The file check cannot loosen that — a program that is not an existing file
 * is never merged, and a merged program is still handed to `sanitizeCommand`.
 *
 * On Windows, backslashes are path separators (not escape characters).
 *
 * @param {string} value
 * @returns {string[]}
 */
function splitCommand(value) {
  const parts = tokenize(value);
  if (parts.length < 2) return parts;
  if (isExistingFile(parts[0])) return parts;
  for (let end = parts.length; end > 1; end -= 1) {
    const candidate = parts.slice(0, end).join(' ');
    if (isExistingFile(candidate)) {
      return [candidate, ...parts.slice(end)];
    }
  }
  return parts;
}

function isWindowsScriptCommand(command) {
  return process.platform === 'win32' && /\.(?:cmd|bat)$/i.test(String(command));
}

function fixedComSpec() {
  // Never trust ComSpec: it is an environment variable an attacker can point
  // at an arbitrary executable. Resolve cmd.exe from the Windows directory.
  return path.win32.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'cmd.exe');
}

function buildSpawnSpec(command, args = []) {
  const safe = sanitizeCommand(command);
  if (safe === null) {
    return { command: '', args: [], options: {}, rejected: true };
  }
  if (!isWindowsScriptCommand(safe)) {
    return { command: safe, args, options: {} };
  }
  if (!Array.isArray(args) || args.some((arg) => (
    typeof arg !== 'string' || WINDOWS_SCRIPT_ARG_METACHARS.test(arg)
  ))) {
    return { command: '', args: [], options: {}, rejected: true };
  }
  const shellCommand = [safe, ...args].map(quoteWindowsArg).join(' ');
  return {
    command: fixedComSpec(),
    args: ['/d', '/s', '/c', shellCommand],
    options: { windowsHide: true },
  };
}

module.exports = {
  buildSpawnSpec,
  fixedComSpec,
  isWindowsScriptCommand,
  quoteWindowsArg,
  sanitizeCommand,
  splitCommand,
  HANDLER_TIMEOUT_MS,
};
