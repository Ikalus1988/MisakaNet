// Pre-execution high-risk command classifier. Pure, offline, and deliberately narrow: only
// commands that can delete data, rewrite history, destroy infrastructure, publish, or pipe
// remote scripts into a shell are considered. Ordinary test/build/read commands never match.
//
// Matching is lexical and conservative; a match only triggers a bounded MisakaNet lookup in
// runtime.js. A lesson is surfaced only when its title/summary also overlaps meaningfully
// with the command, so unrelated search hits never block execution.

import { cleanSingleLine, stripAnsi } from './text.js';

const MAX_COMMAND_CHARS = 8000;

const RISK_RULES = [
  {
    id: 'destructive_delete',
    label: 'recursive delete',
    patterns: [
      /\brm\s+(?:-[A-Za-z]*[rR][A-Za-z]*|--recursive\b)(?:\s|$)/i,
      /\bRemove-Item\b[^\n]*-Recurse\b/i,
      /\b(?:del|rd|rmdir)\b[^\n]*\/s\b/i,
      /\bfind\b[^\n]*\s-(?:delete|exec\s+rm)\b/i,
    ],
  },
  {
    id: 'git_destructive',
    label: 'destructive git operation',
    patterns: [
      /\bgit\b[^\n]*\bpush\b[^\n]*(?:--force(?:-with-lease)?\b|(?:^|\s)-f(?:\s|$))/i,
      /\bgit\s+(?:reset\s+--hard\b|clean\s+-[A-Za-z]*[fd][A-Za-z]*\b|branch\s+-D\b)/i,
      /\bgit\b[^\n]*\b(?:checkout|restore)\b[^\n]*(?:--\s+)?\.(?:\s|$)/i,
      /\bgit\s+tag\s+-f\b/i,
    ],
  },
  {
    id: 'database_destructive',
    label: 'destructive database operation',
    patterns: [
      /\bDROP\s+(?:TABLE|DATABASE|SCHEMA|INDEX)\b/i,
      /\bTRUNCATE\s+(?:TABLE\s+)?[A-Za-z_]/i,
      /\bDELETE\s+FROM\b(?![^;\n]*\bWHERE\b)/i,
      /\b(?:prisma\s+migrate\s+reset|alembic\s+downgrade|manage\.py\s+(?:migrate|flush)|wrangler\s+d1\s+execute\b[^\n]*(?:DROP|DELETE|TRUNCATE)\b)/i,
    ],
  },
  {
    id: 'infrastructure_destructive',
    label: 'destructive infrastructure operation',
    patterns: [
      /\bterraform\s+(?:destroy|apply)\b/i,
      /\bkubectl\s+(?:delete|drain|cordon)\b/i,
      /\bhelm\s+(?:uninstall|delete)\b/i,
      /\bdocker\s+(?:system\s+prune|volume\s+(?:rm|prune)|rm\b[^\n]*-f)/i,
      /\b(?:aws|gcloud|az)\b[^\n]*\b(?:delete|destroy|terminate)\b/i,
      /\b(?:shutdown|reboot|poweroff)\b/i,
      /\bsystemctl\s+(?:stop|disable|mask)\b/i,
    ],
  },
  {
    id: 'publish_or_deploy',
    label: 'publish or deploy',
    patterns: [
      /\b(?:npm|cargo|gem|twine|poetry|uv)\b[^\n]*\b(?:publish|upload|push)\b/i,
      /\b(?:wrangler|vercel|netlify|fly|firebase)\b[^\n]*\b(?:deploy|publish|release)\b/i,
      /\bdocker\s+push\b/i,
      /\bgh\s+release\s+create\b/i,
      /\bgit\s+push\s+--tags\b/i,
    ],
  },
  {
    id: 'disk_or_remote_code',
    label: 'disk overwrite or remote code execution',
    patterns: [
      /\bdd\b[^\n]*\bof=\/dev\//i,
      /\bmkfs(?:\.\w+)?\b/i,
      /\bchmod\s+-R\s+777\b|\bchown\s+-R\b/i,
      /\b(?:curl|wget)\b[^\n]*\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b/i,
      /\bInvoke-Expression\b/i,
    ],
  },
];

