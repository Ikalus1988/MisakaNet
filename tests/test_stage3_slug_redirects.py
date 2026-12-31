#!/usr/bin/env python3
"""Stage 3 #8: persisted historical redirect map, encoded _redirects and live 301 probe."""
from __future__ import annotations

import copy
import json
import sys
import urllib.parse
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from scripts import build_lesson_pages as blp  # noqa: E402
from scripts.ci import check_live_redirects as clr  # noqa: E402


def _maps():
    manifest = json.loads((REPO / "docs" / ".generated-pages.json").read_text(encoding="utf-8"))
    historical = json.loads((REPO / "data" / "lesson_redirects.json").read_text(encoding="utf-8"))
    return manifest, historical


@pytest.mark.live_corpus
def test_persisted_historical_map_is_valid_and_complete_for_current_lessons():
    manifest, payload = _maps()
    assert payload["schema"] == 1 and isinstance(payload["aliases"], dict)
    aliases = payload["aliases"]
    assert len(aliases) >= 200, f"only {len(aliases)} historical aliases persisted"
    slugs = manifest["slugs"]
    page_slugs = set(slugs.values())
    rules = blp.read_redirect_sources(REPO)
    for old_path, lesson_id in aliases.items():
        assert old_path.startswith("/lessons/") and old_path.endswith("/"), old_path
        seg = old_path[len("/lessons/"):-1]
        assert seg and "/" not in seg
        assert seg not in page_slugs, f"{old_path} shadows a current lesson page"
        assert lesson_id in slugs, f"{old_path} points at unknown lesson id {lesson_id!r}"
        assert rules.get(old_path) == f"/lessons/{slugs[lesson_id]}/", (
            f"{old_path} missing from generated _redirects or wrong target: {rules.get(old_path)!r}")
    # The pre-existing hard-coded alias is in the persisted map too, so the file is the complete
    # historical source rather than a second partial list.
    assert "/lessons/hermes-state-database-lock-issues-cleanup-protocol-72b152/" in aliases
    # Every mapping resolves to a current page on disk.
    for lesson_id in set(aliases.values()):
        assert (REPO / "docs" / "lessons" / slugs[lesson_id] / "index.html").is_file(), lesson_id


def test_malformed_historical_map_is_an_error_not_a_silent_drop(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "lesson_redirects.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        blp.load_historical_redirects(tmp_path)
    (data / "lesson_redirects.json").write_text(
        json.dumps({"schema": 1, "aliases": "nope"}), encoding="utf-8")
    with pytest.raises(ValueError, match="aliases must be an object"):
        blp.load_historical_redirects(tmp_path)
    (data / "lesson_redirects.json").write_text(json.dumps({
        "schema": 1, "aliases": {"https://evil.example/": "x"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="bad old path"):
        blp.load_historical_redirects(tmp_path)


def test_historical_alias_resolves_to_the_current_slug_not_a_frozen_target(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "lesson_redirects.json").write_text(json.dumps({
        "schema": 1,
        "aliases": {"/lessons/旧路径-中文/": "alpha"},
    }, ensure_ascii=False), encoding="utf-8")
    lessons = [{"id": "alpha", "title": "Brand New Title", "domain": "x"}]
    files, slugs = blp.plan_with_slugs(copy.deepcopy(lessons), {}, root=tmp_path)
    assert slugs["alpha"] == "brand-new-title"
    table = files[blp.REDIRECTS.as_posix()]
    expected_source = blp.encode_redirect_path("/lessons/旧路径-中文/")
    assert f"{expected_source} /lessons/brand-new-title/ 301" in table, table


def test_live_probe_checks_ascii_and_non_ascii_old_urls():
    slugs, aliases = clr.load_maps(REPO)
    probes = clr.build_probes(slugs, aliases)
    kinds = {p["kind"] for p in probes}
    assert "ascii-id" in kinds and "non-ascii-historical" in kinds, probes
    nonascii = next(p for p in probes if p["kind"] == "non-ascii-historical")
    assert any(ord(ch) > 127 for ch in nonascii["source"])
    assert nonascii["expected"].startswith("/lessons/")

    def fake_fetch_ok(url):
        # Find the probe whose quoted path is in the requested URL.
        for p in probes:
            if url.endswith(urllib.parse.quote(p["source"], safe="/")):
                # Return percent-encoded Location for non-ASCII targets, as Cloudflare does.
                return 301, urllib.parse.quote(p["expected"], safe="/")
        return 404, None

    ok, result = clr.check("https://misakanet.org", REPO, fetch=fake_fetch_ok)
    assert ok, result
    assert all(p["match"] and p["status"] == 301 for p in result["probes"])

    def fake_fetch_404(url):
        return 404, None

    ok, result = clr.check("https://misakanet.org", REPO, fetch=fake_fetch_404)
    assert not ok and all(not p["match"] for p in result["probes"])

    def fake_fetch_wrong_target(url):
        return 301, "/lessons/some-other-lesson/"

    ok, _result = clr.check("https://misakanet.org", REPO, fetch=fake_fetch_wrong_target)
    assert not ok

    # Propagation retry: the first attempt still sees the old 404, the second sees the new 301.
    calls = {"n": 0}

    def flaky(url):
        calls["n"] += 1
        if calls["n"] == 1:
            return 404, None
        return fake_fetch_ok(url)

    ok, _result = clr.check("https://misakanet.org", REPO, fetch=flaky, attempts=2, interval=0)
    assert ok and calls["n"] == 3  # first probe retries once + second probe succeeds


def test_publisher_probes_redirects_after_deploy():
    workflow = (REPO / ".github" / "workflows" / "publish-dist.yml").read_text(encoding="utf-8")
    assert "scripts/ci/check_live_redirects.py" in workflow
    assert "data/lesson_redirects.json" in (REPO / "scripts" / "ci" / "check_live_redirects.py").read_text(
        encoding="utf-8")
    assert "vars.SITE_PUBLISH_FREEZE != '1'" in workflow
    assert "vars.CORPUS_FREEZE" not in workflow and "vars.CORPUS_WRITE_FREEZE" not in workflow
