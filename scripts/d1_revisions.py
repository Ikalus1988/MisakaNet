#!/usr/bin/env python3
"""Isolated revision + audit data model for D1-authored lessons (stage 2 prerequisite 4).

Decision: `docs/maintainer/decision-2026-12-27-d1-sole-source.md` ("阶段 2 进门前置与待 owner 拍板"
item 4, 2026-12-29). D1 becomes the sole authoritative corpus source, so a candidate lesson is an
**immutable revision** bound to a full-content **digest**, and every review decision / publish
leaves an **audit event** carrying ``lesson_id + revision/digest + reviewer + time + decision``.

**This is an isolated model.** It takes a DB-API connection (sqlite3, used by the in-memory fixture
tests in ``tests/test_d1_revisions.py``) and is **not** wired to any worker, handler or production
command: the production D1 write/review API stays closed until the owner decides the review auth,
identity channel and review surface (the "必须先问 owner" list in the decision doc). Nothing here
runs wrangler, the network or a production database.

Append-only by construction:

* the three new tables (``lesson_revisions``, ``lesson_revision_decisions``, ``lesson_audit_log``)
  are only ever inserted into — this module never mutates or removes a row in them, and a written
  revision is never edited; a correction is a new revision, and a decision is never flipped;
* the only upserts are into the *existing* ``lessons`` projection and ``lesson_source`` archive,
  with the same columns and semantics as ``sync_lessons_to_d1.py``'s ``upsert_sql`` /
  ``source_upsert_sql`` (``checksum`` / ``source_sha256`` / ``synced_at`` / ``archived_at``), in the
  same transaction as the approve decision and its audit rows.

All SQL is parameterised. The projection is derived by ``sync_lessons_to_d1.project_lesson`` and the
source split by ``split_source`` — there is no second copy of "what does this lesson become".
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))  # same bootstrap as sync_lessons_to_d1; `scripts` imports by path

from scripts.sync_lessons_to_d1 import project_lesson, split_source  # noqa: E402

#: Columns of the existing `lessons` table, in the same order `upsert_sql` writes them.
LESSON_COLUMNS = (
    "id", "title", "domain", "status", "language", "tags", "path",
    "problem", "root_cause", "solution", "verification", "content_md",
    "frontmatter", "summary", "created", "updated", "checksum", "synced_at",
)

#: Columns of the existing `lesson_source` table, in the same order `source_upsert_sql` writes them.
SOURCE_COLUMNS = (
    "path", "id", "content_full", "frontmatter_raw", "has_frontmatter",
    "source_sha256", "archived_at",
)

REVISION_COLUMNS = (
    "revision_id", "lesson_path", "lesson_id", "content_full", "frontmatter_raw",
    "has_frontmatter", "source_sha256", "digest", "projection_json", "submitted_by",
    "submitted_at",
)

DECISION_COLUMNS = (
    "decision_id", "revision_id", "lesson_id", "digest", "decision", "reviewer",
    "reason", "decided_at", "idempotency_key",
)

AUDIT_COLUMNS = (
    "event_id", "at", "action", "lesson_id", "revision_id", "digest", "actor", "detail",
    "idempotency_key",
)

#: The append-only tables this module writes to (INSERT only).
NEW_TABLES = ("lesson_revisions", "lesson_revision_decisions", "lesson_audit_log")

#: Error codes carried by ``RevisionError.code``.
UNKNOWN_REVISION = "unknown_revision"
DIGEST_MISMATCH = "digest_mismatch"
STALE_REVISION = "stale_revision"
ALREADY_REJECTED = "already_rejected"
ALREADY_APPROVED = "already_approved"
EMPTY_CONTENT = "empty_content"
MISSING_IDEMPOTENCY_KEY = "missing_idempotency_key"
IDEMPOTENCY_KEY_CONFLICT = "idempotency_key_conflict"
LESSON_ID_CONFLICT = "lesson_id_conflict"
LESSON_PATH_CONFLICT = "lesson_path_conflict"


class RevisionError(Exception):
    """Domain error for the isolated revision model; ``.code`` is the machine-readable reason."""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        super().__init__(f"{code}: {detail}" if detail else code)


def _now(now: str | None) -> str:
    """Timestamp in ISO-8601 UTC (``2026-12-29T00:00:00Z``) — sortable text, like the schema's."""
    if now:
        return now
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_dict(columns: tuple[str, ...], row) -> dict | None:
    if row is None:
        return None
    return dict(zip(columns, row))


