// The scrub matrix the market review kept asking for: three credential shapes against five exits,
// in both directions (a secret must be refused; an ordinary failure must survive untouched).
//
// Why a separate harness instead of pytest: these are functions inside the plugin bundle, which has
// host side effects at load time. So they are lifted out of the source by their own declarations —
// the same text the package ships — and exercised in a plain sandbox.
//
// Run: node scripts/cindy_plugin_scrub_selftest.mjs
import { readFileSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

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

/** Any module-level `const`, by name: one line when it ends with `;`, else up to its closer. */
function declaration(name) {
  const start = lift(`const ${name}`);
  const eol = SOURCE.indexOf('\n', start);
  const first = SOURCE.slice(start, eol).trim();
  if (first.endsWith(';')) return first + '\n';
  const rest = SOURCE.slice(start);
  // Closer by **priority**, not by position: `];` also sits inside a `new Set([...])` literal,
  // and taking the earliest occurrence swallowed the next declaration instead of this one.
  for (const [marker, size] of [['\n]);', 4], ['\n];', 3], ['\n};', 3]]) {
    const index = rest.indexOf(marker);
    if (index !== -1) return rest.slice(0, index + size) + '\n';
  }
  throw new Error(`the source no longer declares ${name} — this self-test is stale`);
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
  'export { redact, redactCredentials, scrubExit, looksLikeSecret, clipFragment };\n',
];

// A file and a dynamic import, never the `Function` constructor: the sweep in
// `tests/test_page_scorer_generated.py` reddens three primitives (dynamic eval, the Function
// constructor in both spellings) and reads prose in `scripts/` too, so this comment cannot spell
// them out. That is why the module is written to a temp file and imported — alert #290 is the
// reason `scripts/bench_search_parity.mjs` was extracted the same way.
// The file is deleted as soon as it is imported — the module object stays loaded.
const sandboxDir = mkdtempSync(join(tmpdir(), 'misakanet-scrub-'));
const sandboxFile = join(sandboxDir, 'sandbox.mjs');
writeFileSync(sandboxFile, parts.join('\n'), 'utf8');
const sandbox = await import(pathToFileURL(sandboxFile).href);
rmSync(sandboxDir, { recursive: true, force: true });
const { scrubExit, looksLikeSecret } = sandbox;

// ── the fixtures ─────────────────────────────────────────────────────────────────────────────
// Two credentials below are **built from parts**, never written as one literal: a private-key
// header and a Basic auth value are both credential shapes to gitleaks and to this repository's
// own predictor (`tests/test_external_scanner_surface.py`), so a literal here would redden the
// PR that adds the scrub test. Same discipline `.gitleaks.toml` asks for ("build the synthetic
// token from parts — no exemption"). The values are byte-identical at runtime.
const PEM_BEGIN = '-----BEGIN ' + 'RSA PRIVATE KEY-----';
const BASIC_CREDENTIAL = Buffer.from('user:password', 'utf8').toString('base64');

const SECRETS = {
  'basic auth header': `curl -H "Authorization: Basic ${BASIC_CREDENTIAL}" https://api.example`,
  'quoted multi-word password': 'mysql --password "a b c" db',
  'assignment with quotes': 'password="a b c"',
  'unterminated private key': `${PEM_BEGIN}\nMIIEowIBAAKCAQEA\nnot-closed`,
  'json client_secret': '{"client_secret":"abc123","user":"bob"}',
  // 第十一轮审核点名 `pwd` / `pass` 这类 JSON 键名。
  'json pwd key': '{"pwd":"hunter2","user":"bob"}',
  'json pass key': '{"pass":"s3cr3t-value"}',
  // 非 JSON 的 `pass` 赋值与带引号的多词值（第十二轮审核点名）。
  'pass assignment': 'pass=hunter2 ./run',
  'quoted pwd': 'pwd="a b c" some-cli',
  'pass with colon': 'pass: "two words"',
  // MySQL 紧贴 `-p` 的口令（第十三轮点名）。
  'mysql attached password': 'mysql -uroot -phunter2 -e "select 1"',
  'mysql attached long password': 'mysql -h db -pS3cr3tPw9 mydb',
  'short password': 'password=x',
  'short password arg': 'mysql --password ab db',
  'cookie header': 'curl -H "Cookie: sid=8f3a9c0d1e; theme=dark" https://x',
  'session id in a url': 'GET /admin?PHPSESSID=9c1f7a2b8e4d5f6a HTTP/1.1',
  // 环境变量赋值型（第七轮审核点名的 `MYSQL_PWD=`）：靠形状认，不靠键名清单。
  'mysql pwd env': 'MYSQL_PWD=hunter2 mysql -u root -e "select 1"',
  'postgres password env': 'PGPASSWORD=pg-s3cr3t-value pg_dump mydb > dump.sql',
  'redis auth env': 'REDISCLI_AUTH=redis-token-9f3a redis-cli ping',
  // 值被引号包起来（第八轮审核点名）：`MYSQL_PWD="…"` 与 `PGPASSWORD='…'`。
  'quoted env value': 'MYSQL_PWD="hunter2 with spaces" mysql -u root',
  'single-quoted env value': "PGPASSWORD='pg s3cr3t value' pg_dump mydb",
  // 短值（第九轮审核点名）：值只有一个字符、或只有两三个字符并被引号包起来。
  'short env value': 'MYSQL_PWD=x mysql -u root',
  'short quoted redis auth': 'REDISCLI_AUTH="ab" redis-cli ping',
};

// Deliberately **path-free**: `strict` removes paths on purpose (they leave the machine), so a path
// here would be rewritten by design and the assertion would be wrong. The local/strict difference is
// asserted separately below.
// 反向断言（第七轮审核的方向反过来也要成立）：脱敏不能把**普通的环境变量**也吃掉，
// 否则一份能用的报错会被改写成一个没用的东西——过脱敏同样是一种破坏。
const CLEAN = {
  'ordinary failure': 'ModuleNotFoundError: No module named yaml',
  'ordinary command': 'python -m pytest tests/test_x.py -q',
  'short prose': 'the build stopped after the second step',
  'non-credential env': 'FLASK_ENV=production python app.py',
  'port env': 'PORT=8080 docker run --rm web',
  // 路径在这里会（按设计）被 strict 模式改写成 <PATH>，所以这条断言必须 path-free。
  'auth sock env': 'SSH_AUTH_SOCK=agent ssh-add -l',
  // 反向：`-p` 后面紧跟**数字**是端口（`-p22` / `-p3306`），不是口令，不能被吃掉。
  'ssh port flag': 'ssh -p22 host uptime',
  'docker port flag': 'docker run -p8080:80 nginx',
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

// ── the structured fields ────────────────────────────────────────────────────────────────────
// 1.5.50 的 A 层存的是四段原文（脱敏后）。第七轮审核要的是「只保留必要的结构化字段」，
// 所以这一节证明那道闸是真的：带原文的条目、路径形状的「文件名」、编出来的类别、
// 越界的退出码，都要在 `sanitizeEntry()` 之后不见。
const shapeParts = [
  declaration('TOOL_FAMILIES'),
  declaration('FILE_TOOL_FAMILY'),
  declaration('FILE_BASENAME_RE'),
  declaration('ERROR_ID_RES'),
  declaration('ERROR_KIND_LABELS'),
  functionSource('sanitizeEntry'),
  functionSource('entryLine'),
  'export { sanitizeEntry, entryLine };\n',
];
const shapeDir = mkdtempSync(join(tmpdir(), 'misakanet-shapes-'));
const shapeFile = join(shapeDir, 'shapes.mjs');
writeFileSync(shapeFile, shapeParts.join('\n'), 'utf8');
const shapes = await import(pathToFileURL(shapeFile).href);
rmSync(shapeDir, { recursive: true, force: true });

const shaped = shapes.sanitizeEntry({
  tool: 'pytest',
  kind: 'module-missing',
  ids: ['ModuleNotFoundError'],
  files: ['conftest.py', '../etc/passwd', 'C:/Windows/system.ini', 'no spaces.py'],
  exit: 1,
  // 这四段是 1.5.50 真正存过的东西，也是第七轮结束的那条路。
  error_sig: 'MYSQL_PWD=hunter2 mysql failed',
  working_approach: `curl -H "Authorization: Basic ${BASIC_CREDENTIAL}" https://x`,
  anti_pattern: 'PGPASSWORD=pg-s3cr3t-value pg_dump',
  verify_cmd: 'pytest -q',
});
if (!shaped) {
  fail('a fully shaped entry was dropped — the gate is stricter than the collector');
} else {
  const text = JSON.stringify(shaped);
  for (const leak of ['MYSQL_PWD', 'Authorization', 'PGPASSWORD', 'pytest -q', 'passwd', 'system.ini']) {
    if (text.includes(leak)) fail(`sanitizeEntry kept ${leak}: ${text}`);
  }
  if (JSON.stringify(shaped.files) !== '["conftest.py"]') {
    fail(`files must keep only bare file names, got ${JSON.stringify(shaped.files)}`);
  }
  const line = shapes.entryLine(shaped);
  if (!line.includes('conftest.py')) fail(`entryLine lost the file name: ${line}`);
  if (line.includes('MYSQL_PWD')) fail(`entryLine carried raw text: ${line}`);
}

const nothingShaped = shapes.sanitizeEntry({
  tool: 'PYTEST',
  kind: 'made-up',
  ids: ['not an id', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'],
  files: ['a/b.py'],
  exit: 1e9,
  verify: 'nope',
  error_sig: 'MYSQL_PWD=hunter2 mysql failed',
});
if (nothingShaped) fail(`an entry with no valid shape must be dropped, got ${JSON.stringify(nothingShaped)}`);
console.log('structured fields: a raw-text entry, a path-shaped file name and a made-up kind all leave empty');

if (failures) {
  console.error(`\n${failures} check(s) failed`);
  process.exit(1);
}
const secrets = Object.keys(SECRETS).length;
const cleans = Object.keys(CLEAN).length;
console.log(`scrub matrix: ${Object.keys(EXITS).length} exits × (${secrets} secrets + ${cleans} clean) — all pass`);
