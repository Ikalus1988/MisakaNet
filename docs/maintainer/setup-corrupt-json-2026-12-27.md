# Setup installer: preserve corrupt JSON configs instead of falling back to `{}` — 2026-12-27

Adjacent to the 2026-12-27 read-only scan of MisakaNet (item C1). Only the existing
`packages/misakanet-setup` JSON read-modify-write paths changed; no other installer behavior,
release-please `CHANGELOG.md`, or production state was touched.

## Defect and root cause

`readJson(path, fallback)` in `packages/misakanet-setup/bin/misakanet-setup.mjs` collapsed two
different facts into one: "file does not exist" and "file exists but is not valid JSON". Callers
used a `{}` fallback and then `backup` + `writeText`, so a hand-edited file missing one comma was
silently rebuilt from defaults and lost user data:

- `~/.claude/settings.json` (`--mcp-only` and normal install): a truncated file was rewritten with
  only the installer's hooks/permissions; the user's `permissions.allow` and other keys were lost.
  The run still exited 0 and printed `✓`.
- `~/.codewhale/mcp.json`: a truncated file lost existing `servers` such as `keepme` and was
  rewritten with default timeouts/servers, again with exit 0 and a `✓`.
- `.claude.json`, OpenClaw, the MCP-only target configs, `--verify`, and `--uninstall` had the
  same fallback or silently skipped the unparseable file instead of naming it.

## Fix

- Added `readJsonConfig(path)` with three states: `missing` (ENOENT, or an existing blank file —
  defaults may be created), `invalid` (exists with non-blank content that fails `JSON.parse` or is
  not a top-level JSON object), and `ok`. Added `containerOk(...)` / `claudeSettingsShapeError(...)`
  so structurally wrong containers (`mcpServers`, `servers`, `mcp`, `hooks`, `permissions`,
  `permissions.allow`, event buckets) are refused instead of mutated/dropped.
- Install paths (`installClaude`, `installCodewhale`, `installOpenclaw`, `installMcpOnly`,
  `installMcode`) now preserve an `invalid` file byte-for-byte, emit a `!` manual-step line naming
  the parse error and the file, and do not write or back it up. A target whose config was refused
  returns `false` from its install function and is not counted in `installed` (so a run with only
  corrupt targets exits 1, while another healthy target still updates and exits 0). Existing
  filesystem I/O errors (e.g. `EISDIR`) keep the existing "写入配置失败" path.
- `--verify` now reports corrupt/invalid-shape Claude settings, `.claude.json`, OpenClaw,
  codewhale, and every writable MCP-only config as a `broken` open item (`NOT READY`) instead of
  "MCP 未注册"/"钩子没装". `--uninstall` preserves corrupt files with a clear "已原样保留，未移除"
  warning and makes no false removal claim.
- Valid configs still merge and preserve existing permissions/hooks/env/servers/timeouts; absent
  and blank files are still created; backups for legitimate rewrites are retained.

## Evidence (positive + negative)

- Old-code reproduction before the fix: truncated `.claude/settings.json` → exit 0, file rewritten,
  original permission lost; truncated codewhale `mcp.json` → exit 0, `keepme` lost.
- New tests in `workers/misakanet-setup.test.mjs` (also run by `packages/misakanet-setup`
  `npm test`):
  - corrupt `.claude/settings.json` → exit 1, bytes byte-for-byte unchanged, clear `不是合法 JSON`
    / `已原样保留` message, no `✓` / no backup;
  - corrupt `.claude.json`, codewhale `mcp.json` (with `keepme`), Cursor MCP config, and
    structural invalid shapes (`[]`, `{"servers":[]}`) → unchanged bytes + clear message;
  - corrupt Claude settings plus healthy Codex → exit 0, Codex still configured, corrupt file
    untouched;
  - valid settings/codewhale configs → existing permissions/deny/env/hooks/servers/timeouts/extra
    keys preserved alongside the new entry;
  - absent and blank config files → still created with defaults;
  - `--verify` and `--uninstall` with corrupt configs → clear warnings, no false registered/
    removal claims, bytes unchanged.

## Tests run

- `npm test` in `packages/misakanet-setup` (runs `workers/misakanet-setup.test.mjs` +
  `packages/misakanet-setup/test/verify-offline.test.mjs`): 196 tests, 194 pass, 0 fail, 2 skipped.
- `python scripts/sync_lesson_count.py --check` — all managed counts OK (1381 lessons / 50 domains).
- `python scripts/ci/check_docs_data_copy.py` — OK.
- `python scripts/ci/check_doc_freshness.py` — only the pre-existing `ROADMAP.md:1002` historical
  `377 lessons` warning.
- `python -m pytest tests/test_agent_surface_refs_resolve.py tests/test_docs_data_copy.py -q`
  — 43 passed.
- Packaged-artifact e2e (`npm pack` + global install into a temp prefix + `scripts/e2e-packaged-install.mjs --prefix ... --expect-version 0.11.2`): 17 checks, 16 passed, 1 platform skip (POSIX mode bits on Windows), 0 failed.

## Docs updated

- `packages/misakanet-setup/README.md` Safety section.
- `docs/integrations/codewhale.md` and `docs/integrations/claude-code.md` config notes.
- This maintainer note.

## Rollback

Revert the installer changes and tests; no data migration or schema change is involved.
