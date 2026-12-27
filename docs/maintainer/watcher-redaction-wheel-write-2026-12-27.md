# Watcher draft redaction and wheel-install `write_lesson` fallback (2026-12-27)

Two P1 defects from the 2026-12-27 read-only scan (`B1` and `B2`).

## B1 — watcher drafts stored secrets verbatim

`misakanet/watcher.py::extract_lesson_draft` copied error context lines, the source file
name and the full source path into a draft without any redaction. A failure log containing
a GitHub token, API key, Bearer header, URL credentials, a PEM block or a home directory path
produced a draft that retained all of it, and `python -m misakanet extract --output` wrote that
draft to disk. The `process_file` result also returned the raw `failures` list.

### Fix

- Extracted the redaction implementation shared by the CLI harvester into
  `misakanet/redact.py`: it prefers `scripts.intake_redact` (the repository's single pattern
  source in `workers/lib/redact-patterns.json`) and falls back to built-in patterns when
  `scripts/` is absent, as in a wheel install. `misakanet/cli/harvest.py` now imports it.
- `watcher.extract_lesson_draft` redacts the title stem, displayed file name, full source
  path and the context block before building the draft (block redaction catches multi-line PEM
  blocks).
- `process_file` and the `--stdin` path redact detected failures before returning them, so the
  draft storage, `--json` output and `--output` file all avoid plaintext secrets.
- The `--output` filename stem is redacted and made filesystem-safe, so a secret in the input
  filename cannot leak through the output path.
- Fallback rules include the shared path/email rules so a wheel-only install also does not
  write home paths into drafts.

## B2 — wheel install `write_lesson` raised `ModuleNotFoundError`

`misakanet/server/handlers/write.py` imported `scripts.contribution_queue` unconditionally at
the top of `handle_write_lesson`, before validating arguments. `pyproject.toml` ships only
`misakanet*`, so in an installed wheel every call — including a valid one — raised
`ModuleNotFoundError`. `misakanet/server/protocol.py` only catches this at the process loop and
turns it into a JSON-RPC `-32603` internal error.

### Fix

- Validation (argument object, required fields, token) runs before the local queue import.
- The `scripts.contribution_queue` import is lazy and guarded with `except ImportError`.
- A repository checkout with `scripts/` keeps using the local contribution queue unchanged.
- Without `scripts/`, the validated call is forwarded to the hosted `misakanet_write_lesson`
  tool via `misakanet/remote.py`, with the caller's token in the Authorization header only.
- If the hosted endpoint is unreachable, returns a non-object payload, or
  `MISAKANET_SERVER_LOCAL_ONLY=1` forbids remote calls, the handler returns a structured
  `{submitted: false, error, code, hint}` payload instead of raising. Invalid protocol params
  such as non-object `arguments` still return JSON-RPC `-32602`.

## Regression coverage

New tests reproduce both defects on the pre-fix code and pass after the fix:

- `tests/test_watcher_redaction.py` — direct `extract_lesson_draft` output, `process_file`
  draft + failures, CLI `--output` file, secret filename output name, fallback redaction with
  `scripts.intake_redact` blocked, and a non-secret positive control that preserves readable
  context and draft schema.
- `tests/test_write_lesson_wheel_fallback.py` — valid call with `scripts.contribution_queue`
  blocked forwards to the hosted tool, unreachable hosted path returns structured error, local
  checkout still uses the local queue without touching the network, local-only mode returns a
  structured local error, validation happens before any import/network call, and JSON-RPC
  `tools/call` keeps the request id with no `-32603`.

## Related docs

- `docs/mcp.md` — installed-wheel `misakanet_write_lesson` fallback and structured error shape.

## Rollback

Revert this commit. No data migration, schema change or deployment is involved. No entry is
added to `CHANGELOG.md` — release-please owns it.