// Segments whose leading command only reads/prints/commits text are not shell actions. This
// keeps `git commit -m "rm -rf cleanup"` or `grep 'DROP TABLE' docs/` from triggering a lookup.
const BENIGN_LEADER = /^(?:echo|printf|grep|rg|ag|cat|head|tail|less|more|sed\s+-n|awk|git\s+(?:commit|log|show|diff|status|add|branch\s+--list))\b/i;

const STOP_TOKENS = new Set([
  'the', 'and', 'for', 'with', 'from', 'into', 'that', 'this', 'then', 'else',
  'not', 'but', 'are', 'was', 'were', 'will', 'would', 'should', 'could',
  'have', 'has', 'had', 'can', 'may', 'might', 'must', 'all', 'any', 'out',
  'off', 'over', 'under', 'about', 'when', 'where', 'which', 'while', 'after',
  'before', 'only', 'also', 'just', 'more', 'most', 'less', 'than', 'too',
  'very', 'via', 'per', 'use', 'using', 'make', 'run', 'not', 'true', 'false',
]);

/** Split on shell statement separators while respecting single/double quotes. */
function splitSegments(text) {
  const segments = [];
  let start = 0;
  let quote = null;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quote) {
      if (ch === '\\' && quote === '"' && i + 1 < text.length) {
        i += 1;
        continue;
      }
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (ch === ';' || ch === '\n' || ch === '\r') {
      segments.push(text.slice(start, i));
      start = i + 1;
      continue;
    }
    if ((ch === '&' && text[i + 1] === '&') || (ch === '|' && text[i + 1] === '|')) {
      segments.push(text.slice(start, i));
      i += 1;
      start = i + 1;
    }
  }
  segments.push(text.slice(start));
  return segments.map((segment) => segment.trim()).filter(Boolean);
}

function extractCommand(event) {
  if (!event || typeof event !== 'object') return '';
  const input = event.input;
  if (!input || typeof input !== 'object') return '';
  for (const key of ['command', 'cmd', 'script']) {
    if (typeof input[key] === 'string' && input[key].trim()) return input[key];
  }
  return '';
}

function isShellWrapper(segment) {
  return /^\s*(?:sudo\s+)?(?:(?:ba|z|da|k)?sh|pwsh|powershell|cmd(?:\.exe)?)\b[^\n]*(?:\s-c(?:\s|$)|\s-Command\b|\s\/c\b)/i.test(segment);
}

/** Remove quoted argument data for ordinary commands; keep wrapper scripts (bash -c "..."). */
function matchableText(segment) {
  if (isShellWrapper(segment)) return segment;
  return segment.replace(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/g, ' ');
}

/**
 * @param {object} event Pi tool_call event ({toolName, toolCallId, input}).
 * @returns {{category:string,label:string,fragment:string,command:string,toolName:string}|null}
 */
export function classifyRisk(event) {
  const raw = extractCommand(event);
  if (!raw) return null;
  const command = stripAnsi(raw).trim().slice(0, MAX_COMMAND_CHARS);
  if (!command) return null;
  const segments = splitSegments(command)
    .filter((segment) => !BENIGN_LEADER.test(segment));
  if (!segments.length) return null;

  for (const rule of RISK_RULES) {
    for (const segment of segments) {
      const candidate = matchableText(segment);
      for (const pattern of rule.patterns) {
        pattern.lastIndex = 0;
        const match = pattern.exec(candidate);
        if (!match) continue;
        return {
          category: rule.id,
          label: rule.label,
          fragment: cleanSingleLine(match[0], 200),
          command,
          toolName: cleanSingleLine(event.toolName || '', 80),
        };
      }
    }
  }
  return null;
}

function riskTokens(text, stopTokens = STOP_TOKENS, options = {}) {
  const tokens = new Set();
  let cleaned = String(text ?? '')
    .toLowerCase()
    .replace(/<redacted:[^>]{1,128}>/g, ' ')
    .replace(/\[redacted:[^\]]{1,128}\]/g, ' ');
  // `git push -f` is semantically `--force`; expand the short flag for relevance checks only so
  // a lesson titled "...Force Push" matches without lowering the two-token threshold.
  if (options.expandFlags) cleaned = cleaned.replace(/(^|[\s;])-f(?=[\s;]|$)/g, '$1 force');
  for (const match of cleaned.matchAll(/[a-z][a-z0-9_]{2,30}/g)) {
    const token = match[0];
    if (!stopTokens.has(token)) tokens.add(token);
  }
  return tokens;
}

