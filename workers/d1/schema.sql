-- MisakaNet D1 Lesson Service — schema (PRD ④)
-- Apply: wrangler d1 execute misakanet-db --remote --file=workers/d1/schema.sql

CREATE TABLE IF NOT EXISTS lessons (
  id TEXT PRIMARY KEY,          -- slug (filename without .md)
  title TEXT NOT NULL,
  domain TEXT,
  status TEXT DEFAULT 'published',
  language TEXT DEFAULT 'en',
  tags TEXT,                    -- JSON array
  path TEXT,                    -- repo path, e.g. lessons/core/foo.md
  problem TEXT,                 -- first ~2000 chars of Problem/描述 section
  root_cause TEXT,
  solution TEXT,
  verification TEXT,
  content_md TEXT,              -- full markdown body (after frontmatter)
  frontmatter TEXT,             -- raw frontmatter JSON
  summary TEXT,                 -- short summary from lessons.json
  created TEXT,
  updated TEXT,
  synced_at TEXT,               -- sync run timestamp
  checksum TEXT                 -- content hash for repo<->D1 reconciliation
);

CREATE INDEX IF NOT EXISTS idx_lessons_domain ON lessons(domain);
CREATE INDEX IF NOT EXISTS idx_lessons_status ON lessons(status);
CREATE INDEX IF NOT EXISTS idx_lessons_updated ON lessons(updated);
CREATE INDEX IF NOT EXISTS idx_lessons_created ON lessons(created);
-- `MAX(synced_at)` (the corpus-change fingerprint read by refreshSearchIndex) scans every lesson
-- row without this index: measured 2026-12-26 at 132 calls/day, 179,323 rows read (1,358/call),
-- 4.4s of the worker's top-10 D1 time. A covering index turns SQLite's MAX() into a one-entry
-- lookup. Also created at runtime by ensureLessonsSyncedAtIndex so a worker deploy alone lands it.
CREATE INDEX IF NOT EXISTS idx_lessons_synced_at ON lessons(synced_at);

-- Sync ledger: one row per successful sync run (audit + reconciliation)
CREATE TABLE IF NOT EXISTS lesson_sync_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_at TEXT NOT NULL,
  source_commit TEXT,
  total INTEGER NOT NULL,
  upserted INTEGER NOT NULL,
  deleted INTEGER NOT NULL DEFAULT 0,
  checksums TEXT               -- JSON: {id: checksum} for reconciliation
);

-- PRD ③: intake pipeline drafts. Each intake (MCP submit_intake / email /
-- crash tombstone) gets a row here after parse→classify→draft→precheck; a
-- maintainer reviews it (via the linked GitHub issue) and promotes it into
-- the lessons/ table (or the repo) on approval.
CREATE TABLE IF NOT EXISTS lesson_drafts (
  id TEXT PRIMARY KEY,          -- draft slug
  kind TEXT NOT NULL,           -- missing_lesson | stale_lesson | new_lesson_candidate | question
  source TEXT,                  -- mcp | email | tombstone | api
  source_id TEXT,               -- original intake id (dedup key), e.g. issue-1234
  status TEXT DEFAULT 'draft',  -- draft | prechecked | review | approved | rejected | merged
  title TEXT,
  domain TEXT,
  tags TEXT,                    -- JSON array
  problem TEXT,
  root_cause TEXT,
  solution TEXT,
  verification TEXT,
  content_md TEXT,              -- generated lesson draft (frontmatter + body)
  precheck TEXT,                -- JSON report: {score, issues[], verified}
  issue_number INTEGER,         -- linked GitHub review issue
  issue_url TEXT,
  created TEXT,
  updated TEXT,
  UNIQUE(source_id, kind)       -- idempotency: same intake never processed twice
);

CREATE INDEX IF NOT EXISTS idx_drafts_status ON lesson_drafts(status);
CREATE INDEX IF NOT EXISTS idx_drafts_kind ON lesson_drafts(kind);
CREATE INDEX IF NOT EXISTS idx_drafts_source ON lesson_drafts(source_id);

