# Local register node-id collision and NaN trust score (2026-12-27)

Two defects from the 2026-12-27 read-only scan (`B5` and `B6`).

## B5 — `_node_id_for_client` collided at the 336th client and could reuse a token

`misakanet/server/handlers/status.py::_node_id_for_client` derived a local node id as
`Misaka{int(sha256("misakanet:" + client_id)[:8], 16) % 100000:05d}`. That is an
8-hex-digit prefix squeezed into a 100000-value space, so two different `client_id`s
collide after roughly 336 registrations by the birthday bound, and the second client
then read the first client's stored token from `_registered_tokens().get(node_id)`
(reported as `reused: true`).

Pre-fix reproduction on `HEAD` (`189418c7b`; old `status.py` / `evidence.py` loaded from `git show HEAD:...`):

- enumerating 400 sequential clients: `client-00000031` and `client-00000335` both
  derived `Misaka79162` (336th client);
- registering both in sequence returned `node_id` equal, `token` equal, and
  `reused: true` for the second client — token mixed across identities;
- `_legacy_node_id_for_client("client-00000031") == "Misaka79162"` is kept as a pin
  for the old derivation.

### Fix

- `_node_id_for_client` now uses the full SHA-256 digest modulo `10**16` and formats
  it as `Misaka` + 16 zero-padded decimal digits. The `Misaka<digits>` shape stays
  compatible with `Misaka\d+` consumers (`scripts/add_provenance.py`, UI regexes),
  and zero-padding keeps derived ids disjoint from the worker's 5-digit sequential
  `Misaka#####` ids. The remote worker `nextNodeCounter` path is untouched.
- Current-format registrations still read back by `node_id` through
  `_registered_tokens()`. Legacy `Misaka#####` records store their `client_id`
  alongside the token; the new `_registered_client_tokens()` reads only those
  non-current-format records by `client_id`, so the same client recovers its existing
  token and migrates to the wider id on its next `misakanet_register` call. A legacy
  record is never handed to a different `client_id`, even one that collided on the old
  5-digit id.
- `_legacy_node_id_for_client` retains the old derivation for compatibility tests and
  migration diagnostics; it is never used for new registrations.
- The anonymous (no `client_id`) path keeps its existing random `Misaka#####` node
  behavior.

## B6 — `trust_score` returned 1.0 for NaN quality

`misakanet/evidence.py::trust_score` computed `max(0.0, min(1.0, quality))`. In
Python, comparisons with `NaN` are `False`, so `min(1.0, nan)` / `max(0.0, nan)`
returned `1.0` (and therefore full trust with E4). `trust_score(float("nan"), "E4")`,
`trust_score("nan", "E4")` and `+inf` all returned `1.0` before the fix.

### Fix

- After the `float()` conversion, non-finite values (`NaN`, `+inf`, `-inf`, including
  `"nan"` / `"inf"` string forms) are normalised to `0.0`: malformed quality is
  treated as zero trust, never full trust. Finite values keep the existing `[0, 1]`
  clamp (`5.0 -> 1.0`, `-3 -> 0.0`), `None` / nonsense strings remain `0.0`, and the
  E0–E4 weights are unchanged.
- Documented the non-finite rule in `docs/trust-semantics.md` under the trust score
  formula.

## Regression coverage

New tests reproduce the defects on the pre-fix code and pass after the fix:

- `tests/test_register_client_id.py`
  - 12,000 sequential clients produce 12,000 distinct 16-digit node ids;
  - the old colliding pair (`client-00000031` / `client-00000335`) gets separate node
    ids and tokens, no `reused`;
  - a legacy colliding node-id token map does not leak A's token to B;
  - a legacy `Misaka79162` record for A is reused by `client_id` with the same token,
    migrated to the wider node id in the saved record, and the old record stays
    readable; B never inherits A's legacy token;
  - existing same-client stability / malformed-client-id / no-`client_id` tests keep
    passing unchanged.
- `tests/test_evidence_levels.py`
  - `NaN`, `"nan"`, `" NaN "`, `+inf`, `-inf`, `"inf"`, `"-inf"` all return `0.0` for
    E4 and E0;
  - finite contract unchanged: `0.0 -> 0.0`, `0.5 -> 0.5`, `1.0 -> 1.0`,
    `0.8/E0 -> 0.56`, `5.0/E4 -> 1.0`, `-3 -> 0.0`, `None` and `"nonsense" -> 0.0`.

## Verification

Targeted suite (after fix):

```
python -m pytest tests/test_register_client_id.py tests/test_evidence_levels.py \
  tests/test_mcp_protocol_sibling_bounds.py tests/test_usage_meter.py \
  tests/test_submit_usage.py -q
# 148 passed
```

Broader related suite (`status`/`evidence`/`usage`/`token`/identity + MCP server/doc
tests):

```
python -m pytest tests/test_register_client_id.py tests/test_evidence_levels.py \
  tests/test_evidence_distribution.py tests/test_evidence_badges_are_the_scale.py \
  tests/test_usage_meter.py tests/test_usage_meter_bounds.py tests/test_submit_usage.py \
  tests/test_mcp_server.py tests/test_mcp_protocol_sibling_bounds.py \
  tests/test_register_issue.py tests/test_register_page.py tests/test_node_status.py \
  tests/test_lesson_status_reaches_the_index.py tests/test_lesson_status_vocabulary.py \
  tests/test_mcp_http_server.py -q
# 295 passed, 2 skipped
```

Repo gates:

```
python scripts/sync_lesson_count.py --check   # every managed count/domain == 1381 / 50
python scripts/ci/check_docs_data_copy.py        # docs/data copies match data/lessons.json
python scripts/ci/check_doc_freshness.py         # only pre-existing ROADMAP historical warning
```

Pre-fix code run in isolation (old `status.py` / `evidence.py` from `HEAD`) produced red
evidence: first collision at client 336 (`Misaka79162`), the second client got the
first client's token with `reused: true`, and `trust_score(nan/"nan"/inf, "E4") == 1.0`.

## Related docs

- `docs/mcp.md` — local stdio derives the node id in the wider 16-digit namespace and
  reads legacy `Misaka#####` records by `client_id`, migrating them on the next call.
- `docs/trust-semantics.md` — non-finite quality scores normalise to `0.0`.

## Rollback

Revert this commit. No schema change, deployment or data migration is required:
existing usage-meter records remain in place and legacy records are only read, never
rewritten. No entry is added to `CHANGELOG.md` — release-please owns it.
