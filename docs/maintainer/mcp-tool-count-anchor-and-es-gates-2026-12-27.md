# MCP tool-count anchor and Spanish README gates — 2026-12-27

## Defect

Two independent drift surfaces were left behind when the agent-facing docs moved:

1. **The MCP tool-count reader still anchored to `AGENTS.md` §3.2.** The slim
   agent-rules pass deletes the hand-kept §3.2 tool table, but
   `scripts/sync_lesson_count.py::documented_hosted_tools` (and therefore
   `canonical_mcp_tools`), the packaged-install e2e parser, and several tests
   still parsed that section. With the table gone they raise instead of
   measuring:
   - `canonical_mcp_tools` raises `ValueError: AGENTS.md has no §3.2 tool table`;
   - `packages/misakanet-setup/scripts/e2e-packaged-install.mjs` dies at module
     load in `documentedRemoteTools()`;
   - `tests/test_mcp_tool_count_ssot.py` fails 25 tests when run against a tree
     whose `AGENTS.md` has no §3.2 table.
   The remaining live reference is `docs/mcp.md`'s **hosted** row, which
   already derives the hosted set from the **local stdio** row (`11` names
   `**minus**` the three local-only tools), plus the worker registration as the
   measurement.
2. **`README.es.md` was in none of the tool-count / snapshot gates.**
   `tests/test_mcp_tool_count_ssot.py` pinned the hosted and stdio counts on
   `README.md`, `README.ja.md`, and `README.zh-CN.md` (two tables), and
   `tests/test_benchmark_claims.py::DEMOTED_READMES` asserted the
   `docs/benchmarks/latest.json` link on only the `en` / `zh-CN` / `ja`
   READMEs. Spanish was unpinned.

## Fix

- `documented_hosted_tools()` now reads `docs/mcp.md`: it finds the unique
  `**local stdio**` and `**hosted**` table rows, applies the hosted row's own
  `**minus**` (or `**plus**`) derivation to the stdio names, and raises on a
  missing / duplicated row or an empty derivation. `canonical_mcp_tools()` keeps
  comparing that set against `workers/register-proxy-sw.js`; the canonical
  count stays **8** (matching the 8 registered tools).
- The e2e script applies the same derivation from `docs/mcp.md` (also raising
  on missing / duplicate rows), so its live check compares the endpoint against
  the maintained surface table with no `AGENTS.md` dependency.
- `tests/test_mcp_tool_count_ssot.py` moves the reader failure-mode fixtures to
  `docs/mcp.md`, removes the AGENTS.md heading test in favour of a check that
  the hosted row's printed number matches its derivation, drops `AGENTS.md`
  from the fixture entirely (proving independence), and updates red-fixture
  targets.
- Registered `README.es.md` in the three tables:
  - hosted `8 herramientas` pattern in `HOSTED_COUNT_SURFACES`;
  - stdio `incluye 11` pattern in `STDIO_COUNT_SURFACES`;
  - `DEMOTED_READMES` in `tests/test_benchmark_claims.py`, extending the
    `latest.json` link assertion to the Spanish README.
  The existing Spanish wording/numbers were verified to match (`8` / `11` and
  the `latest.json` link on line 148); only gates were added, no prose edit.
- Updated remaining active `AGENTS.md` §3.2 pointers in comments/docstrings and
  the user-facing docs (`README.zh-CN.md`, `ROADMAP.md`,
  `docs/enterprise/index.html`) to `docs/mcp.md`, and fixed
  `test_mcp_capability_parity.py`'s stale label.

## Evidence

- **Red before fix** (on the old reader, with `AGENTS.md` §3.2 stripped):
  - Python `canonical_mcp_tools(tmp_root)` → `ValueError: AGENTS.md has no §3.2
    tool table`;
  - copied e2e script `--list-checks` exit `1` with the same §3.2 error;
  - `pytest tests/test_mcp_tool_count_ssot.py` → `25 failed, 12 passed`.
- **Green after fix**:
  - `pytest tests/test_mcp_tool_count_ssot.py tests/test_benchmark_claims.py
    tests/test_mcp_capability_parity.py tests/test_mcp_doc_surface.py
    tests/test_mcp_tool_surface_matches_docs.py
    tests/test_agent_surface_refs_resolve.py tests/test_lesson_count_ssot.py
    tests/test_site_facts_ssot.py tests/test_readme_entry_points_agree.py
    tests/test_mcp_url_delimiters.py tests/test_no_workflow_pushes_to_main.py`
    → `182 passed`;
  - `canonical_mcp_tools` on a temp root containing only `docs/mcp.md` and the
    worker (no `AGENTS.md` at all) → `8`;
  - copied e2e script `--list-checks` on the same no-`AGENTS.md` tree → exit `0`;
  - `node --test workers/misakanet-setup.test.mjs` → `178 pass, 2 skipped`;
  - packaged tarball e2e: offline checks `17 pass, 1 skipped`; live
    `live-endpoint-serves-the-documented-tools` passed (`8 tools, foreign
    Origin refused`); `--inject leftover-temp` went red as required. The other
    live check (`live-the-config-we-wrote-actually-works`) failed to obtain a
    registration token in this environment — unrelated to the parser change,
    tracked as an environment/live-endpoint observation for the PR.
  - `python3 scripts/sync_lesson_count.py --check`,
    `python3 scripts/sync_site_facts.py --check`, YAML parse of
    `update-badges.yml`, and `node --check` of the e2e script all pass.

## Deliberately unchanged

- No change to the canonical count (still `8`), the worker tool registration,
  the open-tool list in `docs/.well-known/agent.json`, the
  `me_inbox`/`preflight` contract, or `device_version` identity masking.
- No edit to `CHANGELOG.md` — release-please owns it.

## Open follow-up

- The slim `AGENTS.md` change that removes §3.2 lives separately; this patch
  is safe both with and without that table. Its README translations still link
  `AGENTS.md#33-注册与配额` for the registration/quota note, which should be
  retargeted by whichever change moves §3.3.
