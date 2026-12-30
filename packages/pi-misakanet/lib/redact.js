// Fail-closed redaction for outbound search queries.
//
// Only a short, redacted error fragment leaves the machine. The same sanitizer is used by
// the automatic tool_result hook and by the manual /misakanet command, and the client applies
// a final residue check before calling fetch().

import { homedir } from 'node:os';
import { stripAnsi } from './text.js';

const DEFAULT_MIN_QUERY_CHARS = 20;
const DEFAULT_MAX_QUERY_CHARS = 280;

function escapeRegExp(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Strip trailing slashes without a regex: `/[...]+$/` is polynomial on a long run of them. */
function stripTrailingSlashes(value) {
  let end = value.length;
  while (end > 0 && (value[end - 1] === '/' || value[end - 1] === '\\')) end -= 1;
  return value.slice(0, end);
}

function uniqueHomeDirs(candidates) {
  const dirs = [];
  for (const candidate of candidates) {
    const raw = stripTrailingSlashes(String(candidate || '').trim());
    if (!raw) continue;
    if (dirs.some((existing) => existing.toLowerCase() === raw.toLowerCase())) continue;
    dirs.push(raw);
  }
  return dirs;
}

function resolveHomeDirs(options = {}) {
  const env = options.env || process.env || {};
  return uniqueHomeDirs([
    options.homeDir,
    env.HOME,
    env.USERPROFILE,
    env.HOMEDRIVE && env.HOMEPATH ? `${env.HOMEDRIVE}${env.HOMEPATH}` : '',
    homedir(),
  ]);
}

function homePathVariants(homeDir) {
  const variants = new Set();
  if (!homeDir) return [];
  const raw = stripTrailingSlashes(String(homeDir));
  if (!raw) return [];
  variants.add(raw);
  variants.add(raw.replace(/\\/g, '/'));
  variants.add(raw.replace(/\//g, '\\'));
  variants.add(raw.replace(/\\/g, '\\\\'));
  if (/^[A-Za-z]:[\\/]/.test(raw)) {
    const slash = raw[0].toLowerCase();
    const rest = raw.slice(2).replace(/\\/g, '/');
    variants.add(`/${slash}${rest.startsWith('/') ? rest : `/${rest}`}`);
  }
  return [...variants].filter(Boolean).sort((a, b) => b.length - a.length);
}

function allHomeVariants(options = {}) {
  const variants = new Set();
  for (const dir of resolveHomeDirs(options)) {
    for (const variant of homePathVariants(dir)) variants.add(variant);
  }
  return [...variants].filter(Boolean).sort((a, b) => b.length - a.length);
}

function replaceHomePaths(text, options = {}) {
  let out = text;
  for (const variant of allHomeVariants(options)) {
    out = out.replace(new RegExp(escapeRegExp(variant), 'gi'), '<HOME>');
  }
  // Fold any tail of the matched home path into the placeholder (project/file names in the
  // user's home are not needed to retrieve an error lesson).
  out = out.replace(/<HOME>(?:[\\/][^\s'",;:!?()[\]{}]*)+/g, '<HOME>');
  // Other users' home directories and any remaining home-like absolute paths.
  out = out.replace(
    /(?<![A-Za-z0-9_:/~.-])(?:file:\/\/)?(?:[A-Za-z]:[\\/]Users[\\/][^\\/\s'"]+|\/(?:Users|home|root)\/[^/\s'"]+)(?:[\\/][^\s'"<>|,;:!?()[\]{}]*)?/gi,
    '<REDACTED:path>',
  );
  return out;
}

function isPlaceholderValue(value) {
  return /^(?:<HOME>|\*+|[<[][A-Za-z_:-]+(?:[>\]]|$))/i.test(String(value || ''));
}

function isPrivateHost(host) {
  const h = String(host || '').replace(/^\[|\]$/g, '').trim().toLowerCase();
  if (!h) return true;
  if (h === 'localhost' || h === '0.0.0.0' || h === '::1') return true;
  if (/^(?:10\.\d{1,3}|127\.\d{1,3}|169\.254|192\.168|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}$/.test(h)) return true;
  if (/(?:^|\.)(?:local|internal|lan|corp|intranet|home|localdomain)$/.test(h)) return true;
  if (!h.includes('.') && !h.includes(':')) return true; // single-label internal host
  return false;
}

const SECRET_RULES = [
  {
    pattern: /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----/g,
    replacement: '[REDACTED:private_key]',
  },
  {
    pattern: /(?<![A-Za-z0-9])(?:Bearer|Basic)\s+[A-Za-z0-9\-._~+/]{6,}=*/gi,
    replacement: '[REDACTED:bearer_token]',
  },
  {
    pattern: /(?<![A-Za-z0-9])(?:Authorization|Proxy-Authorization)\s*[:=]\s*[^\s,;]+/gi,
    replacement: '[REDACTED:auth_header]',
  },
  {
    pattern: /(?<![A-Za-z0-9])(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{10,}/g,
    replacement: '[REDACTED:github_token]',
  },
  {
    pattern: /(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{20,}/g,
    replacement: '[REDACTED:github_token]',
  },
  {
    pattern: /(?<![A-Za-z0-9])npm_[A-Za-z0-9]{20,}/g,
    replacement: '[REDACTED:npm_token]',
  },
  {
    pattern: /(?<![A-Za-z0-9])mcp_[A-Za-z0-9_-]{16,}/g,
    replacement: '[REDACTED:mcp_token]',
  },
  {
    pattern: /(?<![A-Za-z0-9])(?:sk|pk|rk|ak)[_-][A-Za-z0-9_-]{16,}/g,
    replacement: '[REDACTED:api_key]',
  },
  {
    pattern: /(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}/g,
    replacement: '[REDACTED:aws_key]',
  },
  {
    pattern: /(?<![A-Za-z0-9])xox[baprs]-[A-Za-z0-9-]{10,}/g,
    replacement: '[REDACTED:slack_token]',
  },
  {
    pattern: /(?<![A-Za-z0-9])eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}/g,
    replacement: '[REDACTED:jwt]',
  },
  {
    pattern: /(\b[a-z][a-z0-9+.-]*:\/\/)[^/\s:@]*:[^/\s@]+@/gi,
    replacement: '$1[REDACTED:userinfo]@',
  },
];

// Keys may be quoted (JSON `"password": "…"` / YAML `'token': …`), values may be quoted
// strings that contain spaces, and separators keep their whitespace so redaction does not
// rewrite surrounding syntax. Both `redactText` and `hasSensitiveResidue` share this pattern.
const GENERIC_KEY_VALUE = /(?<![A-Za-z0-9])(["']?)((?:api[_-]?key|apikey|access[_-]?token|auth[_-]?token|refresh[_-]?token|client[_-]?secret|secret|token|password|passwd|pwd|credential(?:s)?))\1(\s*[:=]\s*)(?:"([^"\r\n]*)"|'([^'\r\n]*)'|([^\s"'&,;\r\n]+))/gi;

// Space/`=`-separated CLI credential arguments (`--password hunter2`, `-p secret`,
// `--api-key=…`), mirrored from the Cindy plugin's `credential_arg` rule.
const CREDENTIAL_ARG = /(?<![A-Za-z0-9_-])(--?(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?token|auth[_-]?token|refresh[_-]?token|client[_-]?secret|access[_-]?key|private[_-]?key|credential(?:s)?)|-[pP])(\s*=\s*|\s+)(?:"([^"\r\n]*)"|'([^'\r\n]*)'|([^\s"'`\r\n]{4,}))/gi;

const URL_CREDENTIAL = /(\b[a-z][a-z0-9+.-]*:\/\/)([^/\s:@]*):([^/\s@]+)@/gi;

function selectedValue(quoted, single, bare) {
  if (quoted !== undefined) return { value: quoted, quote: '"' };
  if (single !== undefined) return { value: single, quote: "'" };
  return { value: bare ?? '', quote: '' };
}

function replaceGenericKeyValue(text) {
  return text.replace(GENERIC_KEY_VALUE, (match, keyQuote, key, sep, quoted, single, bare) => {
    const { value, quote } = selectedValue(quoted, single, bare);
    if (!value || isPlaceholderValue(value)) return match;
    return `${keyQuote}${key}${keyQuote}${sep}${quote}[REDACTED:secret]${quote}`;
  });
}

function replaceCredentialArgs(text) {
  return text.replace(CREDENTIAL_ARG, (match, flag, sep, quoted, single, bare) => {
    const { value, quote } = selectedValue(quoted, single, bare);
    if (!value || isPlaceholderValue(value)) return match;
    return `${flag}${sep}${quote}[REDACTED:secret]${quote}`;
  });
}

function hasGenericKeyValueResidue(text) {
  let hit = false;
  text.replace(GENERIC_KEY_VALUE, (match, keyQuote, key, sep, quoted, single, bare) => {
    const { value } = selectedValue(quoted, single, bare);
    if (value && !isPlaceholderValue(value)) hit = true;
    return match;
  });
  return hit;
}

function hasCredentialArgResidue(text) {
  let hit = false;
  text.replace(CREDENTIAL_ARG, (match, flag, sep, quoted, single, bare) => {
    const { value } = selectedValue(quoted, single, bare);
    if (value && !isPlaceholderValue(value)) hit = true;
    return match;
  });
  return hit;
}

function hasUrlCredentialResidue(text) {
  let hit = false;
  text.replace(URL_CREDENTIAL, (match, scheme, user, password) => {
    if (`${user}:${password}` !== '[REDACTED:userinfo]') hit = true;
    return match;
  });
  return hit;
}

// Bounded quantifiers (RFC 5321 lengths) keep this linear on hostile input such as a long run
// of '%' with no '@' (CodeQL js/polynomial-redos); the previous unbounded `+`/`*` rescan.
const EMAIL = /[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})*\.[A-Za-z]{2,24}/g;

const PRIVATE_IPV4 = /(?<![0-9.])(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|127\.\d{1,3}\.\d{1,3}\.\d{1,3}|0\.0\.0\.0|169\.254\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})(?![0-9])/g;

const PRIVATE_IPV6_LOCAL = /(?<![0-9a-f:])(?:\[?::1\]?|fe80:[0-9a-f:]+|f[cd][0-9a-f]{2}:[0-9a-f:]+)(?![0-9a-f:])/gi;

const INTERNAL_DOMAIN = /\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.(?:local|internal|lan|corp|intranet|home|localdomain)\b/gi;

const LOCALHOST = /\blocalhost\b/gi;

const URL_PATTERN = /\bhttps?:\/\/[^\s'"<>]+/gi;

const ABSOLUTE_PATH = /(?<![A-Za-z0-9_:/~.-])(?:file:\/\/\/?[^\s'"]+|\/(?:home|root|Users|var|opt|etc|usr|tmp|mnt|srv|data|private|workspace|app|code|project)(?:\/[^\s'",;:!?()[\]{}]+)+|[A-Za-z]:[\\/][^\s'",;:!?()[\]{}]*)/g;

const UNC_PATH = /\\\\[A-Za-z0-9_.-]+\\[^\s'"]*/g;

function redactUrls(text) {
  return text.replace(URL_PATTERN, (raw) => {
    try {
      const parsed = new URL(raw);
      if (!isPrivateHost(parsed.hostname)) return raw;
      const port = parsed.port ? `:${parsed.port}` : '';
      return `${parsed.protocol}//<REDACTED:host>${port}${parsed.pathname}${parsed.search}${parsed.hash}`;
    } catch {
      return '<REDACTED:url>';
    }
  });
}

/**
 * Replace every secret/path/host class the extension knows about. Returns null if a rule
 * throws, so callers can fail closed instead of sending partially-redacted text.
 */
export function redactText(input, options = {}) {
  try {
    let text = stripAnsi(String(input ?? ''));
    text = text.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, ' ');

    for (const rule of SECRET_RULES) {
      text = text.replace(rule.pattern, rule.replacement);
    }

    text = replaceCredentialArgs(text);
    text = redactUrls(text);
    text = replaceGenericKeyValue(text);

    text = replaceHomePaths(text, options);

    text = text.replace(EMAIL, '<REDACTED:email>');
    text = text.replace(PRIVATE_IPV4, '<REDACTED:private_ip>');
    text = text.replace(PRIVATE_IPV6_LOCAL, '<REDACTED:private_ip>');
    text = text.replace(INTERNAL_DOMAIN, '<REDACTED:host>');
    text = text.replace(LOCALHOST, '<REDACTED:host>');
    text = text.replace(UNC_PATH, '<REDACTED:path>');
    text = text.replace(ABSOLUTE_PATH, '<REDACTED:path>');

    return text;
  } catch {
    return null;
  }
}

/**
 * Final fail-closed check. True means "there is still something sensitive-looking here".
 */
export function hasSensitiveResidue(input, options = {}) {
  try {
    const text = String(input ?? '');
    if (!text) return false;

    for (const variant of allHomeVariants(options)) {
      if (new RegExp(escapeRegExp(variant), 'i').test(text)) return true;
    }
    if (/(?:[A-Za-z]:[\\/]Users[\\/]|\/(?:Users|home|root)\/)/.test(text)) return true;

    if (/-----BEGIN [A-Z ]*PRIVATE KEY-----/.test(text)) return true;
    if (/\b(?:Bearer|Basic)\s+[A-Za-z0-9\-._~+/]{6,}=*/.test(text)) return true;
    if (/\b(?:Authorization|Proxy-Authorization)\s*[:=]\s*\S+/i.test(text)
      && !/\b(?:Authorization|Proxy-Authorization)\s*[:=]\s*\[REDACTED:auth_header\]/i.test(text)) return true;
    if (/\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{10,}\b/.test(text)) return true;
    if (/\bgithub_pat_[A-Za-z0-9_]{20,}\b/.test(text)) return true;
    if (/\bnpm_[A-Za-z0-9]{20,}\b/.test(text)) return true;
    if (/\bmcp_[A-Za-z0-9_-]{16,}\b/.test(text)) return true;
    if (/\b(?:sk|pk|rk|ak)[_-][A-Za-z0-9_-]{16,}\b/.test(text)) return true;
    if (/\bAKIA[0-9A-Z]{16}\b/.test(text)) return true;
    if (/\bxox[baprs]-[A-Za-z0-9-]{10,}\b/.test(text)) return true;
    if (/\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b/.test(text)) return true;
    if (hasUrlCredentialResidue(text)) return true;
    if (hasCredentialArgResidue(text)) return true;
    if (hasGenericKeyValueResidue(text)) return true;

    if (/[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})*\.[A-Za-z]{2,24}/.test(text)) return true;
    if (/(?<![0-9.])(?:10\.\d{1,3}|127\.\d{1,3}|0\.0\.0\.0|169\.254|172\.(?:1[6-9]|2\d|3[01])|192\.168|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?![0-9])/.test(text)) return true;
    if (/(?<![0-9a-f:])(?:\[?::1\]?|fe80:[0-9a-f:]+|f[cd][0-9a-f]{2}:[0-9a-f:]+)(?![0-9a-f:])/i.test(text)) return true;
    if (/\blocalhost\b/i.test(text)) return true;
    if (/\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.(?:local|internal|lan|corp|intranet|home|localdomain)\b/i.test(text)) return true;
    if (/\\\\[A-Za-z0-9_.-]+\\/.test(text)) return true;

    let privateUrl = false;
    text.replace(URL_PATTERN, (raw) => {
      try {
        const parsed = new URL(raw);
        if (isPrivateHost(parsed.hostname)) privateUrl = true;
      } catch {
        privateUrl = true;
      }
      return raw;
    });
    if (privateUrl) return true;
    return false;
  } catch {
    return true;
  }
}

function clipPlaceholderSafe(text, maxChars) {
  const chars = Array.from(text);
  if (chars.length <= maxChars) return text;
  let cut = chars.slice(0, maxChars).join('');
  const openAngle = cut.lastIndexOf('<');
  if (openAngle !== -1 && cut.indexOf('>', openAngle) === -1) cut = cut.slice(0, openAngle);
  const openBracket = cut.lastIndexOf('[');
  if (openBracket !== -1 && cut.indexOf(']', openBracket) === -1) cut = cut.slice(0, openBracket);
  return cut.trimEnd();
}

/**
 * @returns {{ok:true, query:string}|{ok:false, reason:string}}
 */
export function sanitizeQuery(raw, options = {}) {
  const minChars = Number.isFinite(options.minChars) ? options.minChars : DEFAULT_MIN_QUERY_CHARS;
  const maxChars = Number.isFinite(options.maxChars) ? options.maxChars : DEFAULT_MAX_QUERY_CHARS;
  if (raw === null || raw === undefined) return { ok: false, reason: 'too_short' };

  let text;
  try {
    text = redactText(raw, options);
  } catch {
    return { ok: false, reason: 'redaction_failed' };
  }
  if (text === null) return { ok: false, reason: 'redaction_failed' };

  text = text.replace(/\s+/g, ' ').trim();
  if (Array.from(text).length < minChars) return { ok: false, reason: 'too_short' };
  if (hasSensitiveResidue(text, options)) return { ok: false, reason: 'sensitive_residue' };

  text = clipPlaceholderSafe(text, maxChars);
  if (Array.from(text).length < minChars) return { ok: false, reason: 'too_short' };
  if (hasSensitiveResidue(text, options)) return { ok: false, reason: 'sensitive_residue' };
  return { ok: true, query: text };
}
