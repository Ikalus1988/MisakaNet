#!/usr/bin/env python3
"""Build, digest, and compare the R2 backup manifest for the daily D1 snapshot.

One file, three subcommands, so the two workflows (``d1-backup.yml`` writes the manifest,
``d1-restore-drill.yml`` checks a restored corpus against it) and the tests share one definition of
what a manifest promises:

* ``digest`` — stdin: JSON array of ``{"path", "source_sha256"}`` rows (exactly what
  ``wrangler d1 execute --json --command "SELECT path, source_sha256 FROM lesson_source ORDER BY
  path"`` prints); stdout: one hex sha256 over the sorted ``path<TAB>source_sha256`` lines. The
  digest is order-independent (rows are re-sorted) so it can be recomputed from any reader that
  gets the same rows in a different order.
* ``build`` — assembles ``manifest.json`` from the export step's artifacts and the count queries,
  refusing to produce a manifest whose corpus numbers are missing or implausible (a manifest that
  says "0 lessons" would make every downstream assertion vacuously true).
* ``compare`` — recomputes the counts and digest from a *restored* corpus and checks them against
  a manifest; exit 1 on any difference. This is the drill's verdict step.

Manifest ``schema: 2`` adds a top-level ``revisions`` block: ``null`` when the snapshot was taken
before the stage-2 revision/audit tables existed (or when the caller passes no ``--revisions-json``),
otherwise the three row counts ``lesson_revisions`` / ``lesson_revision_decisions`` /
``lesson_audit_log``. ``compare`` skips the check for ``null`` (old snapshots) and requires
``--revisions-json`` when the manifest carries counts.

Every could-not-run path prints a ``2 ``-prefixed line to stderr and exits 2; a manifest that
disagrees with the restored corpus exits 1. The split matters: the drill must be able to tell
"the check says the restore is broken" from "the check itself could not run" — the same
fail-closed discipline as ``scripts/d1_query.py``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def fail(msg: str) -> None:
    """Print and exit 2: the tool could not run. Never a silent pass, never exit 1 by accident."""
    print(f"2 {msg}", file=sys.stderr)
    raise SystemExit(2)


def digest_source_rows(rows: list[dict]) -> str:
    """sha256 over sorted ``path<TAB>source_sha256`` lines — the corpus fingerprint."""
    lines = sorted(
        f"{str(r.get('path'))}\t{str(r.get('source_sha256') or '')}"
        for r in rows
        if r.get("path")
    )
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _load_result_set(path: Path, label: str) -> list[dict]:
    """Parse a ``wrangler d1 execute --json`` output file into its first result set's rows."""
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        fail(f"{label}: unparseable {path}: {e}")
    if not isinstance(parsed, list) or not parsed or not isinstance(parsed[0], dict):
        fail(f"{label}: {path} is not a wrangler result set")
    first = parsed[0]
    if first.get("success") is False or "results" not in first:
        fail(f"{label}: query in {path} did not succeed")
    rows = first["results"]
    if not isinstance(rows, list):
        fail(f"{label}: {path} has no results array")
    return rows


REVISION_COUNT_KEYS = ("lesson_revisions", "lesson_revision_decisions", "lesson_audit_log")


