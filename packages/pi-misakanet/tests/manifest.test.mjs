import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { PACKAGE_VERSION } from '../lib/client.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '..');
const manifest = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8'));

test('manifest declares a Pi package with the expected identity and no bundled host deps', () => {
  assert.equal(manifest.name, '@misaka-net/pi-misakanet');
  assert.equal(manifest.version, '0.3.0');
  assert.equal(manifest.version, PACKAGE_VERSION);
  assert.ok(manifest.keywords.includes('pi-package'));
  assert.deepEqual(manifest.pi.extensions, ['./index.js']);
  assert.ok(existsSync(join(ROOT, manifest.pi.extensions[0])));
  assert.ok(existsSync(join(ROOT, 'README.md')));

  const hostProvided = [
    '@earendil-works/pi-ai',
    '@earendil-works/pi-agent-core',
    '@earendil-works/pi-coding-agent',
    '@earendil-works/pi-tui',
    'typebox',
  ];
  for (const name of hostProvided) {
    assert.ok(!(name in (manifest.dependencies || {})), `${name} must not be in dependencies`);
  }
  assert.equal(manifest.peerDependencies['@earendil-works/pi-coding-agent'], '*');
  assert.ok(!manifest.dsh, 'the Pi package must not claim to be the DSH plugin');
  assert.deepEqual(manifest.files, ['index.js', 'lib/', 'README.md', 'CHANGELOG.md']);
});
