# L1 search cache fingerprint and canonical draft domains (2026-12-28)

Two P2 findings from the 2026-12-27 read-only scan (`B3` and `B4`).

## B3 — L1 search cache ignored content edits and docs past the first 100

`misakanet/search/engine.py::_search_cached` keyed its L1 cache on
`hash(tuple(sorted(d.filepath.name for d in docs[:100])))`: only the first 100 **filenames**,
no content and no metadata. Editing a lesson in place kept the same key, so a long-lived process
returned the old score/hits; an edit or addition past the 100th document was invisible to the key.
The reproduction in the scan showed the same query score staying at `0.165` after changing the
matched body from `"alpha only"` to `"omega is now here omega"`.

### Fix

- Added `_corpus_fingerprint(docs)` in `misakanet/search/engine.py`. It produces a deterministic
  `blake2b` digest over **all** documents (sorted by repo path), including each document's
  content and the metadata `_rank_docs_impl` scores (`title`, `domain`, `status`, `reference`,
  `scope`, `source`, `tags`, `language`, `evidence_level`, `mtime`).
- `_search_cached` uses this digest in the cache key instead of the filename-only `hash(...)`.
  Cache-hit filtering and stored full-ranking shape are unchanged.
- Tradeoff: hashing the already-loaded in-memory corpus costs ~48 ms on this 1,381-lesson
  checkout, versus ~526 ms for a ranking miss (cache hit ~57 ms total). It avoids a disk walk and
  catches same-size/same-mtime edits that a stat-only key could miss. No corpus content is re-read
  from disk by the fingerprint.
- `_doc_cache_id` now falls back to `str(filepath)` for paths outside `REPO`, matching
  `_display_path`, instead of raising `ValueError` when building a key/map.

## B4 — watcher and harvester drafts wrote non-canonical `domain: "general"`

`misakanet/watcher.py::extract_lesson_draft` and `misakanet/cli/harvest.py::harvest_from_file`
hardcoded `domain: "general"`. `data/domains.json` has no canonical `general` and no alias for
it, and `scripts/lesson_gate.py` accepts only canonical values, so every generated draft failed
the gate on its domain (the same defect `misakanet/tombstone_render.py` already documented for
its old fallback in #3645).

### Fix

- Extended `misakanet/tombstone_render.py` with `_alias_domains()` and `normalize_domain()`:
  canonical values pass through, aliases from `data/domains.json` map to their canonical target
  (for example `ops` → `devops`, `web` → `frontend`), and empty/unknown values fall back to the
  existing canonical `DEFAULT_DOMAIN` (`devops`). No change to `data/domains.json` was needed.
- `watcher.extract_lesson_draft` and `harvest.harvest_from_file` now accept an optional `domain`
  argument (normalized via `normalize_domain`) and otherwise infer the domain from the failure
  text with the existing tombstone keyword rules (`_infer_domain`), falling back to `devops`.
  Generated frontmatter keeps the same schema and the redaction behavior from #7150.

## Regression coverage (positive, negative, anti-false-green)

New files reproduce the defects on the pre-fix code and pass after the fix:

- `tests/test_search_cache_fingerprint.py` — same-path content edit changes the ranking
  (not just a path/name change), edit of doc #105 and addition of a 106th doc invalidate the
  cache, an unchanged corpus still hits L1 without re-running `_rank_docs_impl`, and a real
  file rewrite through `_load_docs_cached` produces the new score.
- `tests/test_draft_domain_canonical.py` — reads the real `data/domains.json` / `lesson_gate`
  vocabulary (no copied constants), asserts watcher and harvester defaults and inferred domains
  are canonical and not `general`, explicit canonical/alias/unknown domains normalize correctly,
  and `lesson_gate.validate_file` reports no canonical-vocabulary error for a watcher draft.

Evidence on the old code (tests run with the four `misakanet/` changes stashed):
`12 failed, 1 passed` — all 12 defect tests red, only the unchanged-corpus cache-hit control
passing. After the fix: `13 passed`.

Related suites: `227 passed` across cache/thread/TTL/watcher/harvest/tombstone/domain/
lesson_gate/local BM25/query-alias/fail-fast tests, plus `105 passed` across the remaining
tombstone/search suites; `scripts/sync_lesson_count.py --check` and
`scripts/ci/check_docs_data_copy.py` both pass.

## Scope and rollback

Only draft generation (`watcher`/`harvest`), the search L1 fingerprint, and shared domain
normalization changed. No corpus lessons, `data/domains.json`, release-please `CHANGELOG.md`,
deployment, or production data were touched. Revert this commit to roll back; no data migration
or schema change is involved.