def _load_revisions_facts(path: Path | None, label: str) -> dict | None:
    """Parse the revision/audit count result set into the manifest's ``revisions`` block.

    ``None`` means the snapshot predates the three tables (a 0-row result set, or no file passed at
    all). Any other shape is refused fail-closed: one row with exactly the three non-negative
    integer counts is the only thing this tool will put its name on.
    """
    if path is None:
        return None
    rows = _load_result_set(path, label)
    if len(rows) == 0:
        return None
    if len(rows) != 1:
        fail(f"{label}: {path} returned {len(rows)} rows, expected 0 or 1")
    row = rows[0]
    if not isinstance(row, dict):
        fail(f"{label}: {path} row is not an object")
    facts: dict[str, int] = {}
    for key in REVISION_COUNT_KEYS:
        if key not in row:
            fail(f"{label}: {path} row is missing {key}")
        value = row[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            fail(f"{label}: {key} must be a non-negative integer, got {value!r}")
        facts[key] = value
    return facts


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _corpus_facts(lessons_rows: list[dict], count_rows: list[dict],
                  source_rows: list[dict]) -> dict:
    """Extract (and sanity-check) the corpus numbers both workflows rely on."""
    if len(lessons_rows) != 1:
        fail(f"lessons count query returned {len(lessons_rows)} rows, expected 1")
    lessons = lessons_rows[0]
    n_lessons = lessons.get("lessons")
    max_synced = lessons.get("max_synced_at")
    if not isinstance(n_lessons, int) or n_lessons < 1:
        fail(f"corpus looks empty (lessons={n_lessons!r}) — refusing to manifest a backup of nothing")
    if not max_synced:
        fail("MAX(synced_at) is empty — a corpus with no sync stamp cannot be fingerprinted")
    if len(count_rows) != 1 or not isinstance(count_rows[0].get("lesson_source_rows"), int) \
            or count_rows[0]["lesson_source_rows"] < 1:
        got = count_rows[0] if count_rows else None
        fail(f"lesson_source count is missing or zero ({got!r}) — the B2 archive must be populated")
    return {
        "lessons": n_lessons,
        "max_synced_at": str(max_synced),
        "lesson_source_rows": count_rows[0]["lesson_source_rows"],
        "source_digest": digest_source_rows(source_rows),
    }


def cmd_build(args: argparse.Namespace) -> int:
    lessons_rows = _load_result_set(Path(args.lessons_json), "lessons count")
    count_rows = _load_result_set(Path(args.source_count_json), "lesson_source count")
    source_rows = _load_result_set(Path(args.source_rows_json), "lesson_source rows")

    dump = Path(args.dump)
    if not dump.is_file() or dump.stat().st_size == 0:
        fail(f"dump file missing or empty: {dump}")
    files = {"db.sql": {"sha256": _sha256_file(dump), "bytes": dump.stat().st_size}}
    if args.ops:
        ops = Path(args.ops)
        if not ops.is_file() or ops.stat().st_size == 0:
            fail(f"ops dump file missing or empty: {ops}")
        files["ops.sql"] = {"sha256": _sha256_file(ops), "bytes": ops.stat().st_size}

    schema = Path(args.schema)
    if not schema.is_file():
        fail(f"schema file missing: {schema}")

    revisions = _load_revisions_facts(
        Path(args.revisions_json) if args.revisions_json else None, "revision counts")

    manifest = {
        "schema": 2,
        "date": args.date,
        "source_commit": args.source_commit,
        "created_at": args.created_at,
        "schema_sha256": _sha256_file(schema),
        "files": files,
        "corpus": _corpus_facts(lessons_rows, count_rows, source_rows),
        "revisions": revisions,
    }
    payload = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.out:
        Path(args.out).write_text(payload, encoding="utf-8")
    sys.stdout.write(payload)
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    try:
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        fail(f"cannot read manifest {args.manifest}: {e}")
    corpus = manifest.get("corpus") or {}
    for key in ("lessons", "max_synced_at", "lesson_source_rows", "source_digest"):
        if key not in corpus:
            fail(f"manifest {args.manifest} has no corpus.{key} — not a manifest this tool can "
                 "check a restore against")

    lessons_rows = _load_result_set(Path(args.lessons_json), "lessons count")
    count_rows = _load_result_set(Path(args.source_count_json), "lesson_source count")
    source_rows = _load_result_set(Path(args.source_rows_json), "lesson_source rows")
    facts = _corpus_facts(lessons_rows, count_rows, source_rows)

    diffs = [f"{k}: manifest={corpus[k]!r} restored={facts[k]!r}"
             for k in sorted(facts) if facts[k] != corpus[k]]

    manifest_revisions = manifest.get("revisions") if "revisions" in manifest else None
    if manifest_revisions is None:
        # Schema 1 manifests (no `revisions` key) and snapshots taken before the stage-2 tables
        # existed carry nothing to compare; the drill still checks the rest of the corpus.
        print("revision tables absent in this snapshot — skipped")
    else:
        if not isinstance(manifest_revisions, dict):
            fail(f"manifest {args.manifest} has an invalid revisions block: "
                 f"{manifest_revisions!r}")
        if not args.revisions_json:
            fail(f"manifest {args.manifest} carries revision counts — --revisions-json is required")
        restored_revisions = _load_revisions_facts(
            Path(args.revisions_json), "revision counts")
        if restored_revisions is None:
            diffs.append(f"revisions: manifest={manifest_revisions!r} restored=None")
        else:
            for key in REVISION_COUNT_KEYS:
                if restored_revisions.get(key) != manifest_revisions.get(key):
                    diffs.append(
                        f"revisions.{key}: manifest={manifest_revisions.get(key)!r} "
                        f"restored={restored_revisions.get(key)!r}")

    if diffs:
        for d in diffs:
            print(f"::error::restored corpus differs from manifest: {d}", file=sys.stderr)
        return 1
    return 0


def cmd_digest(_args: argparse.Namespace) -> int:
    try:
        rows = json.loads(sys.stdin.read())
    except ValueError as e:
        fail(f"unparseable rows JSON on stdin: {e}")
    if not isinstance(rows, list):
        fail("rows JSON must be an array")
    print(digest_source_rows(rows))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Build, digest, and compare the D1 backup manifest")
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("digest", help="sha256 over sorted path<TAB>source_sha256 rows (stdin)")
    d.set_defaults(func=cmd_digest)

    b = sub.add_parser("build", help="assemble manifest.json")
    b.add_argument("--date", required=True, help="snapshot date (YYYY-MM-DD)")
    b.add_argument("--source-commit", default="", help="commit the dump was taken from")
    b.add_argument("--created-at", default="", help="ISO timestamp of the run")
    b.add_argument("--schema", required=True, help="path to workers/d1/schema.sql")
    b.add_argument("--dump", required=True, help="path to the main-database dump")
    b.add_argument("--ops", help="path to the misakanet-ops dump")
    b.add_argument("--lessons-json", required=True,
                   help="wrangler --json output of the lessons COUNT/MAX(synced_at) query")
    b.add_argument("--source-count-json", required=True,
                   help="wrangler --json output of the lesson_source COUNT query")
    b.add_argument("--source-rows-json", required=True,
                   help="wrangler --json output of SELECT path, source_sha256 FROM lesson_source")
    b.add_argument("--revisions-json",
                   help="wrangler --json output of the revision/audit count query (optional; "
                        "a 0-row result records revisions: null)")
    b.add_argument("--out", help="write the manifest here (default: stdout only)")
    b.set_defaults(func=cmd_build)

    c = sub.add_parser("compare", help="check a restored corpus against a manifest")
    c.add_argument("--manifest", required=True)
    c.add_argument("--lessons-json", required=True)
    c.add_argument("--source-count-json", required=True)
    c.add_argument("--source-rows-json", required=True)
    c.add_argument("--revisions-json",
                   help="wrangler --json output of the revision/audit count query (required when "
                        "the manifest carries a revisions block)")
    c.set_defaults(func=cmd_compare)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
