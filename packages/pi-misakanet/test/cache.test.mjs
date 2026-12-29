import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';
import {
  createCache,
  cacheKeyFor,
  defaultCacheDir,
  DEFAULT_TTL_MS,
  DEFAULT_NEGATIVE_TTL_MS,
  DEFAULT_COOLDOWN_MS,
} from '../lib/cache.js';
import { tempDir } from './_helpers.mjs';

test('defaultCacheDir prefers explicit override and agent dir', () => {
  assert.equal(defaultCacheDir({ MISAKANET_PI_CACHE_DIR: '/tmp/mn-custom' }, '/home/x'), '/tmp/mn-custom');
  assert.equal(
    defaultCacheDir({ PI_CODING_AGENT_DIR: '/tmp/pi-agent-home' }, '/home/x'),
    join('/tmp/pi-agent-home', 'cache', 'misakanet-pi'),
  );
  assert.equal(
    defaultCacheDir({}, '/home/x'),
    join('/home/x', '.pi', 'agent', 'cache', 'misakanet-pi'),
  );
  assert.equal(DEFAULT_TTL_MS, 24 * 60 * 60 * 1000);
  assert.equal(DEFAULT_NEGATIVE_TTL_MS, 10 * 60 * 1000);
  assert.equal(DEFAULT_COOLDOWN_MS, 60 * 1000);
});

test('cache persists hits, honors TTL and cooldown, and never stores raw signature/query', (t) => {
  const dir = tempDir(t);
  let clock = 1000;
  const cache = createCache({
    dir,
    now: () => clock,
    ttlMs: 1000,
    negativeTtlMs: 500,
    cooldownMs: 200,
    maxEntries: 10,
  });

  const signature = 'compile|error ts2322 secret-token-should-not-appear';
  assert.equal(cache.lookup(signature).state, 'miss');

  cache.recordAttempt(signature);
  assert.equal(cache.lookup(signature).state, 'cooldown');

  clock = 1250;
  assert.equal(cache.lookup(signature).state, 'miss');

  cache.storeHit(signature, {
    id: 'lesson-a',
    title: 'Fix TS2322',
    gist: 'Use the matching type',
    rawQuery: 'must not be persisted',
  });
  const hit = cache.lookup(signature);
  assert.equal(hit.state, 'hit');
  assert.equal(hit.lesson.id, 'lesson-a');
  assert.equal(hit.lesson.rawQuery, undefined);

  const disk = readFileSync(join(dir, 'cache.json'), 'utf8');
  assert.ok(!disk.includes(signature));
  assert.ok(!disk.includes('secret-token-should-not-appear'));
  assert.ok(!disk.includes('must not be persisted'));
  assert.ok(disk.includes('lesson-a'));
  assert.equal(disk.includes(cacheKeyFor(signature)), true);

  // A new process/cache instance reads the persisted hit.
  const reloaded = createCache({ dir, now: () => clock, ttlMs: 1000, negativeTtlMs: 500, cooldownMs: 200 });
  assert.equal(reloaded.lookup(signature).state, 'hit');

  clock = 2301;
  assert.equal(cache.lookup(signature).state, 'miss');
});

test('negative cache stores no_match and expires sooner', (t) => {
  const dir = tempDir(t);
  let clock = 5000;
  const cache = createCache({ dir, now: () => clock, negativeTtlMs: 300, cooldownMs: 50 });
  cache.storeMiss('network|etimedout request');
  const hit = cache.lookup('network|etimedout request');
  assert.equal(hit.state, 'hit');
  assert.equal(hit.lesson, null);
  clock += 301;
  assert.equal(cache.lookup('network|etimedout request').state, 'miss');
});

test('cache prunes to maxEntries and survives a corrupt file', (t) => {
  const dir = tempDir(t);
  let clock = 100;
  const cache = createCache({ dir, now: () => clock, ttlMs: 10_000, maxEntries: 2 });
  cache.storeHit('a', { id: 'a', title: 'A', gist: 'a' });
  clock += 10;
  cache.storeHit('b', { id: 'b', title: 'B', gist: 'b' });
  clock += 10;
  cache.storeHit('c', { id: 'c', title: 'C', gist: 'c' });
  assert.equal(Object.keys(cache.snapshot()).length, 2);
  assert.equal(cache.lookup('a').state, 'miss');
  assert.equal(cache.lookup('c').state, 'hit');

  writeFileSync(join(dir, 'cache.json'), '{broken json');
  const corrupt = createCache({ dir, now: () => clock });
  assert.equal(corrupt.lookup('c').state, 'miss');
  assert.equal(corrupt.storeHit('d', { id: 'd', title: 'D', gist: 'd' }), true);
});
