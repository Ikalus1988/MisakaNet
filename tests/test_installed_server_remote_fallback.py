"""Installed-wheel stdio MCP read path: hosted fallback without local corpus.

`pip install misakanet` ships no `lessons/`, `data/lessons.json` or `scripts/`.
The stdio server must still answer the three read-only lookup tools by proxying
to the hosted endpoint, while a repository checkout keeps its local behaviour
unchanged. All network access here is replaced by recording fakes.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from misakanet import remote  # noqa: E402
from misakanet.server import _config  # noqa: E402
from misakanet.server.handlers import get_lesson as get_lesson_mod  # noqa: E402
from misakanet.server.handlers import memory_context as memctx_mod  # noqa: E402
from misakanet.server.handlers import preflight as preflight_mod  # noqa: E402
from misakanet.server.handlers import search as search_mod  # noqa: E402
from misakanet.server.handlers.get_lesson import handle_get_lesson  # noqa: E402
from misakanet.server.handlers.preflight import handle_preflight  # noqa: E402
from misakanet.server.handlers.search import (  # noqa: E402
    MAX_SEARCH_QUERY_LENGTH,
    handle_search,
)


class _Recorder:
    """Fake `misakanet.remote.call` recording tool/arguments/timeout."""

    def __init__(self, payload=None, exc=None):
        self.payload = payload
        self.exc = exc
        self.calls = []

    def __call__(self, tool, arguments, **kwargs):
        self.calls.append({
            "tool": tool,
            "arguments": arguments,
            "timeout": kwargs.get("timeout"),
        })
        if self.exc is not None:
            raise self.exc
        return self.payload


def _forbid_remote(monkeypatch):
    def _never(*args, **kwargs):
        raise AssertionError(f"remote.call must not run: args={args!r} kwargs={kwargs!r}")

    monkeypatch.setattr(remote, "call", _never)


@pytest.fixture
def installed(monkeypatch):
    """Simulate an installed wheel: no local corpus and no LOCAL_ONLY override."""
    monkeypatch.setattr(_config, "has_local_corpus", lambda: False)
    monkeypatch.delenv("MISAKANET_SERVER_LOCAL_ONLY", raising=False)
    return monkeypatch


# ── AC1: has_local_corpus() reads the checkout without side effects ──────────

def test_has_local_corpus_false_without_lessons_or_json(monkeypatch, tmp_path):
    monkeypatch.setattr(_config, "REPO_ROOT", tmp_path)
    assert _config.has_local_corpus() is False
    assert list(tmp_path.iterdir()) == [], "probe must be read-only"


def test_has_local_corpus_false_for_empty_lessons_dir(monkeypatch, tmp_path):
    (tmp_path / "lessons").mkdir()
    monkeypatch.setattr(_config, "REPO_ROOT", tmp_path)
    assert _config.has_local_corpus() is False


def test_has_local_corpus_false_for_lessons_dir_without_markdown(monkeypatch, tmp_path):
    (tmp_path / "lessons" / "core").mkdir(parents=True)
    (tmp_path / "lessons" / "core" / "README.txt").write_text("not a lesson", encoding="utf-8")
    monkeypatch.setattr(_config, "REPO_ROOT", tmp_path)
    assert _config.has_local_corpus() is False


def test_has_local_corpus_true_for_lesson_markdown(monkeypatch, tmp_path):
    (tmp_path / "lessons" / "core").mkdir(parents=True)
    (tmp_path / "lessons" / "core" / "x.md").write_text("# lesson", encoding="utf-8")
    monkeypatch.setattr(_config, "REPO_ROOT", tmp_path)
    assert _config.has_local_corpus() is True


def test_has_local_corpus_true_for_data_lessons_json_only(monkeypatch, tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "lessons.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(_config, "REPO_ROOT", tmp_path)
    assert _config.has_local_corpus() is True


def test_local_stdio_read_paths_use_a_relative_d1_snapshot(monkeypatch, tmp_path):
    """A materialized D1 snapshot (even via a relative env path) is a local corpus.

    The checkout has no Git lessons/ tree after Stage 5; local BM25, memory_context, get_lesson,
    resources and preflight must all read the snapshot instead of mis-detecting a local corpus and
    returning empty/unreadable results.
    """
    from misakanet.server.resources import handle_resources_read
    from tests.d1_snapshot_fixture import build_session_full_snapshot

    from scripts.mcp_preflight import preflight_check

    snapshot = tmp_path / "d1-snapshot"
    build_session_full_snapshot(snapshot)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MISAKANET_D1_CORPUS_DIR", "d1-snapshot")
    monkeypatch.delenv("MISAKANET_SERVER_LOCAL_ONLY", raising=False)
    monkeypatch.setattr(_config, "REPO_ROOT", REPO_ROOT)

    assert _config.snapshot_corpus_root() == snapshot.resolve()
    assert _config.has_local_corpus() is True
    _forbid_remote(monkeypatch)
    bm25_only = (False, None, True, None)
    monkeypatch.setattr(search_mod, "_get_search_state", lambda: bm25_only)
    monkeypatch.setattr(memctx_mod, "_get_search_state", lambda: bm25_only)

    search_resp = handle_search({"query": "alphaword", "top": 5})
    assert search_resp["source"] == "bm25"
    assert any(r["title"] == "Alpha D1 lesson" for r in search_resp["results"])

    context_resp = memctx_mod.handle_memory_context({"task": "alphaword"})
    assert context_resp["lesson_count"] > 0
    assert any(r["title"] == "Alpha D1 lesson" for r in context_resp["lessons"])

    by_id = handle_get_lesson({"id": "alpha"})
    assert Path(by_id["path"]) == Path("lessons/core/alpha.md")
    assert "alphaword" in by_id["content"]
    by_path = handle_get_lesson({"path": "lessons/core/alpha.md"})
    assert Path(by_path["path"]) == Path("lessons/core/alpha.md")
    assert "alphaword" in by_path["content"]

    index = handle_resources_read("misaka://lessons/index")
    assert "alpha" in {lesson["id"] for lesson in index["lessons"]}
    lesson_resource = handle_resources_read("misakanet://lessons/alpha")
    assert lesson_resource["id"] == "alpha"
    assert "Alpha D1 lesson" in lesson_resource["content"]
    assert Path(lesson_resource["path"]) == Path("lessons/core/alpha.md")
    domains = handle_resources_read("misakanet://domains")
    assert domains and sum(d["lesson_count"] for d in domains) >= 1

    preflight_resp = handle_preflight({"intent": "alphaword"})
    assert preflight_resp["index_status"] == "ok", preflight_resp
    assert preflight_check("alphaword", data_lessons=snapshot / "lessons.json")["index_status"] == "ok"

    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
    local_preflight_resp = handle_preflight({"intent": "alphaword"})
    assert local_preflight_resp["index_status"] == "ok", local_preflight_resp


# ── AC2: installed mode forwards validated search arguments ─────────────────—─

def test_installed_search_proxies_validated_query_to_hosted(installed):
    payload = {
        "results": [{"id": "SENTINEL", "title": "sentinel", "path": "lessons/core/x.md"}],
        "source": "hosted-test",
    }
    recorder = _Recorder(payload=payload)
    installed.setattr(remote, "call", recorder)
    installed.setattr(
        search_mod, "_get_search_state",
        lambda: (_ for _ in ()).throw(AssertionError("local backend must not initialise")),
    )

    resp = handle_search({
        "query": "db lock",
        "top": 3,
        "domain": "python",
        "detail": "summary",
        "kind": "lessons",
    })

    assert resp == payload
    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call["tool"] == "misakanet_search"
    assert call["arguments"] == {
        "query": "db lock",
        "top": 3,
        "domain": "python",
        "detail": "summary",
        "kind": "lessons",
    }
    assert call["timeout"] == 30.0


def test_installed_search_forwards_finite_weights_and_ignores_nonfinite(installed):
    recorder = _Recorder(payload={"results": [], "source": "hosted-test"})
    installed.setattr(remote, "call", recorder)

    handle_search({
        "query": "db lock",
        "top": 2,
        "bm25_weight": 0.5,
        "metadata_weight": "nan",
        "baseline_weight": 0.25,
    })

    args = recorder.calls[0]["arguments"]
    assert args["bm25_weight"] == 0.5
    assert args["baseline_weight"] == 0.25
    assert "metadata_weight" not in args
    # No explicit domain must not be sent as null.
    assert "domain" not in args


def test_installed_search_validation_failures_never_touch_remote(installed):
    _forbid_remote(installed)

    empty = handle_search({"query": "   "})
    assert empty["error"] == "query is required"

    too_long = handle_search({"query": "x" * (MAX_SEARCH_QUERY_LENGTH + 1)})
    assert too_long["error"] == "query is too long"


# ── AC2: installed mode forwards get_lesson ───────────────────────────────────

def test_installed_get_lesson_proxies_id_and_path(installed):
    payload = {
        "path": "lessons/core/foo.md",
        "content": "SENTINEL-CONTENT",
        "voice": "connect-success",
    }
    recorder = _Recorder(payload=payload)
    installed.setattr(remote, "call", recorder)

    by_id = handle_get_lesson({"id": "foo"})
    assert by_id == payload
    assert len(recorder.calls) == 1
    assert recorder.calls[0]["tool"] == "misakanet_get_lesson"
    assert recorder.calls[0]["arguments"] == {"id": "foo"}

    by_path = handle_get_lesson({"path": "lessons/core/foo.md"})
    assert by_path == payload
    assert recorder.calls[1]["arguments"] == {"path": "lessons/core/foo.md"}

    # path wins if both are supplied, matching the hosted/local contract.
    handle_get_lesson({"path": "lessons/core/foo.md", "id": "other"})
    assert recorder.calls[2]["arguments"] == {"path": "lessons/core/foo.md"}


def test_installed_get_lesson_invalid_inputs_never_touch_remote(installed):
    _forbid_remote(installed)

    assert handle_get_lesson({})["error"] == "path or id is required"
    assert handle_get_lesson({"id": ""})["error"] == "path or id is required"
    assert handle_get_lesson({"id": 123})["error"] == "path or id must be a string"
    overlong = handle_get_lesson({"id": "a" * 2000})
    assert overlong["error"] == "path or id is too long"
    nul = handle_get_lesson({"path": "a\x00b.md"})
    assert nul["error"].startswith("Lesson not found:")


# ── AC2: installed mode forwards preflight ────────────────────────────────────

def test_installed_preflight_proxies_intent_and_context(installed):
    payload = {
        "risk_level": "low",
        "intent": "run bulk import",
        "matched_lessons": [],
        "guards": [],
    }
    recorder = _Recorder(payload=payload)
    installed.setattr(remote, "call", recorder)

    resp = handle_preflight({"intent": "run bulk import", "context": "prod"})

    assert resp == payload
    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call["tool"] == "misakanet_preflight"
    assert call["arguments"] == {"intent": "run bulk import", "context": "prod"}
    assert call["timeout"] == 30.0


def test_installed_preflight_validation_failures_never_touch_remote(installed):
    _forbid_remote(installed)

    assert handle_preflight({})["error"] == "intent is required"
    assert handle_preflight({"intent": "  "})["error"] == "intent is required"
    assert handle_preflight({"intent": 123})["error"] == "intent must be a string"
    assert handle_preflight({"intent": "x", "context": 123})["error"] == "context must be a string"


def test_preflight_with_corpus_but_missing_scripts_uses_hosted(monkeypatch):
    monkeypatch.delenv("MISAKANET_SERVER_LOCAL_ONLY", raising=False)
    monkeypatch.setattr(_config, "has_local_corpus", lambda: True)
    # A None entry in sys.modules makes the import raise ModuleNotFoundError.
    monkeypatch.setitem(sys.modules, "scripts.mcp_preflight", None)
    recorder = _Recorder(payload={"risk_level": "low", "intent": "go"})
    monkeypatch.setattr(remote, "call", recorder)

    resp = handle_preflight({"intent": "go", "context": ""})

    assert resp == {"risk_level": "low", "intent": "go"}
    assert recorder.calls[0]["arguments"] == {"intent": "go", "context": ""}


def test_remote_timeout_is_configurable(installed, monkeypatch):
    monkeypatch.setenv("MISAKANET_SERVER_TIMEOUT", "7.5")
    recorder = _Recorder(payload={"results": [], "source": "hosted-test"})
    installed.setattr(remote, "call", recorder)

    handle_search({"query": "db lock"})

    assert recorder.calls[0]["timeout"] == 7.5


# ── AC3: hosted errors are transparent, never fake success shapes ─────────────

def test_hosted_failure_is_not_misreported_as_no_match_or_not_found(installed):
    installed.setattr(
        remote, "call",
        _Recorder(exc=remote.RemoteError("endpoint unreachable")),
    )

    search_resp = handle_search({"query": "db lock"})
    assert search_resp["code"] == "hosted_endpoint_unavailable"
    assert "unreachable" in search_resp["error"]
    assert "no_match" not in search_resp
    assert "results" not in search_resp

    get_resp = handle_get_lesson({"id": "foo"})
    assert get_resp["code"] == "hosted_endpoint_unavailable"
    assert "unreachable" in get_resp["error"]
    assert "Lesson not found" not in str(get_resp)

    preflight_resp = handle_preflight({"intent": "run bulk import"})
    assert preflight_resp["code"] == "hosted_endpoint_unavailable"
    assert "unreachable" in preflight_resp["error"]


# ── AC3: LOCAL_ONLY disables remote and keeps local behaviour ─────────────────

def test_local_only_disables_remote_for_all_three_tools(installed, monkeypatch, tmp_path):
    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
    _forbid_remote(monkeypatch)

    # Search: existing local backend path is used.
    sentinel_hit = {
        "title": "Local sentinel",
        "path": "lessons/core/sentinel.md",
        "status": "published",
        "summary": "local summary",
        "domain": "core",
    }
    monkeypatch.setattr(
        search_mod, "_get_search_state",
        lambda: (True, tmp_path / "sag.db", False,
                 lambda db, query, domain=None, top=5: [dict(sentinel_hit)]),
    )
    search_resp = handle_search({"query": "sentinel"})
    assert search_resp["results"][0]["title"] == "Local sentinel"

    # get_lesson: reads a temporary local checkout.
    lesson = tmp_path / "lessons" / "core" / "x.md"
    lesson.parent.mkdir(parents=True)
    lesson.write_text("# local sentinel content", encoding="utf-8")
    monkeypatch.setattr(_config, "REPO_ROOT", tmp_path)
    lesson_resp = handle_get_lesson({"id": "x"})
    assert "local sentinel content" in lesson_resp["content"]

    # preflight: local script runs, never the hosted endpoint.
    import scripts.mcp_preflight as preflight_script

    monkeypatch.setattr(
        preflight_script, "preflight_check",
        lambda intent, context: {"risk_level": "low", "intent": intent, "context": context},
    )
    preflight_resp = handle_preflight({"intent": "local check", "context": "tmp"})
    assert preflight_resp == {"risk_level": "low", "intent": "local check", "context": "tmp"}


def test_local_only_without_scripts_returns_structured_error(monkeypatch):
    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
    monkeypatch.setattr(_config, "has_local_corpus", lambda: False)
    monkeypatch.setitem(sys.modules, "scripts.mcp_preflight", None)
    _forbid_remote(monkeypatch)

    resp = handle_preflight({"intent": "go"})

    assert resp["code"] == "local_preflight_unavailable"
    assert resp["error"]


# ── AC3: a local checkout never touches the network ───────────────────────────

def test_local_corpus_keeps_all_three_tools_local(monkeypatch, tmp_path):
    monkeypatch.delenv("MISAKANET_SERVER_LOCAL_ONLY", raising=False)
    monkeypatch.setattr(_config, "has_local_corpus", lambda: True)
    _forbid_remote(monkeypatch)

    # Search: local backend is used.
    monkeypatch.setattr(
        search_mod, "_get_search_state",
        lambda: (True, tmp_path / "sag.db", False,
                 lambda db, query, domain=None, top=5: [{
                     "title": "Checkout local",
                     "path": "lessons/core/checkout.md",
                     "status": "published",
                     "summary": "local",
                     "domain": "core",
                 }]),
    )
    search_resp = handle_search({"query": "checkout"})
    assert search_resp["results"][0]["title"] == "Checkout local"

    # get_lesson reads the temporary checkout.
    lesson = tmp_path / "lessons" / "core" / "x.md"
    lesson.parent.mkdir(parents=True)
    lesson.write_text("# checkout content", encoding="utf-8")
    monkeypatch.setattr(_config, "REPO_ROOT", tmp_path)
    lesson_resp = handle_get_lesson({"path": "lessons/core/x.md"})
    assert Path(lesson_resp["path"]) == Path("lessons/core/x.md")
    assert "checkout content" in lesson_resp["content"]

    # preflight runs the local script.
    import scripts.mcp_preflight as preflight_script

    monkeypatch.setattr(
        preflight_script, "preflight_check",
        lambda intent, context: {"risk_level": "low", "intent": intent, "context": context},
    )
    preflight_resp = handle_preflight({"intent": "checkout", "context": ""})
    assert preflight_resp["risk_level"] == "low"
