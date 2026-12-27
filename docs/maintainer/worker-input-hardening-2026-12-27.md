# Worker input validation, quota and body-limit hardening — 2026-12-27

Adjacent to the 2026-12-27 read-only scan (A1–A8) of `workers/register-proxy-sw.js`. These are
defect fixes in existing public routes/tools; the public preflight/open-tool policy and
`agent.json` are deliberately unchanged (owner decision).

## Defects and fixes

| # | Site | Defect | Fix |
| --- | --- | --- | --- |
| A1 | `misakanet_preflight` | No quota at all, despite the schema promising anonymous calls are rate-limited by the read burst; every call ran `loadLessons` | Consume the same `rate_read` burst quota as `search`/`get_lesson`, before `loadLessons`; refusal is the same tool-level result with `trust_notice`/hint. Open-tool gate now also verifies a presented token to set `identityVerified`, so a registered token really bypasses the anonymous burst limit (this was also false for the other open read tools). |
| A2 | `misakanet_preflight` | `intent.toLowerCase()` / `(context || "").toLowerCase()` threw TypeError on non-strings; SSE re-framed it as `-32603` with `id: null` | Type-check `intent`/`context` before dispatch; return JSON-RPC `-32602 Invalid params` preserving the request `id` on both JSON and SSE paths. No `String()` coercion. |
| A3 | `POST /api/intake` | `JSON.parse(redactSecrets(JSON.stringify(context)).slice(0,1000))` sliced serialized JSON, crashing on any >1KB object context | Redact recursively first, then trim the parsed structure to ≤1000 UTF-8 bytes with fair-share field budgets; stored record is always valid JSON and still redacted. |
| A4 | `POST /api/intake` | 8KB max only checked `Content-Length`; header-less/chunked 20KB bodies passed | Stream-read with an 8192-byte ceiling on actual UTF-8 bytes (declared header kept as fast reject); >8192 returns 413 before quota/storage. |
| A5 | `POST /api/helpful` | JSON `null` (also arrays/primitives) hit `voteBody.lesson_id` and threw uncaught TypeError | Validate plain object body before touching fields; otherwise 400 `Invalid body`. |
| A6 | `/` and `/api/register` | JSON `null` hit `body.agent_type`; non-string `agent_type` hit `sanitizeIdentifier` `.replace` | Validate plain object body and string `agent_type` before sanitization; 400. `sanitizeIdentifier` now returns `""` for non-strings. |
| A7 | `POST /api/feedback` | Batch array paid 1 quota unit but wrote N `feedback:<uuid>` keys; no array/body ceiling | Body ≤16KB (actual bytes, 413), batch ≤20 entries (400), entries must be plain objects, quota charged by number of valid entries (15 entries in one request → 429, zero keys), malformed entries dropped before charging. |
| A8 | MCP `misakanet_register` | `agent_type` stored/echoed raw (object/array/number, 200 chars, newlines) | Non-string rejected with `invalid_agent_type` before any key write; strings sanitized with `sanitizeIdentifier(…, MAX_AGENT_TYPE)` (30) and empty/omitted → `"unknown"`, matching HTTP registration. |

## Invariants

- Existing anonymous single-call behavior is unchanged; the burst boundary is still
  `READ_BURST_LIMIT` per minute and a verified Bearer token bypasses it.
- MCP tool-level errors remain HTTP 200 tool results (same as the other read tools); HTTP routes
  use 400/413/429 as above.
- `/api/intake` stores `context` as a JSON value ≤1000 bytes with secrets redacted before trimming.
- No tool schema, tool count, public `agent.json` surface, or release-please `CHANGELOG.md` entry
  changed.

## Regression coverage

`workers/preflight-intake-hardening.test.mjs` drives the real `worker.fetch` for every item above,
including both sides of each guard (anonymous loop to refusal + token bypass; allowed-corpus control
vs no-corpus-read on refusal; invalid params on JSON+SSE with matching ids and a valid control; >1KB
redacted context + native JSON values; header-less 20KB vs exact-8192 bytes + CJK bytes; null/array
bodies; 15-entry batch 429 with zero keys vs valid 3-entry batch; non-string/oversized/control-char
`agent_type` with stored `node:`/`mcp_token:` assertions).

## Rollback

Each fix is local to `workers/register-proxy-sw.js` (plus `sanitizeIdentifier` in
`workers/lib/utils.js`). Reverting the commit restores prior behavior with no data migration; records
already written keep their existing shape.