@contextlib.contextmanager
def _transaction(conn):
    """Run a unit of work atomically on a sqlite3 connection.

    Uses ``BEGIN IMMEDIATE`` (when the caller has not already opened a transaction) so the guard
    reads and the writes they authorise are serialised against another writer. ``with conn:`` is
    avoided as the only mechanism because it does not take the write lock before the first SELECT.
    """
    if getattr(conn, "in_transaction", False):
        yield
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def _canonical_fields(fields: dict) -> dict:
    out: dict = {}
    for key in sorted(fields):
        value = fields[key]
        if isinstance(value, bool):
            value = int(value)  # True/1 must digest the same whether built in Python or read back
        out[str(key)] = value
    return out


def content_digest(source_fields: dict, projection_fields: dict) -> str:
    """sha256 hex over every source and projection field, as canonical JSON.

    Covers all six ``lesson_source`` fields (``path``, ``id``, ``content_full``,
    ``frontmatter_raw``, ``has_frontmatter``, ``source_sha256``) and every field of the ``lessons``
    projection ``parse_lesson`` derives. Any single field changing flips the digest — that is what
    binds an approval to the exact content it approved.
    """
    payload = {
        "source": _canonical_fields(source_fields),
        "projection": _canonical_fields(projection_fields),
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def revision_id_for(lesson_id: str, digest: str) -> str:
    """Deterministic content-addressed revision id from ``lesson_id + digest``."""
    seed = f"{lesson_id}\x00{digest}".encode()
    return "rev_" + hashlib.sha256(seed).hexdigest()[:32]


def build_candidate(path: str, text: str) -> dict:
    """Build a candidate revision from a repo-relative ``path`` and the raw lesson ``text``.

    The source fields follow ``collect_archive_sources`` exactly (``split_source``; ``source_sha256``
    is the sha256 of the whole UTF-8 text), and the projection follows ``parse_lesson`` exactly
    (``project_lesson``). Returns a dict with the flattened source fields under ``source``, the
    ``lessons`` row fields under ``projection`` (and its canonical JSON under ``projection_json``),
    plus ``revision_id``, ``lesson_path``, ``lesson_id`` and ``digest``.
    """
    rel = Path(path).as_posix()
    if not text or not text.strip():
        raise RevisionError(EMPTY_CONTENT, f"{rel} has no content")
    fm_raw, body, has_fm = split_source(text)
    lesson_id = Path(rel).stem
    source = {
        "path": rel,
        "id": lesson_id,
        "content_full": body,
        "frontmatter_raw": fm_raw,
        "has_frontmatter": 1 if has_fm else 0,
        "source_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    projection = project_lesson(rel, text)
    digest = content_digest(source, projection)
    return {
        "revision_id": revision_id_for(lesson_id, digest),
        "lesson_path": rel,
        "lesson_id": lesson_id,
        "digest": digest,
        "source": source,
        "projection": projection,
        "projection_json": json.dumps(projection, ensure_ascii=False, sort_keys=True),
    }


def _audit(conn, *, action: str, at: str, lesson_id: str | None, revision_id: str | None,
           digest: str | None, actor: str, detail: dict | None = None,
           idempotency_key: str | None = None) -> None:
    conn.execute(
        "INSERT INTO lesson_audit_log (at, action, lesson_id, revision_id, digest, actor, detail, "
        "idempotency_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            at, action, lesson_id, revision_id, digest, actor,
            None if detail is None else json.dumps(detail, ensure_ascii=False, sort_keys=True),
            idempotency_key,
        ),
    )


def _fetch_revision(conn, revision_id: str) -> dict | None:
    row = conn.execute(
        "SELECT " + ", ".join(REVISION_COLUMNS) + " FROM lesson_revisions WHERE revision_id = ?",
        (revision_id,),
    ).fetchone()
    return _row_dict(REVISION_COLUMNS, row)


def _fetch_decision_by_key(conn, idempotency_key: str) -> dict | None:
    row = conn.execute(
        "SELECT " + ", ".join(DECISION_COLUMNS) + " FROM lesson_revision_decisions "
        "WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()
    return _row_dict(DECISION_COLUMNS, row)


def _fetch_decision_for_revision(conn, revision_id: str) -> dict | None:
    row = conn.execute(
        "SELECT " + ", ".join(DECISION_COLUMNS) + " FROM lesson_revision_decisions "
        "WHERE revision_id = ? ORDER BY decision_id LIMIT 1",
        (revision_id,),
    ).fetchone()
    return _row_dict(DECISION_COLUMNS, row)


def submit_revision(conn, path: str, text: str, actor: str, now: str | None = None) -> dict:
    """Insert an immutable revision and a ``revision_submitted`` audit event.

    Idempotent on ``lesson_id + digest``: the revision id is derived from them, so re-submitting the
    same candidate returns the existing row (`deduplicated=True`) and writes neither a row nor an
    audit event.
    """
    candidate = build_candidate(path, text)
    ts = _now(now)
    source = candidate["source"]
    with _transaction(conn):
        existing = _fetch_revision(conn, candidate["revision_id"])
        if existing is not None:
            return {**existing, "deduplicated": True}
        conn.execute(
            "INSERT INTO lesson_revisions (revision_id, lesson_path, lesson_id, content_full, "
            "frontmatter_raw, has_frontmatter, source_sha256, digest, projection_json, "
            "submitted_by, submitted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                candidate["revision_id"], candidate["lesson_path"], candidate["lesson_id"],
                source["content_full"], source["frontmatter_raw"],
                int(source["has_frontmatter"]), source["source_sha256"], candidate["digest"],
                candidate["projection_json"], actor, ts,
            ),
        )
        _audit(
            conn, action="revision_submitted", at=ts, lesson_id=candidate["lesson_id"],
            revision_id=candidate["revision_id"], digest=candidate["digest"], actor=actor,
            detail={"lesson_path": candidate["lesson_path"],
                    "source_sha256": source["source_sha256"],
                    "submitted_by": actor},
            idempotency_key=f"submit:{candidate['revision_id']}",
        )
        row = _fetch_revision(conn, candidate["revision_id"])
    assert row is not None
    return {**row, "deduplicated": False}


def approve_revision(conn, revision_id: str, reviewer: str, expected_digest: str,
                     idempotency_key: str, reason: str = "", now: str | None = None) -> dict:
    """Approve a revision and publish its projection, atomically.

    Guards (in order): unknown revision; ``expected_digest`` must equal the stored digest; a
    decision already recorded under the same ``idempotency_key`` replays; an existing decision on this
    revision replays (approve) or blocks (``already_rejected`` — a decision is never overturned); a
    newer candidate at the same ``lesson_path`` makes this one stale. On success: decision row,
    ``revision_approved`` audit, ``lesson_published`` audit (key ``publish:<revision_id>``), and the
    ``lessons`` projection + ``lesson_source`` row upserted in the same transaction.
    """
    return _decide(conn, "approve", revision_id, reviewer, expected_digest, idempotency_key,
                   reason, now)


def reject_revision(conn, revision_id: str, reviewer: str, expected_digest: str,
                    idempotency_key: str, reason: str = "", now: str | None = None) -> dict:
    """Reject a revision: decision row + ``revision_rejected`` audit, nothing published.

    Same identity/digest/idempotency/no-overturn guards as :func:`approve_revision`;
    ``lessons`` and ``lesson_source`` are not written.
    """
    return _decide(conn, "reject", revision_id, reviewer, expected_digest, idempotency_key,
                   reason, now)


def _decide(conn, decision: str, revision_id: str, reviewer: str, expected_digest: str,
            idempotency_key: str, reason: str, now: str | None) -> dict:
    if decision not in ("approve", "reject"):
        raise ValueError(f"unknown decision: {decision!r}")
    if not idempotency_key:
        raise RevisionError(MISSING_IDEMPOTENCY_KEY, "every decision needs an idempotency_key")
    ts = _now(now)
    with _transaction(conn):
        revision = _fetch_revision(conn, revision_id)
        if revision is None:
            raise RevisionError(UNKNOWN_REVISION, f"no such revision: {revision_id}")
        if expected_digest != revision["digest"]:
            raise RevisionError(
                DIGEST_MISMATCH,
                f"expected digest {expected_digest!r} does not match stored {revision['digest']!r} "
                f"for {revision_id}",
            )
        # Replay of a request that already succeeded. Checked before the staleness guard: a retry is
        # not a new publish, and failing it because a newer candidate has since arrived would turn
        # an idempotent retry into an error for a decision that is already recorded.
        previous = _fetch_decision_by_key(conn, idempotency_key)
        if previous is not None:
            if previous["revision_id"] != revision_id or previous["decision"] != decision:
                raise RevisionError(
                    IDEMPOTENCY_KEY_CONFLICT,
                    f"idempotency_key {idempotency_key!r} already records {previous['decision']} "
                    f"on {previous['revision_id']}",
                )
            return _decision_result(previous, idempotent=True)
        existing = _fetch_decision_for_revision(conn, revision_id)
        if existing is not None:
            if existing["decision"] == "reject" and decision == "approve":
                raise RevisionError(
                    ALREADY_REJECTED, f"{revision_id} was rejected by {existing['reviewer']} "
                    f"at {existing['decided_at']}; a rejected revision cannot be approved",
                )
            if existing["decision"] == "approve" and decision == "reject":
                raise RevisionError(
                    ALREADY_APPROVED, f"{revision_id} was approved by {existing['reviewer']} "
                    f"at {existing['decided_at']}; an approved revision cannot be rejected",
                )
            return _decision_result(existing, idempotent=True)
        if decision == "approve":
            newer = _fetch_newer_revision(conn, revision)
            if newer is not None:
                raise RevisionError(
                    STALE_REVISION,
                    f"{revision_id} is superseded by newer candidate {newer['revision_id']} at "
                    f"{revision['lesson_path']} (submitted {newer['submitted_at']})",
                )
        # Conditional insert + UNIQUE(revision_id): two concurrent reviewers can both pass the
        # read above, but only one statement can record a decision for the revision. In SQLite
        # rehearsal the transaction serialises them; in production D1 the unique index rejects the
        # second write instead of accepting a conflicting approve/reject pair.
        cursor = conn.execute(
            "INSERT INTO lesson_revision_decisions (revision_id, lesson_id, digest, decision, "
            "reviewer, reason, decided_at, idempotency_key) "
            "SELECT ?, ?, ?, ?, ?, ?, ?, ? "
            "WHERE NOT EXISTS (SELECT 1 FROM lesson_revision_decisions WHERE revision_id = ?)",
            (
                revision_id, revision["lesson_id"], revision["digest"], decision, reviewer,
                reason, ts, idempotency_key, revision_id,
            ),
        )
        if cursor.rowcount != 1:
            recorded = _fetch_decision_for_revision(conn, revision_id)
            if recorded is None:
                raise RevisionError(
                    IDEMPOTENCY_KEY_CONFLICT,
                    f"decision for {revision_id} was not recorded and no existing decision found")
            if recorded["decision"] == "reject" and decision == "approve":
                raise RevisionError(
                    ALREADY_REJECTED, f"{revision_id} was rejected by {recorded['reviewer']}",
                )
            if recorded["decision"] == "approve" and decision == "reject":
                raise RevisionError(
                    ALREADY_APPROVED, f"{revision_id} was approved by {recorded['reviewer']}",
                )
            return _decision_result(recorded, idempotent=True)
        decision_id = cursor.lastrowid
        base_detail = {"decision": decision, "decision_id": decision_id, "reason": reason,
                       "reviewer": reviewer, "idempotency_key": idempotency_key}
        if decision == "approve":
            _publish(conn, revision, ts)
            _audit(
                conn, action="revision_approved", at=ts, lesson_id=revision["lesson_id"],
                revision_id=revision_id, digest=revision["digest"], actor=reviewer,
                detail={**base_detail, "lesson_path": revision["lesson_path"]},
                idempotency_key=f"approve:{revision_id}",
            )
            _audit(
                conn, action="lesson_published", at=ts, lesson_id=revision["lesson_id"],
                revision_id=revision_id, digest=revision["digest"], actor=reviewer,
                detail={**base_detail, "lesson_path": revision["lesson_path"],
                        "source_sha256": revision["source_sha256"]},
                idempotency_key=f"publish:{revision_id}",
            )
        else:
            _audit(
                conn, action="revision_rejected", at=ts, lesson_id=revision["lesson_id"],
                revision_id=revision_id, digest=revision["digest"], actor=reviewer,
                detail={**base_detail, "lesson_path": revision["lesson_path"]},
                idempotency_key=f"reject:{revision_id}",
            )
        recorded = _fetch_decision_by_key(conn, idempotency_key)
    assert recorded is not None
    return _decision_result(recorded, idempotent=False)


def _decision_result(row: dict, *, idempotent: bool) -> dict:
    return {
        "decision_id": row["decision_id"],
        "revision_id": row["revision_id"],
        "lesson_id": row["lesson_id"],
        "digest": row["digest"],
        "decision": row["decision"],
        "reviewer": row["reviewer"],
        "reason": row["reason"],
        "decided_at": row["decided_at"],
        "idempotency_key": row["idempotency_key"],
        "published": row["decision"] == "approve",
        "idempotent": idempotent,
    }


def _fetch_newer_revision(conn, revision: dict) -> dict | None:
    """Newest other candidate at the same ``lesson_path`` newer than ``revision``.

    Ordered by ``(submitted_at, revision_id)`` so two candidates submitted in the same timestamp
    still have a deterministic "newer".
    """
    row = conn.execute(
        "SELECT revision_id, submitted_at FROM lesson_revisions "
        "WHERE lesson_path = ? AND revision_id <> ? "
        "AND (submitted_at > ? OR (submitted_at = ? AND revision_id > ?)) "
        "ORDER BY submitted_at DESC, revision_id DESC LIMIT 1",
        (
            revision["lesson_path"], revision["revision_id"], revision["submitted_at"],
            revision["submitted_at"], revision["revision_id"],
        ),
    ).fetchone()
    if row is None:
        return None
    return {"revision_id": row[0], "submitted_at": row[1]}


def _publish(conn, revision: dict, ts: str) -> None:
    """Upsert the approved revision into ``lessons`` and ``lesson_source`` (same semantics as sync).

    Column lists and conflict targets are those of ``upsert_sql`` / ``source_upsert_sql``:
    ``synced_at`` / ``archived_at`` are stamped with the decision time so the corpus-change
    fingerprint the search index reads actually moves.

    Refuses to overwrite a different lesson: ``lessons`` is keyed by ``id`` and ``lesson_source``
    by ``path``; approving a candidate whose slug collides with an existing lesson at another path
    (or whose path is owned by a different id) would silently replace that lesson's projection.
    A newer revision at the *same* path/id is a legitimate update and is still allowed.
    """
    lesson_id = revision["lesson_id"]
    lesson_path = revision["lesson_path"]
    by_id = conn.execute("SELECT path FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
    if by_id is not None and by_id[0] != lesson_path:
        raise RevisionError(
            LESSON_ID_CONFLICT,
            f"lesson id {lesson_id!r} already exists at {by_id[0]!r}; refusing to publish "
            f"{lesson_path!r} over it — rename the candidate slug",
        )
    by_path = conn.execute("SELECT id FROM lessons WHERE path = ?", (lesson_path,)).fetchone()
    if by_path is not None and by_path[0] != lesson_id:
        raise RevisionError(
            LESSON_PATH_CONFLICT,
            f"lesson path {lesson_path!r} already belongs to id {by_path[0]!r}; refusing to publish "
            f"id {lesson_id!r} over it",
        )
    source_by_path = conn.execute(
        "SELECT id FROM lesson_source WHERE path = ?", (lesson_path,)).fetchone()
    if source_by_path is not None and source_by_path[0] != lesson_id:
        raise RevisionError(
            LESSON_PATH_CONFLICT,
            f"lesson_source path {lesson_path!r} already belongs to id {source_by_path[0]!r}",
        )
    source_by_id = conn.execute(
        "SELECT path FROM lesson_source WHERE id = ? AND path <> ?", (lesson_id, lesson_path)
    ).fetchone()
    if source_by_id is not None:
        raise RevisionError(
            LESSON_ID_CONFLICT,
            f"lesson_source id {lesson_id!r} already exists at {source_by_id[0]!r}",
        )
    projection = json.loads(revision["projection_json"])
    lesson_values = []
    for column in LESSON_COLUMNS:
        if column == "synced_at":
            lesson_values.append(ts)
            continue
        value = projection.get(column, "")
        lesson_values.append("" if value is None else value)
    conn.execute(
        "INSERT INTO lessons (" + ", ".join(LESSON_COLUMNS) + ") VALUES ("
        + ", ".join("?" for _ in LESSON_COLUMNS) + ") "
        "ON CONFLICT(id) DO UPDATE SET "
        + ", ".join(f"{c}=excluded.{c}" for c in LESSON_COLUMNS if c != "id"),
        tuple(lesson_values),
    )
    conn.execute(
        "INSERT INTO lesson_source (" + ", ".join(SOURCE_COLUMNS) + ") VALUES ("
        + ", ".join("?" for _ in SOURCE_COLUMNS) + ") "
        "ON CONFLICT(path) DO UPDATE SET "
        + ", ".join(f"{c}=excluded.{c}" for c in SOURCE_COLUMNS if c != "path"),
        (
            revision["lesson_path"], revision["lesson_id"], revision["content_full"],
            revision["frontmatter_raw"], int(revision["has_frontmatter"]),
            revision["source_sha256"], ts,
        ),
    )