-- PRD ④ #1357: usage analytics — which lessons are searched/viewed,
-- which queries miss (knowledge gaps), latency/error signal. Written
-- asynchronously via ctx.waitUntil so hot paths are not blocked.
CREATE TABLE IF NOT EXISTS lesson_usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event TEXT NOT NULL,          -- 'search' | 'get_lesson' | 'no_match'
  query TEXT,                   -- search query (if applicable)
  lesson_id TEXT,               -- lesson accessed (if applicable)
  domain TEXT,                  -- lesson domain
  ip TEXT,                      -- anonymized (first 2 octets, e.g. 192.168.0.0)
  user_agent TEXT,              -- agent name/version (truncated 80)
  created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_usage_event ON lesson_usage(event);
CREATE INDEX IF NOT EXISTS idx_usage_created ON lesson_usage(created_at);
CREATE INDEX IF NOT EXISTS idx_usage_event_created ON lesson_usage(event, created_at);

-- `lessons_fts` (PRD ④ #1356, FTS5) — DELETED with the second search implementation (issue #2121).
-- Ranked search is served from the worker's single BM25 index (`worker_search_index`); see
-- workers/register-proxy-sw.js, GET /api/lessons?q=. Existing databases may still carry the table;
-- `DROP TABLE IF EXISTS lessons_fts;` is an ops cleanup, not a deploy prerequisite.

-- PRD ⑤ #1396: async question intakes — durable state + answer delivery.
-- One row per question-kind intake issue. The worker records 'pending' on
-- submit; a sync (scripts/sync_answered_questions.py / cron) flips answered
-- rows and stores the maintainer's answer; re-submitting the same question
-- returns the answer, and misakanet_search surfaces answered rows as FAQ
-- hits — pull-based delivery, no push channel.
CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_number INTEGER UNIQUE NOT NULL,
  dedup_hash TEXT,               -- content hash, same scheme as intake_dedup KV key
  problem TEXT NOT NULL,
  source TEXT DEFAULT 'mcp',
  status TEXT DEFAULT 'pending', -- pending | answered | closed
  answer TEXT,                   -- maintainer answer markdown (answered only)
  answer_comment_id INTEGER,     -- GitHub comment id that carries the answer
  issue_url TEXT,
  created TEXT DEFAULT (datetime('now')),
  answered_at TEXT,
  updated TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_questions_status ON questions(status);
CREATE INDEX IF NOT EXISTS idx_questions_dedup ON questions(dedup_hash);

-- #6390 (stage 2): a `kind="question"` intake is no longer its own issue — it is one comment on
-- that ISO week's `Questions — YYYY-Www` digest, so several questions share one issue_number and
-- `questions`' `issue_number INTEGER UNIQUE` would overwrite the first one on every insert.
--
-- A sibling table, not a rebuild: this file is create-only and is re-applied to production on
-- every push to `lessons/**` (and daily), so `ALTER TABLE` is not idempotent and a
-- copy → drop → rename block would be a data-loss window on a live table, not a migration.
-- One row per question, keyed by the dedup hash instead of by the issue. The per-issue path
-- keeps writing `questions`; #6390 §3 says the two coexist and the 449 in-flight issues are not
-- migrated. If this repository ever grows a migration mechanism, the two tables fold together.
CREATE TABLE IF NOT EXISTS digest_questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dedup_hash TEXT UNIQUE NOT NULL, -- content hash, same scheme as `questions.dedup_hash`
  digest_issue INTEGER NOT NULL,   -- the week's container issue
  comment_id INTEGER NOT NULL,     -- the comment carrying `<!-- question:<dedup8> -->`
  problem TEXT NOT NULL,
  source TEXT DEFAULT 'mcp',
  status TEXT DEFAULT 'pending',   -- pending | answered | closed
  answer TEXT,                     -- maintainer answer markdown (answered only)
  answer_comment_id INTEGER,       -- GitHub comment id that carries the answer
  issue_url TEXT,                  -- the comment's permalink, not the digest's URL
  created TEXT DEFAULT (datetime('now')),
  answered_at TEXT,
  updated TEXT DEFAULT (datetime('now'))
);
-- The answer sync and the digest population both ask "what is still pending"; `me_inbox` asks
-- "what week is this question in" (so a re-rendered digest can be rebuilt from rows, not the thread).
CREATE INDEX IF NOT EXISTS idx_digest_questions_status ON digest_questions(status);
CREATE INDEX IF NOT EXISTS idx_digest_questions_digest ON digest_questions(digest_issue);

