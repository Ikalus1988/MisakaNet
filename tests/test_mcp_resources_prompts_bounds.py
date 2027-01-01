#!/usr/bin/env python3
"""Offline boundary tests for the stdio MCP resources and prompts handlers.

Covers the 2026-12-18 AC7 closure:

* ``misakanet://lessons/{id}`` and ``misakanet://domains`` used to walk a
  hardcoded ``["core", "contrib", "draft", "en"]`` list, leaking unpublished
  draft lessons and double-counting ``en`` mirrors. Every lesson-shaped
  resource now goes through the same canonical, draft-excluding file set.
* Lesson titles were taken from the first line, so YAML frontmatter made every
  title ``"---"`` instead of its ``title:`` field.
* Non-string URIs, path-like / NUL lesson IDs, and corrupted
  ``misaka-protocol.json`` raised uncaught exceptions instead of returning a
  structured ``{"error": ...}``.
* ``handle_prompts_get`` crashed with ``AttributeError`` for non-dict
  ``arguments`` or accepted non-string argument values.
"""
from __future__ import annotations

import json

import pytest

from misakanet.server import resources as resources_mod
from misakanet.server.prompts import handle_prompts_get
from misakanet.server.protocol import handle_request
from misakanet.server.resources import handle_resources_read


@pytest.fixture
def repo_root(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    core = root / "lessons" / "core"
    draft = root / "lessons" / "draft"
    en = root / "lessons" / "en"
    for d in (core, draft, en):
        d.mkdir(parents=True)
    (core / "pub.md").write_text(
        "---\n"
        "title: Real Title\n"
        "domain: python\n"
        "status: published\n"
        "---\n"
        "# A Heading\n\nbody text\n",
        encoding="utf-8",
    )
    (draft / "secret-draft.md").write_text(
        "---\n"
        "title: Secret Draft\n"
        "domain: secret-domain\n"
        "---\n"
        "unpublished draft body\n",
        encoding="utf-8",
    )
    # Mirror copy with the same stem: canonical_lessons() keeps core/pub.md and
    # drops this one, so it must not be counted as a second lesson.
    (en / "pub.md").write_text(
        "---\n"
        "title: EN Copy\n"
        "domain: en-domain\n"
        "---\n"
        "translated copy body\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(resources_mod, "REPO_ROOT", root)
    return root


def test_lesson_by_id_reads_frontmatter_title_not_yaml_delimiter(repo_root):
    result = handle_resources_read("misakanet://lessons/pub")
    assert "error" not in result, result
    assert result["title"] == "Real Title"
    assert result["domain"] == "python"
    assert result["id"] == "pub"


def test_draft_lesson_is_not_exposed(repo_root):
    result = handle_resources_read("misakanet://lessons/secret-draft")
    assert isinstance(result, dict), result
    assert result.get("error"), f"draft leaked through lesson resource: {result}"
    assert "unpublished draft body" not in json.dumps(result)


def test_domains_and_index_exclude_drafts_and_mirror_duplicates(repo_root):
    domains = handle_resources_read("misakanet://domains")
    assert isinstance(domains, list), domains
    by_name = {d["name"]: d["lesson_count"] for d in domains}
    assert by_name == {"python": 1}, by_name
    assert "secret-domain" not in by_name
    assert "en-domain" not in by_name

    index = handle_resources_read("misaka://lessons/index")
    assert index["count"] == 1, index
    assert [lesson["id"] for lesson in index["lessons"]] == ["pub"]


@pytest.mark.parametrize(
    "uri",
    [
        None,
        123,
        ["misakanet://lessons/pub"],
        "misakanet://lessons/../x",
        "misakanet://lessons/a\x00b",
        "misakanet://lessons/",
        "misakanet://lessons/foo/bar",
        "misakanet://lessons/foo\\bar",
    ],
)
def test_malformed_uris_return_structured_error_without_raising(uri):
    result = handle_resources_read(uri)
    assert isinstance(result, dict), result
    assert result.get("error"), result


def test_corrupted_protocol_json_returns_structured_error(repo_root):
    (repo_root / "misaka-protocol.json").write_text("{broken json", encoding="utf-8")
    result = handle_resources_read("misaka://protocol/overview")
    assert isinstance(result, dict), result
    assert result.get("error"), result


@pytest.mark.parametrize("arguments", [None, [], "x", 123])
def test_prompts_get_rejects_non_dict_arguments(arguments):
    result = handle_prompts_get("search_lesson", arguments)
    assert isinstance(result, dict), result
    assert result.get("error"), result


@pytest.mark.parametrize("name", [None, 123, ["search_lesson"]])
def test_prompts_get_rejects_non_string_name(name):
    result = handle_prompts_get(name, {})
    assert isinstance(result, dict), result
    assert result.get("error"), result


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("search_lesson", {"query": 123}),
        ("search_lesson", {"query": ["a"]}),
        ("search_lesson", {"query": "ok", "domain": 5}),
        ("triage_failure", {"error": 123}),
        ("triage_failure", {"error": "boom", "context": ["ctx"]}),
        ("release_audit", {"version": 123}),
    ],
)
def test_prompts_get_rejects_non_string_argument_values(name, arguments):
    result = handle_prompts_get(name, arguments)
    assert isinstance(result, dict), result
    assert result.get("error"), result


def test_empty_local_corpus_resources_are_empty_and_never_call_remote(tmp_path, monkeypatch):
    """After Stage 5 the checkout has no local lessons: resources stay local and empty.

    Unlike the read-only lookup tools, these resources must not proxy to the hosted endpoint.
    """
    from misakanet import remote

    called = []
    monkeypatch.setattr(remote, "call", lambda *args, **kwargs: called.append((args, kwargs)))
    monkeypatch.setattr(resources_mod, "REPO_ROOT", tmp_path)
    monkeypatch.delenv("MISAKANET_D1_CORPUS_DIR", raising=False)

    index = handle_resources_read("misaka://lessons/index")
    assert index == {"lessons": [], "count": 0}
    domains = handle_resources_read("misakanet://domains")
    assert domains == []
    missing = handle_resources_read("misakanet://lessons/welcome")
    assert missing.get("error") == "Lesson not found: welcome"
    assert called == [], "resources must not proxy to the hosted endpoint"


def test_valid_prompt_and_resource_requests_still_work(repo_root):
    prompt = handle_prompts_get("release_audit", {"version": "v2.12.0"})
    assert "error" not in prompt, prompt
    assert prompt["messages"]

    resp = handle_request({
        "jsonrpc": "2.0", "id": 1, "method": "resources/read",
        "params": {"uri": "misakanet://lessons/pub"},
    })
    assert "error" not in resp, resp
    payload = json.loads(resp["result"]["contents"][0]["text"])
    assert payload["title"] == "Real Title"
