#!/usr/bin/env python3
"""Stage 3 #6: derived indexes/vocabulary are driven by the verified D1 snapshot, not Git lessons/."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import build_sag_index as sag  # noqa: E402
from scripts import build_worker_index as bwi  # noqa: E402
from scripts import d1_lesson_snapshot as d1snap  # noqa: E402
from scripts import export_public_vocabulary as vocab  # noqa: E402
from scripts import sync_index_to_kv as sync_kv  # noqa: E402
from scripts.sync_lessons_to_d1 import split_source  # noqa: E402


def _lesson(title: str, domain: str, tags: list[str], body_word: str) -> str:
    return (
        "---\n"
        f'title: "{title}"\n'
        f'domain: "{domain}"\n'
        "tags:\n" + "".join(f'  - "{t}"\n' for t in tags) +
        'evidence_level: "E1"\n'
        f'summary: "A synthetic lesson about {body_word}."\n'
        "---\n\n"
        "## Problem\n\n"
        f"A downstream build hit a failure involving {body_word}.\n\n"
        "## Root Cause\n\n"
        "A fixture lesson proves the snapshot input is the only authority.\n\n"
        "## Fix\n\n"
        f"Use {body_word} and rerun the index builder.\n\n"
        "## Verification\n\n"
        "Rebuild the derived index from the D1 snapshot and query it.\n"
    )


def _row(path: str, text: str) -> dict:
    fm, body, has_fm = split_source(text)
    return {
        "path": path,
        "content_full": body,
        "frontmatter_raw": fm,
        "has_frontmatter": 1 if has_fm else 0,
        "source_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


@pytest.fixture(scope="module")
def fixture_snapshot(tmp_path_factory):
    texts = {
        "lessons/core/snapshot-core.md": _lesson(
            "Snapshot core fixture", "devops", ["snapshot", "d1"], "zetauniquetool"),
        "lessons/contrib/snapshot-contrib.md": _lesson(
            "Snapshot contrib fixture", "python", ["snapshot", "bodyonly"], "unzip"),
    }
    sources = {path: _row(path, text) for path, text in texts.items()}
    snap = d1snap.snapshot_from_sources(sources, origin="test-synthetic-d1")
    out = tmp_path_factory.mktemp("d1-fixture")
    manifest = d1snap.write_snapshot(snap, out)
    return snap, out, manifest


def _run(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(REPO / "scripts" / script), *args],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def test_snapshot_roundtrip_and_manifest(fixture_snapshot):
    snap, out, manifest = fixture_snapshot
    loaded = d1snap.load_snapshot_dir(out)
    assert loaded.files == snap.files
    assert loaded.entries == snap.entries
    assert loaded.lite == snap.lite
    assert manifest["source_rows"] == 2 and manifest["lessons"] == 2 and manifest["lite"] == 2
    assert (out / "lessons/core/snapshot-core.md").read_bytes().decode("utf-8") == (
        snap.files["lessons/core/snapshot-core.md"])


def test_snapshot_from_d1_uses_export_d1_snapshots_reader():
    text = _lesson("Query fixture", "devops", ["snapshot"], "queryword")
    row = _row("lessons/core/query-fixture.md", text)
    calls = []

    def fake_query(db_name, sql):
        calls.append((db_name, sql))
        if "SELECT path FROM lesson_source" in sql:
            return [{"path": row["path"]}]
        return [row]

    snap = d1snap.from_d1("db-fixture", query=fake_query)
    assert snap.files[row["path"]] == text
    assert snap.entries[0]["id"] == "query-fixture"
    assert any("SELECT path FROM lesson_source" in sql for _, sql in calls)


def test_snapshot_loader_rejects_sha_mismatch(tmp_path):
    text = _lesson("Bad hash", "devops", ["snapshot"], "badword")
    row = _row("lessons/core/bad-hash.md", text)
    row["source_sha256"] = "0" * 64
    with pytest.raises(d1snap.SnapshotError, match="source_sha256 mismatch"):
        d1snap.snapshot_from_sources({row["path"]: row})


def test_rebuild_lessons_index_reads_only_the_snapshot(fixture_snapshot, tmp_path):
    snap, snap_dir, _ = fixture_snapshot
    index = tmp_path / "index.md"
    r = _run("rebuild_lessons_index.py", "--snapshot-dir", str(snap_dir), "--index", str(index))
    assert r.returncode == 0, r.stderr
    text = index.read_text(encoding="utf-8")
    assert "core/snapshot-core.md" in text and "contrib/snapshot-contrib.md" in text
    assert "lessons/contrib/" not in text.replace("credit", "")  # no repo corpus entries
    # The real repository has 1000+ lessons; this index must contain only the 2 snapshot rows.
    assert len([line for line in text.splitlines() if line.startswith("- [")]) == 2
    r = _run("rebuild_lessons_index.py", "--snapshot-dir", str(snap_dir),
             "--index", str(index), "--check")
    assert r.returncode == 0, r.stderr


def test_export_public_vocabulary_reads_snapshot_and_preserves_allowlist(fixture_snapshot, tmp_path, monkeypatch):
    snap, snap_dir, _ = fixture_snapshot
    target = tmp_path / "public-vocabulary.json"
    target.write_text(json.dumps({"allowlist": ["human-asserted-tool"]}), encoding="utf-8")
    monkeypatch.setattr(vocab, "TARGET", target)
    assert vocab.main(["--snapshot-dir", str(snap_dir)]) == 0
    fresh = json.loads(target.read_text(encoding="utf-8"))
    tokens = set(fresh["corpus"])
    assert fresh["corpus_rows"] == 2
    assert fresh["allowlist"] == ["human-asserted-tool"]
    assert "zetauniquetool" in tokens and "unzip" in tokens
    assert "mico" not in tokens
    assert "D1 lesson_source snapshot" in fresh["generated_from"]


def test_build_sag_index_from_snapshot_and_query(fixture_snapshot, tmp_path):
    snap, snap_dir, _ = fixture_snapshot
    db = tmp_path / "sag.db"
    r = _run("build_sag_index.py", "--snapshot-dir", str(snap_dir), "--output", str(db))
    assert r.returncode == 0, r.stderr
    assert "SAG-Lite index built: 2 lessons" in r.stdout
    rows = sag.search(db, "zetauniquetool")
    assert rows and rows[0]["title"] == "Snapshot core fixture"
    assert {k for k in rows[0]} >= {"title", "description", "domain", "tags", "source",
                                    "path", "status", "score"}
    assert rows[0]["path"] == "lessons/core/snapshot-core.md"


def test_build_worker_index_from_snapshot_shape(fixture_snapshot, tmp_path):
    snap, snap_dir, _ = fixture_snapshot
    out = tmp_path / "worker-index.json"
    r = _run("build_worker_index.py", "--snapshot-dir", str(snap_dir), "--output", str(out))
    assert r.returncode == 0, r.stderr
    index = json.loads(out.read_text(encoding="utf-8"))
    assert index["version"] == 1
    assert index["docCount"] == 2
    assert index["k1"] == bwi.DEFAULT_K1 and index["b"] == bwi.DEFAULT_B
    assert {d["id"] for d in index["docs"]} == {"snapshot-core", "snapshot-contrib"}
    assert "snapshot" in index["terms"] and "fixture" in index["terms"]
    assert {k for k in index["docs"][0]} >= {"id", "title", "domain", "path", "len"}


def test_sync_index_to_kv_dry_run_is_snapshot_driven(fixture_snapshot):
    snap, snap_dir, _ = fixture_snapshot
    r = _run("sync_index_to_kv.py", "--snapshot-dir", str(snap_dir), "--dry-run")
    assert r.returncode == 0, r.stderr
    summary = json.loads(r.stdout)
    assert summary["dry_run"] is True
    assert summary["docCount"] == 2
    assert summary["termCount"] > 0
    assert summary["version"] == 1


def test_sync_index_to_kv_payload_shares_the_same_contract(monkeypatch):
    captured = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"docCount": 1, "termCount": 2}).encode()

    def fake_urlopen(req, timeout=30):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.headers)
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return Resp()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    index = {"version": 1, "terms": {"x": {"df": 1}}, "docs": [{"id": "x"}], "docCount": 1}
    result = sync_kv.sync_index_payload(index, "https://example.invalid", "tok")
    assert result == {"docCount": 1, "termCount": 2}
    assert captured["url"] == "https://example.invalid/api/search-index"
    assert captured["body"] == index
    with pytest.raises(ValueError):
        sync_kv.sync_index_payload({"docs": []}, "https://example.invalid", "tok")
