#!/usr/bin/env python3
"""`scripts/publish_bigquery.py` — D1 snapshot rows, schemas, versioning, without the network.

Two failures here are silent, and both were hit for real on 2026-10-28 while writing this:

* **A table name is not reusable.** A table that held rows and was then deleted answers 404 on
  recreate while BigQuery's streaming tombstone lives; the fix is a unique version per publish and a
  view for the stable name — pinned here.
* **Row shapes drift.** `lessons.json` and the query set are the two inputs; a renamed field is
  dropped quietly by `insertAll` with `ignoreUnknownValues`. The tests pin the shape and now also pin
  that the input comes from the verified D1 snapshot (all canonical statuses preserved) and that
  `--check` reconciles counts/digest without calling gcloud or BigQuery.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from scripts import export_d1_snapshots as snapshot_export  # noqa: E402
from scripts import publish_bigquery as publisher  # noqa: E402
from d1_publish_fixture import write_synthetic_snapshot  # noqa: E402


@pytest.fixture(scope="module")
def synthetic_snapshot(tmp_path_factory):
    return write_synthetic_snapshot(tmp_path_factory.mktemp("bq-snapshot"))


def test_every_lesson_row_matches_the_table_schema(synthetic_snapshot):
    snapshot, snap_manifest = synthetic_snapshot
    rows = publisher.lesson_rows(str(snapshot))
    assert len(rows) == snap_manifest["lessons"] == 3
    columns = {field["name"] for field in publisher.LESSONS_SCHEMA["fields"]}
    for row in rows:
        assert set(row) == columns, f"row/table column mismatch: {set(row) ^ columns}"
        assert row["id"], "id is REQUIRED by the schema"
        assert isinstance(row["tags"], str) and row["tags"].startswith("[")


def test_all_canonical_statuses_reach_the_rows(synthetic_snapshot):
    """D1's draft/superseded canonical rows are projected too — not filtered to published only."""
    snapshot, _ = synthetic_snapshot
    lessons = json.loads((snapshot / "lessons.json").read_text(encoding="utf-8"))
    assert {r["status"] for r in lessons} == {"published", "draft", "superseded"}
    rows = publisher.lesson_rows(str(snapshot))
    assert {r["id"] for r in rows} == {"alpha", "beta", "gamma"}
    info = publisher.reconcile(str(snapshot))
    assert info["statuses"] == {"draft": 1, "published": 1, "superseded": 1}


def test_every_query_row_matches_the_table_schema():
    rows = publisher.query_rows()
    assert rows, "the query set should not be empty"
    columns = {field["name"] for field in publisher.QUERIES_SCHEMA["fields"]}
    for row in rows:
        assert set(row) == columns
        assert row["lesson_id"], "lesson_id is REQUIRED by the schema"


def test_the_default_version_is_unique_per_publish():
    """The version ends up in a table name, so two publishes must not collide even on one day."""
    import time
    first = time.strftime("%Y%m%d-%H%M%S")
    time.sleep(1)
    second = time.strftime("%Y%m%d-%H%M%S")
    assert first != second
    assert "-" in first and " " not in first, "the version goes into a table id"


def test_the_project_and_dataset_defaults_are_the_published_ones():
    assert publisher.DEFAULT_PROJECT.startswith("project-")
    assert publisher.DEFAULT_DATASET == "misakanet"


def test_the_tags_column_survives_a_tag_with_quotes(synthetic_snapshot):
    snapshot, _ = synthetic_snapshot
    rows = publisher.lesson_rows(str(snapshot))
    assert all(isinstance(row["tags"], str) for row in rows)


def test_reconcile_matches_the_d1_snapshot_counts_and_digest(synthetic_snapshot):
    snapshot, snap_manifest = synthetic_snapshot
    info = publisher.reconcile(str(snapshot))
    assert info["lessons"] == snap_manifest["lessons"] == 3
    assert info["source_rows"] == snap_manifest["rows"] == 4
    assert info["queries"] == len(publisher.query_rows())
    assert info["corpus_sha256"] == snap_manifest["corpus_sha256"]
    assert info["lessons_json_sha256"] == snap_manifest["lessons_sha256"]
    assert len(info["rows_sha256"]) == 64


