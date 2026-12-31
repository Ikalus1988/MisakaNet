# Served `llms.txt` copy and Claude Code integration tool counts (2026-12-27)

Two documentation/SSOT drift defects from the 2026-12-27 read-only scan (`D1` and `D3`).

## D1 — served `.well-known/llms.txt` lacked the Collection boundary section

`docs/llms.txt` linked the collection-boundary page (`## Collection boundary` + URL), but the
served copy `docs/.well-known/llms.txt` did not. The two files are one logical surface served at
two paths, and `scripts/sync_lesson_count.py` registered count rows for both while only rewriting
the numbers in each — so any non-count section added to the source silently missed the served
copy. `tests/test_collection_boundary_page.py` read only `docs/llms.txt`, and both
`sync_lesson_count.py --check` and that test stayed green with the served copy missing the link.

### Fix

- `docs/llms.txt` stays the canonical source; `docs/.well-known/llms.txt` is now generated from it.
- `scripts/sync_lesson_count.py` adds `llms_copy_problems(root)` and `sync_llms_copy(root)`: the
  normal sync run copies the canonical file to the served path, and `--check` fails with a named
  `served llms.txt copy drift` error when they differ. `update_lessons_json.py`'s daily count
  refresh invokes the same copy step, so the daily regeneration cannot leave the served copy behind.
- The named dist generator (`publish-dist.yml` -> `sync_lesson_count.py`) runs the same script, so
  the published tree is generated from the same source; `docs/_headers`, `docs/_routes.json` and
  the other build scripts do not generate a separate copy.
- `tests/test_collection_boundary_page.py` now checks both paths and has a tmp-root fixture that
  deletes the collection-boundary line from the served copy and asserts the check fails.
- `tests/test_lesson_count_ssot.py` pins canonical/served identity and exercises the CLI `--check`
  failure + sync recovery on a tmp root.

## D3 — Claude Code guide still claimed seven hosted MCP tools

`docs/integrations/claude-code.md` said "the seven MCP tools" in the mode B table and "the same
seven tools" for the offline stdio alternative. The hosted endpoint serves 8 tools and the local
stdio server serves 11 (hosted 8 plus three local-only tools), so the second sentence also
conflated two different surfaces. `tests/test_mcp_tool_count_ssot.py` did not read this page at
all; its managed-surface list could stay green while this live integration guide drifted.

### Fix

- Mode B now says "the 8 hosted MCP tools"; the offline alternative says "the 11 local stdio tools
  from the local corpus" (separate local wording, not the hosted set).
- `docs/integrations/claude-code.md` is registered as a hosted-count surface and as a stdio-count
  surface in `tests/test_mcp_tool_count_ssot.py`. The hosted pattern accepts digits or a
  spelled-out small number, so the old literal "the seven MCP tools" is reported as a 7-vs-8 count
  mismatch rather than slipping past the regex as a missing phrase.
- Fake-root fixtures copy the page and mutate it to "7" / "seven" / old wording (must fail) and
  mutate the local stdio sentence to 10 (must fail against 11).
- Historical "7 tools" records (`docs/data/lessons.json`, `docs/field-reports/**`, maintainer
  handoffs, Glama listings, dated status evidence) are deliberately untouched; only the live
  integration guide is fixed.

## Verification

Pre-fix reproduction (origin/main before this change):

- `grep -n "Collection boundary\|collection-boundary" docs/llms.txt docs/.well-known/llms.txt`
  showed only `docs/llms.txt` hits; `tests/test_collection_boundary_page.py` passed (4 passed) and
  `python scripts/sync_lesson_count.py --check` passed (`1381` lessons / `50` domains).
- `grep -n "seven MCP tools\|same seven tools" docs/integrations/claude-code.md` showed lines 11
  and 75; `grep -n "claude-code" tests/test_mcp_tool_count_ssot.py` had no hits.

Post-fix checks:

- `python scripts/sync_lesson_count.py --check` -> `✅ every managed lesson count == 1381`,
  `✅ every managed domain count == 50`; `diff -u docs/llms.txt docs/.well-known/llms.txt` -> no diff.
- `python scripts/ci/check_docs_data_copy.py` -> OK; `python scripts/ci/check_doc_freshness.py --check`
  -> only the pre-existing historical `ROADMAP.md:1002` warning.
- `python -m pytest tests/test_collection_boundary_page.py tests/test_mcp_tool_count_ssot.py
  tests/test_lesson_count_ssot.py tests/test_site_pages_are_reachable.py tests/test_docs_data_copy.py
  tests/test_published_contracts.py tests/test_integration_docs_truth.py tests/test_console_utf8.py
  tests/test_mcp_url_delimiters.py tests/test_dist_publisher.py tests/test_auto_merge_docs.py
  tests/test_agent_surface_refs_resolve.py tests/test_mcp_capability_parity.py -q` -> 195 passed.

## Rollback

Revert this commit. No data migration, schema change or deployment is involved. No entry is added
to `CHANGELOG.md` — release-please owns it.