-- B (#6686): zero-human-review answer intake, quarantine first.
--
-- The table is deliberately **create-only**. `schema.sql` is re-applied to production on every
-- lessons push and daily by `sync-d1.yml`, so `ALTER TABLE` here is not a migration path. The
-- worker's `questions` row stays `pending` until a future promotion path writes the answer; the
-- quarantine snapshot and its provenance live here so a future run can promote or revoke it
-- without re-reading a thread that may have changed.
--
-- `comment_id` is the idempotency key. `idx_answer_acceptances_promoted_question` permits at most
-- one **promoted** candidate per question; quarantined candidates may accumulate, because a first
-- weak reply must not permanently block a later real answer from entering the table. `confirmation_points`
-- is the weighted score from #6686: TRUSTED=2, established NONE=1, bot/new/author=0, cluster issue
-- authors +1 each (max +2); >=2 is eligible, never a three-reporter hard gate.
CREATE TABLE IF NOT EXISTS answer_acceptances (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  surface TEXT NOT NULL CHECK (surface IN ('questions','digest_questions')),
  question_key TEXT NOT NULL,        -- issue_number decimal string; digest dedup8 reserved
  issue_number INTEGER,
  dedup_hash TEXT,
  comment_id INTEGER NOT NULL UNIQUE,
  comment_url TEXT NOT NULL,
  author_login TEXT NOT NULL,
  author_id INTEGER,
  author_association TEXT NOT NULL DEFAULT '',
  answer_created_at TEXT NOT NULL,
  answered_at TEXT NOT NULL DEFAULT (datetime('now')),
  accepted_at TEXT NOT NULL DEFAULT (datetime('now')),
  promotion_path TEXT NOT NULL DEFAULT 'quarantine', -- immediate | quarantine
  observation_until TEXT NOT NULL,
  policy_version TEXT NOT NULL,
  rules_json TEXT NOT NULL,
  structure_json TEXT NOT NULL DEFAULT '{}',
  body_sha256 TEXT NOT NULL,
  answer_snapshot TEXT NOT NULL,
  confirmation_points INTEGER NOT NULL DEFAULT 0,
  confirmations_json TEXT NOT NULL DEFAULT '[]',
  reporters_json TEXT NOT NULL DEFAULT '[]',
  evidence_urls_json TEXT NOT NULL DEFAULT '[]',
  negative_reports_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'quarantined'
    CHECK (status IN ('quarantined','promoted','revoked')),
  promoted_at TEXT,
  revoked_at TEXT,
  revoked_reason TEXT,
  last_checked_at TEXT,
  created TEXT NOT NULL DEFAULT (datetime('now')),
  updated TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_answer_acceptances_promoted_question
  ON answer_acceptances(surface, question_key)
  WHERE status = 'promoted';
CREATE INDEX IF NOT EXISTS idx_answer_acceptances_status
  ON answer_acceptances(status, observation_until);

-- ── Counters & telemetry (KV → D1, issues #1647-#1649, 2026-09-12) ──────────
-- Why this exists: KV's free tier caps *distinct keys written per day* (1,000), and a
-- same-key rewrite is exempt. So the paths that need a new key per request or per entity
-- are the ones that die first — proven live on 2026-09-12, when `misakanet_register`
-- (which writes `node:<id>` and `mcp_token:<token>`, both new every call) failed with
-- `KV put() limit exceeded for the day.` while the cron's index rewrite kept succeeding.
-- Counters are rows, not keys, and D1 allows ~100k row writes/day on the free tier.
--
-- One table serves them all: `scope` names the counter family, `bucket` the subject
-- (ip, ip:minute, traffic class, query) and `period` the window. A single
-- `INSERT … ON CONFLICT … RETURNING count` increments atomically, which the KV
-- read-modify-write never did.
--
-- Retention: rows are small and periodic. `scripts/prune_counters.py` (issue #1649)
-- is not required for correctness; anything older than the longest window (30 days for
-- traffic monthly) can be deleted at leisure.
--
-- **Which database**: production writes counters to `misakanet-ops` (binding
-- `MISAKANET_OPS_D1`), and every reader reads it there. This DDL is applied to the main
-- database, so it is the **fallback home** for a deployment that has no ops binding —
-- `opsD1(env)` in the worker falls back to the main binding, and in that deployment this
-- table is the live one. The main database's copy in *this* deployment was archived to R2
-- and emptied on 2026-11-12 (#4696); seeing rows here again means a reader or a writer
-- fell back, which is a finding, not routine.
CREATE TABLE IF NOT EXISTS counters (
  scope      TEXT NOT NULL,   -- rate_read | rate_feedback | rate_intake | rate_connect | signal_rate | traffic | traffic_monthly | gap
  bucket     TEXT NOT NULL,   -- ip | ip:minute | class | query
  period     TEXT NOT NULL,   -- YYYY-MM-DD | YYYY-MM-DDTHH:MM | YYYY-MM
  count      INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (scope, bucket, period)
);

CREATE INDEX IF NOT EXISTS idx_counters_scope_period ON counters(scope, period);

-- The gap cleanup's candidate enumeration reads `scope='gap'` **ordered by `updated_at`**, and the
-- index above cannot serve that order: it is (scope, period), so the read had to visit every row
-- of the scope and sort it (measured on production 2026-10-21: 2,410 rows read and 31ms for a
-- `LIMIT 500` that only needs the 500 most recent). This one is (scope, updated_at DESC) — plus
-- the two columns the query selects, so it is *covering* and the read stops at the LIMIT instead
-- of at the end of the scope. Same rows, same answer, a fifth of the reads.
CREATE INDEX IF NOT EXISTS idx_counters_scope_updated
  ON counters(scope, updated_at DESC, bucket, period);

--
-- kv_store: the registration keys that were still KV-only (follow-up to #1647, 2026-09-17).
--
-- `misakanet_register` writes `node:<id>` and `mcp_token:<token>` — both *new* keys on every
-- call — and auth reads `mcp_token:<token>` back. The free tier caps KV at 1,000 distinct keys
-- written per day (a same-key rewrite is exempt), so registration is the first path to die
-- when that budget is spent: measured live on 2026-09-12 (#1647), and again on 2026-09-17 when
-- every registration answered `storage_unavailable` while KV *reads* kept working.
--
-- #1647-#1649 moved the counters to their own table and left the registration keys behind.
-- Same medicine here: rows, not keys. Key shapes stay identical to the KV ones, so reads fall
-- back to KV for tokens issued before this table existed and a rollback sees the same
-- namespace.
CREATE TABLE IF NOT EXISTS kv_store (
  key        TEXT PRIMARY KEY,   -- verbatim KV key: node:<id> | mcp_token:<token> | client:<client_id>
  value      TEXT NOT NULL,      -- the JSON text that used to be the KV value
  expires_at TEXT,               -- `datetime('now')` format (YYYY-MM-DD HH:MM:SS, UTC) or NULL for
                                 -- none (mirrors expirationTtl). Rows written before #6705 are
                                 -- ISO-8601; readers parse both, the sweep clears the old ones at
                                 -- the next UTC day boundary.
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_kv_store_expires ON kv_store(expires_at);

-- Which *distinct* KV keys were written on a given day (#2074).
--
-- The health panel used to publish one number for two different questions: `noteKvWriteFamily`
-- counted (isolate × key) — a Set per isolate, because isolates share nothing — while the quota
-- charges *distinct keys per day*. Those differ by the number of isolates, which is how
-- `traffic: 1,342` appeared next to 64 real keys in the namespace.
--
-- This table is the second number, and the primary key *is* the definition: a rewrite of the same
-- key on the same day is the same row, so it is free here exactly as it is on the bill.
-- `attempts` stays per-isolate (it measures write pressure, not keys) — the two are separate fields
-- on `/api/health` and must not be folded back together.
CREATE TABLE IF NOT EXISTS kv_write_keys (
  day    TEXT NOT NULL,     -- UTC date, the same boundary the free allowance resets on
  key    TEXT NOT NULL,     -- the KV key verbatim
  family TEXT NOT NULL,     -- kvKeyFamily(key): bounded on purpose, it becomes a GROUP BY
  PRIMARY KEY (day, key)
);

CREATE INDEX IF NOT EXISTS idx_kv_write_keys_day ON kv_write_keys(day, family);

-- Term-level postings buckets (#6768), mirrored from workers/d1/2026-12-17_term_postings_buckets.sql.
-- Re-applying this file is safe (CREATE ... IF NOT EXISTS); rows are upserted by the worker only
-- when MISAKANET_TERM_POSTINGS is enabled (default off).

CREATE TABLE IF NOT EXISTS term_postings_buckets (
  bucket     INTEGER PRIMARY KEY,   -- 0 .. TERM_POSTINGS_BUCKET_COUNT-1
  payload    TEXT NOT NULL,         -- compact JSON map for this bucket
  version    INTEGER NOT NULL DEFAULT 1,
  sync_stamp TEXT,                  -- D1 MAX(synced_at) of the corpus this build came from
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_term_postings_buckets_sync_stamp
  ON term_postings_buckets(sync_stamp);

-- Phase 2 M1: private structured intake pool (POST /api/intake/private), mirrored from
-- workers/d1/2026-12-25_private_intake.sql. Receipts land here in quarantine; M1 never promotes and
-- never opens a public issue. `dedup_key` is UNIQUE for idempotency. Re-applying this file is safe
-- (CREATE ... IF NOT EXISTS); the worker also creates the table lazily on first use.

CREATE TABLE IF NOT EXISTS private_intake (
  id             TEXT PRIMARY KEY,
  dedup_key      TEXT UNIQUE NOT NULL,
  schema_version TEXT,
  tool           TEXT,
  kind           TEXT,
  payload_json   TEXT,
  qc_status      TEXT DEFAULT 'quarantined',
  qc_report_json TEXT,
  client_hint    TEXT,
  created        TEXT,
  updated        TEXT
);

CREATE INDEX IF NOT EXISTS idx_private_intake_created ON private_intake(created);
CREATE INDEX IF NOT EXISTS idx_private_intake_status ON private_intake(qc_status);

-- Stage 1 B2 (decision 2026-12-27): lossless raw-source archive.
--
-- The `lessons` table is a serving projection: `content_md` is capped at 30,000 chars, the section
-- columns at 2,000, `frontmatter` is normalised JSON, and duplicate-stem mirrors/translations are
-- excluded by canonical de-duplication. This table keeps every candidate lesson file's readable
-- text so D1 alone can rebuild the corpus byte-for-byte (checked by `scripts/verify_source_roundtrip.py`).
--
-- Primary key is `path` (repo-relative, e.g. `lessons/core/foo.md`), NOT `id`: mirrors share the
-- same stem with the canonical copy and would collide on id. `has_frontmatter` disambiguates the
-- reconstruction rule: `"---\n" + frontmatter_raw + "\n---" + content_full` vs `content_full`.
-- Create-only: `schema.sql` is replayed on every lessons push and daily by `sync-d1.yml`, so no ALTER.
CREATE TABLE IF NOT EXISTS lesson_source (
  path            TEXT PRIMARY KEY,
  id              TEXT NOT NULL,
  content_full    TEXT NOT NULL,
  frontmatter_raw TEXT NOT NULL DEFAULT '',
  has_frontmatter INTEGER NOT NULL DEFAULT 0,
  source_sha256   TEXT NOT NULL,
  archived_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_lesson_source_id ON lesson_source(id);

-- ── Stage 2 prerequisite 4 (decision 2026-12-27): isolated revision + audit data model ─────────
--
-- See `docs/maintainer/decision-2026-12-27-d1-sole-source.md` ("阶段 2 进门前置（Planner 评估，
-- 2026-12-29）" item 4). D1 becomes the sole authoritative corpus source, so a candidate lesson is
-- stored as an immutable revision bound to a full-content digest, and every review decision / publish
-- leaves an audit event: `lesson_id + revision/digest + reviewer + time + decision`.
--
-- **Append-only**: rows in all three tables are only ever INSERTed — there is no UPDATE or DELETE
-- path — and **the production write/review endpoints are not enabled** (owner has not decided the
-- review auth / review surface yet; see the "必须先问 owner" list in the decision doc).
-- **Create-only**: `schema.sql` is replayed in full on every `sync-d1` run, so new tables arrive as
-- `CREATE TABLE IF NOT EXISTS`; existing tables are never ALTERed.
--
-- The only writer is `scripts/d1_revisions.py` (an isolated model driven by a sqlite3 DB-API
-- connection in `tests/test_d1_revisions.py`); publishing a revision upserts the same `lessons`
-- projection and `lesson_source` row the sync script produces, in the same transaction.

-- Immutable candidate snapshot. `revision_id` is a deterministic content-addressed id derived from
-- `lesson_id + digest`, so re-submitting the same candidate hits the primary key instead of adding a
-- second row. `digest` is sha256 over canonical JSON of every source field (the six `lesson_source`
-- fields below) plus every projection field (the `lessons` row parse_lesson derives).
CREATE TABLE IF NOT EXISTS lesson_revisions (
  revision_id     TEXT PRIMARY KEY,          -- deterministic content-addressed id (sha256)
  lesson_path     TEXT NOT NULL,             -- repo-relative path, e.g. lessons/core/foo.md
  lesson_id       TEXT NOT NULL,             -- file stem
  content_full    TEXT NOT NULL,             -- body after frontmatter (lossless, same split as lesson_source)
  frontmatter_raw TEXT NOT NULL DEFAULT '',  -- raw frontmatter block, byte-exact
  has_frontmatter INTEGER NOT NULL DEFAULT 0,
  source_sha256   TEXT NOT NULL,             -- sha256 of the whole candidate text
  digest          TEXT NOT NULL,             -- sha256 over every source + projection field
  projection_json TEXT NOT NULL,             -- JSON: the `lessons` row fields parse_lesson derives
  submitted_by    TEXT NOT NULL,
  submitted_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lesson_revisions_lesson_submitted
  ON lesson_revisions(lesson_id, submitted_at);
-- The staleness guard looks for a newer candidate at the same lesson_path.
CREATE INDEX IF NOT EXISTS idx_lesson_revisions_path_submitted
  ON lesson_revisions(lesson_path, submitted_at);

-- Append-only review decision. `digest` is the revision digest the decision is bound to: an approval
-- names the exact content it approved, so a later re-submission cannot inherit it.
-- `idempotency_key` is UNIQUE so a retried review request resolves to the recorded decision instead of
-- adding a second row. `decision` is closed to approve/reject.
CREATE TABLE IF NOT EXISTS lesson_revision_decisions (
  decision_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  revision_id     TEXT NOT NULL,
  lesson_id       TEXT NOT NULL,
  digest          TEXT NOT NULL,
  decision        TEXT NOT NULL CHECK (decision IN ('approve','reject')),
  reviewer        TEXT NOT NULL,
  reason          TEXT,
  decided_at      TEXT NOT NULL,
  idempotency_key TEXT NOT NULL UNIQUE
);

-- One revision gets at most one decision: a concurrent approve/reject must not produce two
-- conflicting rows. The unique index is the database-level backstop; `_decide` also refuses a
-- second decision in code, and production D1 applies this via
-- `d1/2027-01-02_lesson_revision_decisions_unique.sql`.
CREATE UNIQUE INDEX IF NOT EXISTS idx_lesson_revision_decisions_revision
  ON lesson_revision_decisions(revision_id);

-- Append-only audit event: who did what, to which lesson/revision/digest, and when.
-- `action` names the event family: revision_submitted | revision_approved | revision_rejected |
-- lesson_published. `detail` is a JSON object with the extra evidence (reason, decision_id, path).
-- `idempotency_key` is UNIQUE (nullable) so a retried publish cannot log the same event twice.
CREATE TABLE IF NOT EXISTS lesson_audit_log (
  event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  at              TEXT NOT NULL,
  action          TEXT NOT NULL,
  lesson_id       TEXT,
  revision_id     TEXT,
  digest          TEXT,
  actor           TEXT NOT NULL,
  detail          TEXT,
  idempotency_key TEXT UNIQUE
);

CREATE INDEX IF NOT EXISTS idx_lesson_audit_log_lesson ON lesson_audit_log(lesson_id, at);
CREATE INDEX IF NOT EXISTS idx_lesson_audit_log_revision ON lesson_audit_log(revision_id);
