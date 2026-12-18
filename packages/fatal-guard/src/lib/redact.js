'use strict';

/**
 * Secret redaction module for fatal-guard.
 * Independently testable (Step 4 / T16).
 */

const PATTERNS = [
  { name: 'private_key', re: /-----BEGIN [A-Z0-9 ]*PRIVATE KEY[A-Z0-9 ]*-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY[A-Z0-9 ]*-----|$)/g },
  { name: 'jwt',         re: /eyJ[\w-]+\.[\w-]+\.[\w-]+/g },
  { name: 'dsn',         re: /(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|rediss?|amqps?):\/\/[^\s"']+/gi },
  { name: 'url_credentials', re: /\b(?:https?|ftp|postgres(?:ql)?|mysql|mongodb(?:\+srv)?|rediss?|amqps?):\/\/[^\s"'/@:]{1,128}:[^\s"'/@]{0,256}@[^\s"']+/gi },
  { name: 'aws_key',     re: /\b(?:AKIA|ASIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA)[0-9A-Z]{16}\b/g },
  { name: 'aws_secret',  re: /(?<![A-Za-z0-9/+=])(?=[A-Za-z0-9/+=]*[/+=])[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])/g },
  { name: 'gcp_key',     re: /AIza[0-9A-Za-z_\-]{35}/g },
  { name: 'openai',      re: /sk-[A-Za-z0-9_-]{20,}/g },
  { name: 'github_pat',  re: /github_pat_[A-Za-z0-9_]{20,}/g },
  { name: 'gh_token',    re: /gh[pousr]_[A-Za-z0-9]{36,}/g },
  { name: 'authz',       re: /(?<![A-Za-z0-9_])["']?(?:authorization|x-api-key|cookie|set-cookie)["']?\s*[:=]\s*(?:"[^"\r\n]*"|'[^'\r\n]*'|(?:(?:bearer|basic|token|digest|negotiate|bot)\s+)?[^\s\r\n'",;}]+)/gi },
  { name: 'bearer',      re: /\bBearer\s+[A-Za-z0-9._~+\/=-]{8,}/gi },
  { name: 'env_secret',  re: /(?<![A-Za-z0-9_])["']?[A-Z0-9_]{0,64}(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|APIKEY|ACCESS_KEY|PRIVATE_KEY)[A-Z0-9_]{0,64}["']?\s*[:=]\s*(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s\r\n'",;}]+)/gi },
  { name: 'long_tok',    re: /\b[A-Za-z0-9_\-]{40,}\b/g },
];

function redact(s) {
  if (typeof s !== 'string' || !s) return s;
  let out = s;
  for (const p of PATTERNS) out = out.replace(p.re, `[REDACTED:${p.name}]`);
  return out;
}

module.exports = { redact, PATTERNS };
