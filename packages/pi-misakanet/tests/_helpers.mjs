import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

export function tempDir(t, prefix = 'misakanet-pi-test-') {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}

export function failureEvent(text, overrides = {}) {
  return {
    toolName: 'bash',
    toolCallId: 'call_test_1',
    input: { command: 'npm test' },
    content: [{ type: 'text', text }],
    details: { exitCode: 1 },
    isError: true,
    ...overrides,
  };
}

export function jsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async json() {
      return payload;
    },
  };
}

export function searchResultPayload(results, extra = {}) {
  return {
    jsonrpc: '2.0',
    id: 1,
    result: {
      content: [{ type: 'text', text: JSON.stringify({ results, ...extra }) }],
      structuredContent: { results, ...extra },
      resultType: 'complete',
    },
  };
}

export function lessonPayload(lesson) {
  return searchResultPayload([lesson]);
}

export function lessonTextPayload(data) {
  return {
    jsonrpc: '2.0',
    id: 1,
    result: {
      content: [{ type: 'text', text: JSON.stringify(data) }],
      resultType: 'complete',
    },
  };
}

export function makeFakePi() {
  const handlers = new Map();
  const commands = new Map();
  const tools = new Map();
  return {
    on(name, handler) {
      const list = handlers.get(name) || [];
      list.push(handler);
      handlers.set(name, list);
    },
    registerCommand(name, options) {
      commands.set(name, options);
    },
    registerTool(definition) {
      tools.set(definition.name, definition);
    },
    handlers,
    commands,
    tools,
    async emit(name, event, ctx) {
      let result;
      for (const handler of handlers.get(name) || []) {
        const value = await handler(event, ctx);
        if (value !== undefined) result = value;
      }
      return result;
    },
  };
}