/**
 * True only when the returned lesson shares at least two meaningful tokens with the command.
 * This is the guard against surfacing an unrelated keyword hit as a blocking warning.
 */
export function isRiskLessonRelevant(query, lesson) {
  if (!lesson || typeof lesson !== 'object') return false;
  const queryTokens = riskTokens(query, STOP_TOKENS, { expandFlags: true });
  if (queryTokens.size < 2) return false;
  const lessonTokens = riskTokens(`${lesson.title || ''} ${lesson.gist || ''}`);
  let shared = 0;
  for (const token of queryTokens) {
    if (lessonTokens.has(token)) shared += 1;
  }
  return shared >= 2;
}

// Failure queries carry routine delivery noise (`error`, `command exited with code 1`, `Cannot
// find module`, `Require stack:`). Ignore those so an unrelated hit cannot pass the relevance
// gate just because both strings contain the word "error" — but keep real technical tokens
// (ModuleNotFoundError, TS2322, EACCES, ETIMEDOUT, ...) so a relevant lesson still matches.
const FAILURE_STOP_TOKENS = new Set([
  ...STOP_TOKENS,
  'error', 'errors', 'failed', 'fail', 'failure', 'command', 'exited', 'exit', 'code',
  'named', 'cannot', 'find', 'found', 'module', 'require', 'stack', 'traceback',
  'line', 'file', 'files', 'output', 'exception', 'message',
  // Generic encoding words are routine query noise ("can't encode character"); a real encoding
  // match must come from concrete codec evidence (see the encoding narrow gate below).
  'encode', 'encoding', 'decode', 'decoding',
]);

// Concrete encoding evidence for the cross-language narrow gate below. Generic words like
// `encode`/`encoding` are deliberately absent: on their own they must never qualify a lesson
// (URL/base64/JSON encoding lessons are unrelated to a console Unicode codec failure).
const ENCODING_EVIDENCE_PATTERNS = [
  /\bUnicode(?:Encode|Decode|Translate)Error\b/i,
  /\bgbk\b/i,
  /\bcp(?:936|950|932|949|125[0-8]|437|850)\b/i,
  /\butf-?8\b/i,
  /\bcodec\b/i,
  /\breconfigure\b/i,
  /\bPYTHONIOENCODING\b/i,
  /\bsys\.std(?:out|err)\b/i,
];

function hasConcreteEncodingEvidence(text) {
  const value = String(text ?? '');
  return ENCODING_EVIDENCE_PATTERNS.some((pattern) => pattern.test(value));
}

/**
 * Failure auto-injection relevance gate: require at least one meaningful technical token in
 * common between the redacted failure query and the lesson title/gist. Calibrated on real runs:
 * ModuleNotFoundError + Python lesson shares `modulenotfounderror`; a missing left-pad module
 * shares nothing with an npm registry TLS lesson, so the latter is no longer injected.
 *
 * Cross-language encoding failure gate (third argument is the classification category; callers
 * that only pass query+lesson keep the original token-overlap behavior): a Chinese lesson can
 * describe a GBK/UTF-8 console failure using none of the English error tokens that appear in
 * the query. Only for `category === 'encoding'` do we additionally accept a lesson when both
 * the query and the lesson evidence (title/gist/id) contain concrete encoding evidence.
 */
export function isFailureLessonRelevant(query, lesson, category) {
  if (!lesson || typeof lesson !== 'object') return false;
  const queryTokens = riskTokens(query, FAILURE_STOP_TOKENS);
  if (queryTokens.size > 0) {
    const lessonTokens = riskTokens(`${lesson.title || ''} ${lesson.gist || ''}`, FAILURE_STOP_TOKENS);
    for (const token of queryTokens) {
      if (lessonTokens.has(token)) return true;
    }
  }
  if (category !== 'encoding') return false;
  if (!hasConcreteEncodingEvidence(query)) return false;
  const lessonEvidence = `${lesson.title || ''} ${lesson.gist || ''} ${lesson.id || ''}`;
  return hasConcreteEncodingEvidence(lessonEvidence);
}