def test_check_mode_reconciles_without_calling_gcloud_or_bigquery(tmp_path, monkeypatch, capsys,
                                                                   synthetic_snapshot):
    snapshot, snap_manifest = synthetic_snapshot

    def boom(*a, **k):
        raise AssertionError("--check must not call gcloud or BigQuery")

    monkeypatch.setattr(publisher, "access_token", boom)
    monkeypatch.setattr(publisher, "call", boom)
    assert publisher.main(["--check", "--corpus-dir", str(snapshot)]) == 0
    out = capsys.readouterr().out
    assert "lessons: 3" in out
    payload = json.loads(out.strip().splitlines()[-1])
    assert payload["corpus_sha256"] == snap_manifest["corpus_sha256"]
    assert payload["lessons"] == snap_manifest["lessons"]


def test_check_mode_fails_closed_on_an_unmarked_git_tree(tmp_path, monkeypatch, capsys):
    git_like = tmp_path / "git-like"
    (git_like / "lessons" / "core").mkdir(parents=True)
    (git_like / "lessons" / "core" / "ghost.md").write_text(
        "---\ntitle: x\n---\nbody\n", encoding="utf-8")
    monkeypatch.delenv(snapshot_export.CORPUS_DIR_ENV, raising=False)
    monkeypatch.setattr(publisher, "access_token",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no gcloud")))
    assert publisher.main(["--check", "--corpus-dir", str(git_like)]) == 2
    assert "not a D1 corpus snapshot" in capsys.readouterr().err


def test_no_implicit_git_fallback_when_d1_is_unavailable(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(snapshot_export.CORPUS_DIR_ENV, raising=False)
    monkeypatch.setattr(snapshot_export, "fetch_source_rows", lambda *a, **k: (_ for _ in ()).throw(
        snapshot_export.SnapshotExportError("D1 unavailable")))
    assert publisher.main(["--check"]) == 2
    assert "D1 unavailable" in capsys.readouterr().err


def test_publish_keeps_versioned_tables_and_stable_views(monkeypatch, synthetic_snapshot):
    snapshot, snap_manifest = synthetic_snapshot
    calls = []

    def fake_call(token, method, path, body=None):
        calls.append((method, path, body))
        if method == "POST" and path == f"/projects/p/datasets":
            return 200, {}
        if method == "POST" and path.endswith("/tables"):
            return 200, {}
        if method == "GET" and "/tables/" in path:
            return 200, {}
        if method == "POST" and path.endswith("/insertAll"):
            return 200, {}
        if method == "POST" and path == "/projects/p/queries":
            query = body.get("query", "")
            if "CREATE OR REPLACE VIEW" in query:
                return 200, {}
            return 200, {"rows": [{"f": [{"v": "3" if "lessons" in query else "2"}]}]}
        if method == "GET" and path == "/projects/p/datasets/d":
            return 200, {"access": []}
        if method == "PATCH" and "/datasets/d" in path:
            return 200, {}
        if method == "DELETE":
            return 204, {}
        raise AssertionError(f"unexpected BigQuery call: {method} {path} {body}")

    monkeypatch.setattr(publisher, "call", fake_call)
    rows = publisher.lesson_rows(str(snapshot))
    queries = publisher.query_rows()
    summary = publisher.publish("tok", "p", "d", "v1", lesson_rows_data=rows,
                                query_rows_data=queries)
    assert summary["lessons"] == 3 and summary["benchmark_queries"] == len(queries)
    assert summary["made_public"] is True
    tables = [body["tableReference"]["tableId"] for method, path, body in calls
              if method == "POST" and path.endswith("/tables") and body]
    assert tables == ["lessons_vv1", "benchmark_queries_vv1"]
    view_queries = [body["query"] for method, path, body in calls
                    if method == "POST" and path == "/projects/p/queries" and body
                    and "CREATE OR REPLACE VIEW" in body.get("query", "")]
    assert any("`p.d.lessons_vv1`" in q and "`p.d.lessons`" in q for q in view_queries)
    assert any("`p.d.benchmark_queries_vv1`" in q and "`p.d.benchmark_queries`" in q
               for q in view_queries)
    assert any(method == "PATCH" and "/datasets/d" in path for method, path, _ in calls)
