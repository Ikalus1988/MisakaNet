-- Stage 2 review hardening (OCR P1-4 / review 2027-01-01 P1-3): a revision may receive at most
-- one decision. Without a UNIQUE index, two concurrent review requests (each seeing "no decision"
-- in its own pre-write read) could insert an approve and a reject for the same revision; D1 has no
-- cross-request interactive transaction, so the constraint is the backstop.
--
-- Production had zero duplicate revision decisions when this migration was written (4 rows,
-- 0 duplicate revision_id). `idx_lesson_revision_decisions_revision` existed as a non-unique
-- index; DROP + CREATE UNIQUE is required because `CREATE UNIQUE INDEX IF NOT EXISTS` would keep
-- the existing non-unique index with the same name. Idempotent: re-running drops and recreates the
-- same unique index.
DROP INDEX IF EXISTS idx_lesson_revision_decisions_revision;
CREATE UNIQUE INDEX IF NOT EXISTS idx_lesson_revision_decisions_revision
  ON lesson_revision_decisions(revision_id);
