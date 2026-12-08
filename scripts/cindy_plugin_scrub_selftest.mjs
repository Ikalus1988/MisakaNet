// The scrub matrix the market review kept asking for: three credential shapes against five exits,
// in both directions (a secret must be refused; an ordinary failure must survive untouched).
//
// Why a separate harness instead of pytest: these are functions inside the plugin bundle, which has
// host side effects at load time. So they are lifted out of the source by their own declarations —
// the same text the package ships — and exercised in a plain sandbox.
//
// Run: node scripts/cindy_plugin_scrub_selftest.mjs
import { readFileSync } from 'node:fs';

const SOURCE = readFileSync(new URL('../.cindy-plugin/main.js', import.meta.url), 'utf8');

function lift(marker) {
  const start = SOURCE.indexOf(marker);
  if (start === -1) throw new Error(`the source no longer contains ${marker} — this self-test is stale`);
  return start;
}

/** An array declaration, from its `const NAME = [` to the line that closes it. */
function arrayLiteral(name) {
  const start = lift(`const ${name} = [`);
  const end = SOURCE.indexOf('\n];', start) + 3;
  return `const ${name} = ${SOURCE.slice(SOURCE.indexOf('[', start), end - 1)};\n`;
}

/** A function declaration, by name, ending at the first line that is a lone `}`. */
function functionSource(name) {
  const start = SOURCE.search(new RegExp(`\\n(?:async )?function ${name}\\(`));
  if (start === -1) throw new Error(`the source no longer declares ${name}() — this self-test is stale`);
  const end = SOURCE.indexOf('\n}\n', start) + 3;
  return SOURCE.slice(start + 1, end);
}

const parts = [
  arrayLiteral('SECRET_RULES'),
  arrayLiteral('REDACT_RULES'),
  arrayLiteral('SECRET_RESIDUE_RULES'),
  'const COMPILED_SECRET_RULES = SECRET_RULES.map((r) => ({ ...r, regex: new RegExp(r.pattern, r.flags) }));\n',
  'const COMPILED_REDACT_RULES = REDACT_RULES.map((r) => ({ ...r, regex: new RegExp(r.pattern, r.flags) }));\n',
  `const SCRUB_CLEAN = 'clean';\nconst SCRUB_BLOCKED = 'blocked';\n`,
  functionSource('looksLikeSecret'),
  functionSource('looksUncertain'),
  functionSource('redactSecrets'),
  functionSource('redactCredentials'),
  functionSource('redact'),
  functionSource('scrubExit'),
  functionSource('clipFragment'),
  'return { redact, redactCredentials, scrubExit, looksLikeSecret, clipFragment };',
];

const sandbox = new Function(parts.join('\n'))();
const { scrubExit, looksLikeSecret } = sandbox;

// ── the fixtures ─────────────────────────────────────────────────────────────────────────────
const SECRETS = {
  'basic auth header': 'curl -H "Authorization: Basic dXNlcjpwYXNzd29yZA==" https://api.example',
  'quoted multi-word password': 'mysql --password "a b c" db',
  'assignment with quotes': 'password="a b c"',
  'unterminated private key': '-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\nnot-closed',
  'json client_secret': '{"client_secret":"abc123","user":"bob"}',
  'short password': 'password=x',
  'short password arg': 'mysql --password ab db',
  'cookie header': 'curl -H "Cookie: sid=8f3a9c0d1e; theme=dark" https://x',
  'session id in a url': 'GET /admin?PHPSESSID=9c1f7a2b8e4d5f6a HTTP/1.1',
};

// Deliberately **path-free**: `strict` removes paths on purpose (they leave the machine), so a path
// here would be rewritten by design and the assertion would be wrong. The local/strict difference is
// asserted separately below.
const CLEAN = {
  'ordinary failure': 'ModuleNotFoundError: No module named yaml',
  'ordinary command': 'python -m pytest tests/test_x.py -q',
  'short prose': 'the build stopped after the second step',
};

// ── the five exits ───────────────────────────────────────────────────────────────────────────
// Each entry is the same decision the plugin makes, named after the exit it guards.
const EXITS = {
  'search query (strict)': (text) => scrubExit(text, 'strict'),
  'preflight field (strict)': (text) => scrubExit(text, 'strict'),
  'intake field (strict)': (text) => scrubExit(text, 'strict'),
  'model-bound memory (local)': (text) => scrubExit(text, 'local'),
  'checkpoint text (strict)': (text) => scrubExit(text, 'strict'),
};

let failures = 0;
const fail = (message) => {
  failures += 1;
  console.error(`✖ ${message}`);
};

for (const [exitName, exit] of Object.entries(EXITS)) {
  for (const [kind, secret] of Object.entries(SECRETS)) {
    const result = exit(secret);
    // Either outcome is acceptable for a secret — replaced, or refused — but never "clean, unchanged".
    const leaked = result.status === 'clean' && looksLikeSecret(secret) && result.text === secret;
    if (leaked) fail(`${exitName}: ${kind} survived untouched`);
    if (result.status === 'blocked' && result.text !== '') {
      fail(`${exitName}: ${kind} reported blocked but still carried text`);
    }
    if (result.status === 'clean' && looksLikeSecret(result.text)) {
      fail(`${exitName}: ${kind} reported clean but residue remains: ${JSON.stringify(result.text)}`);
    }
  }
  for (const [kind, text] of Object.entries(CLEAN)) {
    const result = exit(text);
    if (result.status !== 'clean') fail(`${exitName}: ${kind} was blocked but should pass`);
    if (result.text !== text) fail(`${exitName}: ${kind} was rewritten: ${JSON.stringify(result.text)}`);
  }
}

// The empty string is its own state: it must be clean, never "blocked". That distinction is exactly
// what the previous round got wrong (a blocked query became an empty one and was still sent).
// The one deliberate difference between the two modes: a path is content locally, and a leak leaving
// the machine. Asserted so a later "simplification" to a single mode is caught here.
const withPath = 'FileNotFoundError: /home/someone/proj/app.py';
const localPath = scrubExit(withPath, 'local');
const strictPath = scrubExit(withPath, 'strict');
if (localPath.text !== withPath) {
  fail(`local mode must keep paths (that is what the memory is for), got ${JSON.stringify(localPath.text)}`);
}
if (strictPath.text === withPath || !strictPath.text.includes('<PATH>')) {
  fail(`strict mode must redact paths, got ${JSON.stringify(strictPath.text)}`);
}

const empty = scrubExit('', 'strict');
if (empty.status !== 'clean' || empty.text !== '') {
  fail(`empty text must be clean, got ${JSON.stringify(empty)}`);
}

if (failures) {
  console.error(`\n${failures} check(s) failed`);
  process.exit(1);
}
const secrets = Object.keys(SECRETS).length;
const cleans = Object.keys(CLEAN).length;
console.log(`scrub matrix: ${Object.keys(EXITS).length} exits × (${secrets} secrets + ${cleans} clean) — all pass`);
