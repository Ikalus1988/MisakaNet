-- Phase 2 M1: private structured intake pool (POST /api/intake/private) — idempotent D1 migration.
--
-- The private endpoint accepts only structured fields (schema_version, tool, kind, ids, dedup_key,
-- quality_hint, client_id) and never free text. This table is the quarantine where those receipts
-- land; M1 writes here and stops — no public issue is created and nothing is promoted. `dedup_key`
-- is UNIQUE so a replayed submission returns the same `id` instead of writing a second row.
--
-- Re-applying this file is safe (CREATE ... IF NOT EXISTS). The worker also creates the table lazily
-- on first use (`ensurePrivateIntakeTable`) so a worker deploy that lands before the manual schema
-- apply still works, and falls back to `storePut("private_intake:<dedup>")` when there is no D1.

CREATE TABLE IF NOT EXISTS private_intake (
  id             TEXT PRIMARY KEY,                 -- private_id, e.g. pi_<uuid>
  dedup_key      TEXT UNIQUE NOT NULL,             -- client-supplied idempotency key
  schema_version TEXT,
  tool           TEXT,
  kind           TEXT,
  payload_json   TEXT,                             -- the redacted structured request body
  qc_status      TEXT DEFAULT 'quarantined',       -- M1 writes only 'quarantined'
  qc_report_json TEXT,
  client_hint    TEXT,
  created        TEXT,
  updated        TEXT
);

CREATE INDEX IF NOT EXISTS idx_private_intake_created ON private_intake(created);
CREATE INDEX IF NOT EXISTS idx_private_intake_status ON private_intake(qc_status);
