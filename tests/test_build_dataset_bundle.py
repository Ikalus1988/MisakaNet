#!/usr/bin/env python3
"""`scripts/build_dataset_bundle.py` — the arithmetic and manifest, sourced from the D1 snapshot.

The bundle is the artifact the project will be *cited* by, and every failure mode here is quiet:

* a file copied under the wrong name still uploads, and the manifest still lists six entries;
* a stale `sha256` still parses — it just describes bytes nobody can verify;
* a missing license still renders, and the consumer finds out when they use it;
* a Git-shaped `lessons/` tree or old `data/lessons.json` can silently diverge from D1.

So the properties pinned here are: corpus files are generated from the verified D1 snapshot
(`lesson_source` + `lessons` projection), every listed file exists with exactly the recorded
size/hash, both licenses are named per file, counts and D1 digest reconcile with the snapshot
manifest, canonical statuses/OKF provenance survive, and two runs agree byte-for-byte apart from the
timestamp. The upload (wrangler/R2/DNS) is out of scope.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from scripts import build_dataset_bundle as bundle  # noqa: E402
from scripts import export_d1_snapshots as snapshot_export  # noqa: E402
from d1_publish_fixture import write_synthetic_snapshot  # noqa: E402


@pytest.fixture(scope="module")
def synthetic_snapshot(tmp_path_factory):
    return write_synthetic_snapshot(tmp_path_factory.mktemp("bundle-snapshot"))


def test_the_bundle_carries_every_declared_file_with_the_recorded_bytes(tmp_path, synthetic_snapshot):
    snapshot, _ = synthetic_snapshot
    manifest = bundle.build(tmp_path, version="test", corpus_dir=snapshot)

    assert len(manifest["files"]) == len(bundle.FILES)
    for entry in manifest["files"]:
        path = tmp_path / entry["path"]
        assert path.exists(), entry["path"]
        assert path.stat().st_size == entry["bytes"], entry["path"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == entry["sha256"], entry["path"]


def test_both_licenses_are_named_and_every_file_has_one(tmp_path, synthetic_snapshot):
    snapshot, _ = synthetic_snapshot
    manifest = bundle.build(tmp_path, version="test", corpus_dir=snapshot)

    assert set(manifest["licenses"]) == {"Apache-2.0", "CC0-1.0"}
    for entry in manifest["files"]:
        assert entry["license"] in manifest["licenses"], entry["path"]
        assert manifest["licenses"][entry["license"]]["url"].startswith("https://")
    assert {e["path"] for e in manifest["files"] if e["license"] == "Apache-2.0"} == {
        "lessons.jsonl", "lessons.json"}
    assert all(e["license"] == "CC0-1.0"
               for e in manifest["files"] if e["path"].startswith("benchmarks/"))


def test_license_texts_travel_with_the_data(tmp_path, synthetic_snapshot):
    snapshot, _ = synthetic_snapshot
    bundle.build(tmp_path, version="test", corpus_dir=snapshot)

    assert "Apache License" in (tmp_path / "LICENSE").read_text(encoding="utf-8")[:2000]
    cc0 = (tmp_path / "LICENSE-CC0").read_text(encoding="utf-8")
    assert "CC0 1.0" in cc0 and "creativecommons.org/publicdomain/zero/1.0" in cc0


def test_counts_and_d1_digest_reconcile_with_the_snapshot_manifest(tmp_path, synthetic_snapshot):
    snapshot, snap_manifest = synthetic_snapshot
    manifest = bundle.build(tmp_path, version="test", corpus_dir=snapshot)

    assert manifest["counts"]["lessons"] == snap_manifest["lessons"] == 3
    assert manifest["counts"]["lessons"] == bundle.count_jsonl(tmp_path / "lessons.jsonl")
    assert manifest["counts"]["lessons"] == len(json.loads(
        (tmp_path / "lessons.json").read_text(encoding="utf-8")))
    assert manifest["counts"]["source_rows"] == snap_manifest["rows"] == 4
    assert manifest["counts"]["queries"] == bundle.count_jsonl(
        REPO / "docs/benchmarks/retrieval-l1-267-queries.jsonl")
    assert manifest["counts"]["benchmarks"] == sum(
        1 for e in manifest["files"] if e["path"].startswith("benchmarks/"))

    d1 = manifest["d1"]
    assert d1["source"] == "d1:lesson_source"
    assert d1["source_rows"] == snap_manifest["rows"]
    assert d1["lessons"] == snap_manifest["lessons"]
    assert d1["corpus_sha256"] == snap_manifest["corpus_sha256"]
    assert d1["lessons_json_sha256"] == hashlib.sha256(
        (tmp_path / "lessons.json").read_bytes()).hexdigest()
    assert d1["okf_sha256"] == hashlib.sha256(
        (tmp_path / "lessons.jsonl").read_bytes()).hexdigest()


def test_canonical_statuses_and_okf_provenance_survive_the_bundle(tmp_path, synthetic_snapshot):
    snapshot, _ = synthetic_snapshot
    bundle.build(tmp_path, version="test", corpus_dir=snapshot)

    lessons = json.loads((tmp_path / "lessons.json").read_text(encoding="utf-8"))
    assert {r["id"]: r["status"] for r in lessons} == {
        "alpha": "published", "beta": "draft", "gamma": "superseded",
    }
    records = [json.loads(line) for line in
               (tmp_path / "lessons.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(records) == 3
    assert {r["path"] for r in records} == {
        "lessons/core/alpha.md", "lessons/contrib/beta.md", "lessons/contrib/gamma.md",
    }
    assert {r["status"] for r in records} == {"published", "draft", "superseded"}
    alpha = next(r for r in records if r["path"].endswith("alpha.md"))
    assert alpha["provenance"]["issue"] == "#4242"
    assert "intake #4242" in alpha["provenance"]["source"]


def test_two_runs_agree_except_for_the_timestamp(tmp_path, synthetic_snapshot):
    snapshot, _ = synthetic_snapshot
    first = bundle.build(tmp_path / "a", version="test", corpus_dir=snapshot)
    second = bundle.build(tmp_path / "b", version="test", corpus_dir=snapshot)

    first.pop("generated_at"), second.pop("generated_at")
    assert first == second, "the same snapshot must produce the same bundle"
    assert first["source_commit"] == second["source_commit"]


def test_a_missing_benchmark_source_is_an_error(tmp_path, synthetic_snapshot, monkeypatch):
    snapshot, _ = synthetic_snapshot
    monkeypatch.setattr(bundle, "FILES", bundle.FILES + (
        ("docs/benchmarks/does-not-exist.json", "missing.json", "CC0-1.0", "application/json"),))
    with pytest.raises(SystemExit) as exc:
        bundle.build(tmp_path, version="test", corpus_dir=snapshot)
    assert "does-not-exist.json" in str(exc.value)


def test_build_does_not_read_git_lessons_or_tracked_corpus_files(tmp_path, synthetic_snapshot, monkeypatch):
    """Even with no data/lessons.json or data/okf/lessons.jsonl in the repo, the snapshot wins."""
    snapshot, snap_manifest = synthetic_snapshot
    fake_repo = tmp_path / "fake-repo"
    shutil.copytree(REPO / "docs" / "benchmarks", fake_repo / "docs" / "benchmarks")
    shutil.copyfile(REPO / "LICENSE", fake_repo / "LICENSE")
    assert not (fake_repo / "data").exists()
    assert not (fake_repo / "lessons").exists()
    monkeypatch.setattr(bundle, "REPO", fake_repo)
    manifest = bundle.build(tmp_path / "out", version="test", corpus_dir=snapshot)
    assert manifest["d1"]["corpus_sha256"] == snap_manifest["corpus_sha256"]
    assert manifest["counts"]["lessons"] == 3


def test_check_mode_writes_nothing_and_prints_the_snapshot_manifest(tmp_path, capsys,
                                                                    synthetic_snapshot):
    snapshot, _ = synthetic_snapshot
    out = tmp_path / "never"
    assert bundle.main(["--out", str(out), "--check", "--corpus-dir", str(snapshot)]) == 0
    assert not out.exists()
    printed = json.loads(capsys.readouterr().out.split("\n", 1)[1])
    assert printed["dataset"] == "misakanet-lessons"
    assert printed["d1"]["lessons"] == 3


def test_a_tampered_projection_fails_closed_and_writes_nothing(tmp_path, synthetic_snapshot):
    snapshot, _ = synthetic_snapshot
    tampered = tmp_path / "tampered"
    shutil.copytree(snapshot, tampered)
    lessons_path = tampered / "lessons.json"
    rows = json.loads(lessons_path.read_text(encoding="utf-8"))
    rows[0]["title"] = "Tampered after manifest"
    lessons_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    with pytest.raises(snapshot_export.SnapshotExportError, match="lessons_sha256 mismatch"):
        bundle.build(out, version="test", corpus_dir=tampered)
    assert not out.exists()


def test_an_unmarked_git_tree_fails_closed(tmp_path, monkeypatch):
    git_like = tmp_path / "git-like"
    (git_like / "lessons" / "core").mkdir(parents=True)
    (git_like / "lessons" / "core" / "ghost.md").write_text(
        "---\ntitle: x\n---\nbody\n", encoding="utf-8")
    monkeypatch.delenv(snapshot_export.CORPUS_DIR_ENV, raising=False)
    out = tmp_path / "out"
    assert bundle.main(["--out", str(out), "--corpus-dir", str(git_like)]) == 2
    assert not out.exists()


def test_no_implicit_git_fallback_when_d1_is_unavailable(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(snapshot_export.CORPUS_DIR_ENV, raising=False)
    monkeypatch.setattr(snapshot_export, "fetch_source_rows", lambda *a, **k: (_ for _ in ()).throw(
        snapshot_export.SnapshotExportError("D1 unavailable")))
    out = tmp_path / "out"
    assert bundle.main(["--out", str(out), "--check"]) == 2
    assert not out.exists()
    assert "D1" in capsys.readouterr().err


def test_every_file_declares_a_content_type_the_browser_will_not_sniff_wrong(tmp_path,
                                                                             synthetic_snapshot):
    snapshot, _ = synthetic_snapshot
    manifest = bundle.build(tmp_path, version="test", corpus_dir=snapshot)
    allowed = {"application/json", "application/x-ndjson", "text/plain"}
    assert {e["content_type"] for e in manifest["files"]} <= allowed
