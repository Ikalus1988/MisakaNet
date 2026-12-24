// Offline network stub for the misakanet-setup tests (#2732).
//
// Loaded by the test harness with `node --require` so the installer child never reaches the
// public internet even when the host machine is online. We deliberately do NOT override
// MISAKANET_ENDPOINT: `runOffline` asserts that the real production URL
// (`https://misakanet.org/mcp`) is written into every agent config, and overriding the endpoint
// would turn that structural assertion into a test of `127.0.0.1:9`.
//
// Loopback stays allowed so tests that deliberately use a local MCP/registry stub still work.
// Anything else is rejected before a socket (or even DNS lookup) exists. When
// MISAKANET_TEST_NETWORK_LOG is set, each blocked target is appended to that file so a test can
// assert which endpoints the child attempted to reach and that none was actually contacted.
'use strict';

const net = require('node:net');
const { appendFileSync } = require('node:fs');

function isLoopbackHost(host) {
  const h = String(host || '').replace(/^\[|\]$/g, '').trim().toLowerCase();
  return h === 'localhost' || h === '127.0.0.1' || h === '::1' || h === '0.0.0.0';
}

function record(kind, target) {
  const log = process.env.MISAKANET_TEST_NETWORK_LOG;
  if (!log) return;
  try {
    appendFileSync(log, `${kind} ${target}\n`);
  } catch {
    // A logging failure must not turn an offline test into a network test.
  }
}

function blocked(target) {
  record('blocked', target);
  const error = new Error(`offline stub blocked outbound request to ${target}`);
  error.code = 'ECONNREFUSED';
  return error;
}

if (typeof globalThis.fetch === 'function') {
  const realFetch = globalThis.fetch;
  globalThis.fetch = function offlineFetch(input, init) {
    const raw = typeof input === 'string'
      ? input
      : input && (input.url || input.href || String(input));
    let host = '';
    try {
      host = new URL(raw, 'http://localhost').hostname;
    } catch {
      host = '';
    }
    if (!isLoopbackHost(host)) {
      return Promise.reject(blocked(raw));
    }
    return realFetch.call(this, input, init);
  };
}

const originalConnect = net.Socket.prototype.connect;
function connectHost(args) {
  let first = args[0];
  if (Array.isArray(first)) first = first[0];
  if (first && typeof first === 'object') {
    if (first.path) return null; // unix socket / named pipe: not an outbound TCP host
    return first.host || first.hostname || 'localhost';
  }
  if (typeof first === 'string' && !/^\d+$/.test(first)) return null; // unix socket path
  return typeof args[1] === 'string' && args[1] ? args[1] : 'localhost';
}

net.Socket.prototype.connect = function offlineConnect(...args) {
  const host = connectHost(args);
  if (host !== null && !isLoopbackHost(host)) {
    const error = blocked(`tcp://${host}`);
    process.nextTick(() => this.destroy(error));
    return this;
  }
  return originalConnect.apply(this, args);
};
