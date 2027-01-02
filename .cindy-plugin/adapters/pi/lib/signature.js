// High-confidence failure signature gate.
//
// The extension is an "auto lookup on real tool failures" hook, not a generic memory hook.
// Ordinary non-zero exits, empty output, and search tools that exit 1 with no matches must
// stay silent. Only failure text that matches a known high-confidence class is considered.

import { contentToText, cleanSingleLine, stripAnsi } from './text.js';

const MIN_FAILURE_TEXT_CHARS = 20;
const MAX_FRAGMENT_LINES = 4;

const CATEGORY_PATTERNS = {
  compile: [
    /\berror\[E\d{3,4}\]:/i,
    /\berror\s+TS\d{3,5}:/i,
    /\bTS\d{3,5}:/,
    /\b(?:SyntaxError|IndentationError|TabError):/,
    /\bcompilation failed\b/i,
    /\bcompile (?:error|failed)\b/i,
    /\bmake(?:\/\w+)?: \*\*\* .* Error \d+/,
    /\bcannot find symbol\b/i,
    /\bModuleNotFoundError:/,
    /\bImportError:/,
    /\bNo module named ['"]?/,
    /\bCannot find module ['"]/,
    /\bERR_MODULE_NOT_FOUND\b/,
  ],
  encoding: [
    /\bUnicode(?:Encode|Decode|Translate)Error\b/,
  ],
  dependency: [
    /\bCould not find a version that satisfies\b/i,
    /\bNo matching distribution found\b/i,
    /\bERESOLVE\b/,
    /\bunable to resolve dependency\b/i,
    /\bDependency resolution failed\b/i,
    /\bfailed to resolve dependencies\b/i,
    /\bCould not resolve\b.*\b(?:dependencies|dependency|package|module)\b/i,
    /\bERR_PNPM_.*RESOLVE\b/,
    /\bnpm ERR! code (?:ERESOLVE|ETARGET|E404)\b/,
  ],
  network_timeout: [
    /\bETIMEDOUT\b/,
    /\bECONNRESET\b/,
    /\bECONNREFUSED\b/,
    /\bENOTFOUND\b/,
    /\bEAI_AGAIN\b/,
    /\bUND_ERR_(?:CONNECT_TIMEOUT|HEADERS_TIMEOUT|BODY_TIMEOUT|SOCKET)\b/,
    /\bsocket hang up\b/i,
    /\bfetch failed\b/i,
    /\b(?:connection|request|read|connect)\s+timed out\b/i,
    /\bTimeoutError\b/,
    /\b(?:ReadTimeout|ConnectTimeout)\b/,
    /\bProxyError\b/,
    /\btunneling socket could not be established\b/i,
    /\b(?:504 Gateway Timeout|502 Bad Gateway|503 Service Unavailable)\b/i,
    /\bcertificate verify failed\b/i,
    /\bSSL(?:Error|_ERROR)\b/,
  ],
  permission: [
    /\bEACCES\b/,
    /\bEPERM\b/,
    /\bPermission denied\b/i,
    /\bAccess is denied\b/i,
    /\bpermission to .* denied\b/i,
  ],
  test_failure: [
    /^FAILED\s+\S+/,
    /^FAIL\s+\S+/,
    /\bTest Suites?:.*\bfailed\b/i,
    /\bTests?:\s*\d+ failed\b/i,
    /^\d+ failed(?:,\s*\d+ (?:passed|skipped))?$/i,
    /\bAssertionError\b/,
    /\bTests? failed\b/i,
    /^=+ FAILURES =+$/,
    /\bFAILED\s+\S+::\S+/,
    /\bnpm ERR! Test failed\b/,
  ],
};

const CATEGORY_ORDER = ['compile', 'encoding', 'dependency', 'network_timeout', 'permission', 'test_failure'];

function numericExitCode(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined;
}

export function getExitCode(event) {
  const sources = [
    event?.details,
    event?.structuredContent,
    event?.details?.result,
    event?.structuredContent?.result,
  ];
  for (const source of sources) {
    if (!source || typeof source !== 'object') continue;
    for (const key of ['exitCode', 'exit_code', 'code']) {
      const value = numericExitCode(source[key]);
      if (value !== undefined) return value;
    }
  }
  return undefined;
}

function hasFailureSignal(event) {
  if (event?.isError === true) return true;
  const exitCode = getExitCode(event);
  return typeof exitCode === 'number' && exitCode !== 0;
}

function pickErrorText(event) {
  const fromContent = stripAnsi(contentToText(event?.content));
  if (fromContent.trim().length >= MIN_FAILURE_TEXT_CHARS) return fromContent;

  // A few tools put the useful message in details instead of content. Only string fields
  // are considered; never serialize an arbitrary details object into the outbound query.
  const details = event?.details;
  if (details && typeof details === 'object') {
    for (const key of ['error', 'message', 'stderr', 'output']) {
      const value = details[key];
      if (typeof value === 'string' && value.trim().length >= MIN_FAILURE_TEXT_CHARS) {
        return stripAnsi(value);
      }
    }
  }
  return fromContent;
}

function classifyText(text) {
  const lines = text
    .replace(/\r\n?/g, '\n')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

  for (const category of CATEGORY_ORDER) {
    const patterns = CATEGORY_PATTERNS[category];
    const matched = lines.filter((line) => patterns.some((pattern) => pattern.test(line)));
    if (matched.length === 0) continue;

    let selected = matched.slice(0, MAX_FRAGMENT_LINES);
    if (selected.length === 1) {
      const index = lines.indexOf(selected[0]);
      const next = lines[index + 1];
      if (next && next.length <= 200 && !selected.includes(next)) {
        selected = selected.concat(next);
      }
    }
    return {
      category,
      fragment: cleanSingleLine(selected.join(' ')),
    };
  }
  return null;
}

/**
 * @param {object} event ToolResultEvent-shaped object.
 * @returns {{category:string, fragment:string, signature:string, exitCode?:number}|null}
 */
export function classifyFailure(event) {
  if (!event || typeof event !== 'object') return null;
  if (!hasFailureSignal(event)) return null;

  const text = pickErrorText(event);
  if (text.trim().length < MIN_FAILURE_TEXT_CHARS) return null;

  const classified = classifyText(text);
  if (!classified) return null;

  const fragment = classified.fragment;
  if (!fragment || fragment.length < MIN_FAILURE_TEXT_CHARS) return null;

  // This signature is an in-memory identifier only. The cache module stores only its SHA-256
  // hash on disk, never this string (which may still contain error details before redaction).
  const signature = `${classified.category}|${cleanSingleLine(fragment).toLowerCase().slice(0, 200)}`;
  return {
    category: classified.category,
    fragment,
    signature,
    exitCode: getExitCode(event),
  };
}
