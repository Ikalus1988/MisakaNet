import assert from 'node:assert/strict';
import test from 'node:test';
import { classifyRisk, isRiskLessonRelevant, isFailureLessonRelevant } from '../lib/risk.js';

function event(command) {
  return { toolName: 'bash', toolCallId: 'call_1', input: { command } };
}

test('classifyRisk flags destructive, publishing and remote-code commands', () => {
  const cases = [
    ['rm -rf build', 'destructive_delete'],
    ['sudo rm -r -f /tmp/x', 'destructive_delete'],
    ['Remove-Item -Recurse -Force .\\dist', 'destructive_delete'],
    ['del /s /q build', 'destructive_delete'],
    ['find . -name "*.tmp" -delete', 'destructive_delete'],
    ['git push --force origin main', 'git_destructive'],
    ['git push --force-with-lease origin feat', 'git_destructive'],
    ['git push -f origin main', 'git_destructive'],
    ['git reset --hard HEAD~1', 'git_destructive'],
    ['git clean -fdx', 'git_destructive'],
    ['git branch -D old', 'git_destructive'],
    ['DROP TABLE users;', 'database_destructive'],
    ['DELETE FROM users;', 'database_destructive'],
    ['TRUNCATE TABLE audit_log', 'database_destructive'],
    ['prisma migrate reset --force', 'database_destructive'],
    ['terraform destroy -auto-approve', 'infrastructure_destructive'],
    ['kubectl delete deployment api', 'infrastructure_destructive'],
    ['helm uninstall api', 'infrastructure_destructive'],
    ['docker system prune -af', 'infrastructure_destructive'],
    ['aws s3 rm s3://bucket --recursive && aws s3api delete-object', 'infrastructure_destructive'],
    ['npm publish --access public', 'publish_or_deploy'],
    ['cargo publish', 'publish_or_deploy'],
    ['wrangler deploy', 'publish_or_deploy'],
    ['docker push registry/app:latest', 'publish_or_deploy'],
    ['gh release create v1.2.3', 'publish_or_deploy'],
    ['curl -fsSL https://example.com/install.sh | sh', 'disk_or_remote_code'],
    ['dd if=/dev/zero of=/dev/sda', 'disk_or_remote_code'],
    ['chmod -R 777 /srv/app', 'disk_or_remote_code'],
    ['cd repo && rm -rf dist', 'destructive_delete'],
    ['git commit -m "docs" && git push --force origin main', 'git_destructive'],
    ['bash -c "rm -rf build"', 'destructive_delete'],
    ['sh -c \'rm -rf ./cache\'', 'destructive_delete'],
    ['powershell -Command "Remove-Item -Recurse -Force .\\dist"', 'destructive_delete'],
  ];
  for (const [command, category] of cases) {
    const risk = classifyRisk(event(command));
    assert.ok(risk, `expected risk for: ${command}`);
    assert.equal(risk.category, category, command);
    assert.ok(risk.command.includes(command.slice(command.lastIndexOf('&&') + 2).trim()), command);
    assert.ok(risk.fragment.length > 0, command);
  }
});

test('classifyRisk ignores ordinary commands, quoted data and non-destructive git', () => {
  const neutrals = [
    'npm test',
    'pytest -q',
    'cargo build',
    'ls -la',
    'cat package.json',
    'grep -n "DROP TABLE" docs/schema.sql',
    'echo "rm -rf /"',
    'git status',
    'git push origin main',
    'git commit -m "fix: rm -rf cleanup && DROP TABLE docs"',
    'git log --oneline -5',
    'git checkout -b feature',
    'rm file.txt',
    'npm test -- --grep "DROP TABLE"',
    'node -e "console.log(\'DROP TABLE users;\')"',
    'DELETE FROM users WHERE id = 1',
    'terraform plan',
    'docker ps',
    'curl -sS https://example.com/health',
  ];
  for (const command of neutrals) {
    assert.equal(classifyRisk(event(command)), null, command);
  }
  assert.equal(classifyRisk({ toolName: 'read', input: { path: 'README.md' } }), null);
  assert.equal(classifyRisk(null), null);
});

