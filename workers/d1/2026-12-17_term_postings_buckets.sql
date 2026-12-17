-- Term-level postings buckets (#6768) — idempotent D1 migration.
-- Each row is one fixed hash bucket: payload is the compact JSON map of channel:term -> postings.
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