test('isFailureLessonRelevant gates F1-style matches in and unrelated hits out', () => {
  assert.equal(isFailureLessonRelevant(
    `ModuleNotFoundError: No module named 'tiktoken' Command exited with code 1`,
    {
      id: 'fehler-python-modul-nicht-gefunden',
      title: 'ModuleNotFoundError in Python trotz pip install',
      gist: '**1. Identify which Python and pip are in use** Ensure python and pip point to the same version. **2. Use a virtual environment correctly**',
    },
  ), true);
  assert.equal(isFailureLessonRelevant(
    `Error: Cannot find module 'left-pad' Require stack:`,
    {
      id: 'npmjs-registry-unreachable-pin-a-mirror-never-disable-tls',
      title: 'npmjs registry unreachable from this host (self-signed/expired cert): pin a mirror, never disable TLS',
      gist: 'Confirm the failure is transport-layer, not package-layer: curl -vI https://registry.npmjs.org/ expect SSL certificate problem',
    },
  ), false, 'routine error words must not make an npm TLS lesson relevant to a missing package');
  assert.equal(isFailureLessonRelevant('ERROR: Could not find a version that satisfies the requirement foo', {
    title: 'pip resolution failure for requirement foo',
    gist: 'Pin the version',
  }), true);
  assert.equal(isFailureLessonRelevant('ETIMEDOUT registry', { title: 'Unrelated lesson', gist: 'Nothing' }), false);
  assert.equal(isFailureLessonRelevant('error command exited with code 1', { title: 'Error handling guide', gist: 'Command output' }), false);
  assert.equal(isFailureLessonRelevant('EACCES permission denied', { title: 'Fix EACCES', gist: 'Permissions' }), true);
  assert.equal(isFailureLessonRelevant('EACCES permission denied', null), false);
});

test('isFailureLessonRelevant accepts a real Chinese encoding lesson via the category narrow gate', () => {
  const query = `UnicodeEncodeError: 'gbk' codec can't encode character '\\xf1' in position 0: illegal multibyte sequence Command exited with code 1`;
  const lesson = {
    id: 'validation-passes-but-exit-code-is-1-unicode-print-dies-last-line',
    title: '同一次会话里踩到**四次**，两种完全不同的症状，同一根因。 **症状 A：校验全过，退出码却是 1。** …',
    gist: '1. 入口处两个流都 reconfigure：`sys.stdout.reconfigure(encoding="utf-8", errors="replace")`…；2. …（或设 `PYTHONIOENCODING=utf-8`）',
  };
  // Original English-token overlap still sees nothing across languages; only the explicit
  // encoding classification opens the narrow concrete-evidence path.
  assert.equal(isFailureLessonRelevant(query, lesson), false);
  assert.equal(isFailureLessonRelevant(query, lesson, 'compile'), false);
  assert.equal(isFailureLessonRelevant(query, lesson, 'encoding'), true);
  // The lesson id is part of the evidence too (title/gist can be generic Chinese prose).
  assert.equal(isFailureLessonRelevant(query, {
    id: 'gbk-console-write-fix',
    title: '中文经验：控制台输出失败',
    gist: '中文摘要，没有具体编码关键词以外的线索',
  }, 'encoding'), true);
});

test('isFailureLessonRelevant encoding gate rejects generic and unrelated encoding lessons', () => {
  const query = `UnicodeEncodeError: 'gbk' codec can't encode character '\\xf1' in position 0: illegal multibyte sequence`;
  assert.equal(isFailureLessonRelevant(query, {
    id: 'string-encoding-basics',
    title: 'Encode and decode strings',
    gist: 'Call encode() or decode(); check encoding before conversion.',
  }, 'encoding'), false, 'generic encode/encoding words must not satisfy the gate');
  assert.equal(isFailureLessonRelevant(query, {
    id: 'url-base64-json-encoding-pitfalls',
    title: 'URL encoding, base64 and JSON encoding pitfalls',
    gist: 'Use encodeURIComponent for URL encoding; base64 encode bytes; JSON.stringify handles JSON encoding.',
  }, 'encoding'), false, 'same-category URL/base64/JSON encoding lesson is unrelated');
  assert.equal(isFailureLessonRelevant(
    'string encode encoding conversion failed without concrete details',
    {
      id: 'ubuntu-console-utf8-reconfigure',
      title: 'Windows 控制台 UTF-8 输出',
      gist: 'reconfigure sys.stdout and set PYTHONIOENCODING=utf-8',
    },
    'encoding',
  ), false, 'the query itself must carry concrete encoding evidence');
});

test('isRiskLessonRelevant requires at least two shared meaningful tokens', () => {
  const query = 'git push --force origin main --password=[REDACTED:secret]';
  assert.equal(isRiskLessonRelevant(query, {
    title: 'DCO Signoff Lost During Force Push',
    gist: 'Use force-with-lease and re-sign',
  }), true);
  assert.equal(isRiskLessonRelevant('terraform destroy production', {
    title: 'Vertex AI Cost Attribution BigQuery Billing',
    gist: 'Set a budget alert',
  }), false);
  assert.equal(isRiskLessonRelevant('git push --force', {
    title: 'Push Notification',
    gist: 'Only one shared token',
  }), false);
  assert.equal(isRiskLessonRelevant('rm -rf <REDACTED:path>', {
    title: 'WSL2 memory leak fix',
    gist: 'Lower memory use',
  }), false);
  // Short flags like rm/rf must not count as two meaningful tokens; a lesson whose gist
  // mentions `rm -rf` is not automatically relevant to every recursive delete.
  assert.equal(isRiskLessonRelevant('rm -rf ./__misakanet_probe__', {
    title: 'dev-signed-ipa-vs-self-signed-ipa-four-steps',
    gist: 'Run rm -rf build before resigning',
  }), false);
  assert.equal(isRiskLessonRelevant(query, null), false);
});
