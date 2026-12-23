"""Installed-package fallback for `misakanet_memory_context`.

A wheel ships no `lessons/` and no `data/lessons.json`. When the handler took the
local search path there, the local fallback returned no docs and the handler
reported `lesson_count: 0` / "(No matching lessons found)" — a false negative for
a hosted service that actually has lessons. These tests pin the remote fallback
in installed mode, the unchanged local path when a corpus exists or the operator
forces local-only, and the rule that failures never masquerade as a clean zero.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from misakanet import remote  # noqa: E402
from misakanet.server import _config  # noqa: E402
from misakanet.server.handlers import memory_context as memctx  # noqa: E402

SENTINEL_RESULT = {
    "id": "SENTINEL-ID",
    "title": "DB lock",
    "path": "lessons/core/db.md",
    "problem": "P-SENTINEL",
    "fix": "F-SENTINEL",
    "domain": "python",
}


def _installed(monkeypatch):
    """Put the handler in installed mode and make any local backend call fail."""
    monkeypatch.delenv("MISAKANET_SERVER_LOCAL_ONLY", raising=False)
    monkeypatch.setattr(memctx, "_has_local_corpus", lambda: False)

    def local_must_not_run(*args, **kwargs):  # pragma: no cover - only on a regression
        raise AssertionError("the local search backend ran in installed mode")

    monkeypatch.setattr(memctx, "_get_search_state", local_must_not_run)
    monkeypatch.setattr(memctx, "_fallback_search", local_must_not_run)
    monkeypatch.setattr(memctx, "_exclude_drafts", local_must_not_run)


def _install_remote(monkeypatch, payload=None, *, exc=None):
    calls = []

    def fake_call(tool, arguments, **kwargs):
        calls.append({"tool": tool, "arguments": arguments, "kwargs": kwargs})
        if exc is not None:
            raise exc
        return payload

    monkeypatch.setattr(remote, "call", fake_call)
    return calls


def _remote_must_not_run(monkeypatch):
    calls = []

    def fail_call(tool, arguments, **kwargs):  # pragma: no cover - only on a regression
        calls.append({"tool": tool, "arguments": arguments, "kwargs": kwargs})
        raise AssertionError("remote.call ran on a local-only path")

    monkeypatch.setattr(remote, "call", fail_call)
    return calls


def _local_stub(monkeypatch, results, seen=None):
    monkeypatch.setattr(
        memctx, "_get_search_state", lambda: (False, None, False, None)
    )

    def fake_fallback(task, domain=None, top=5):
        if seen is not None:
            seen.update({"task": task, "domain": domain, "top": top})
        return [dict(r) for r in results]

    monkeypatch.setattr(memctx, "_fallback_search", fake_fallback)


# ── installed mode: hosted search answers, local backends never run ─────────────────────────────


def test_installed_mode_proxies_search_and_assembles_the_existing_shape(monkeypatch):
    _installed(monkeypatch)
    calls = _install_remote(
        monkeypatch,
        {
            "results": [dict(SENTINEL_RESULT, content="X-CONTENT-MUST-NOT-PASS-THROUGH")],
            "source": "hosted-test",
        },
    )

    out = memctx.handle_memory_context(
        {"task": "  db lock  ", "top_n": 3, "domain": " python "}
    )

    assert len(calls) == 1, calls
    assert calls[0]["tool"] == "misakanet_search", calls[0]
    assert calls[0]["arguments"] == {
        "query": "db lock",
        "top": 3,
        "detail": "summary",
        "domain": "python",
    }, calls[0]
    assert calls[0]["kwargs"].get("timeout") == 30, calls[0]

    assert out["task"] == "db lock"
    assert out["lesson_count"] == 1
    assert out["voice"] == "lesson-found"
    assert out["lessons"][0]["id"] == "SENTINEL-ID"
    assert out["lessons"][0]["problem"] == "P-SENTINEL"
    assert out["lessons"][0]["fix"] == "F-SENTINEL"
    assert "content" not in out["lessons"][0], out["lessons"][0]
    assert out["context_block"].startswith("## Relevant MisakaNet Lessons (1 found)")
    assert "SENTINEL-ID" in out["context_block"]
    assert "P-SENTINEL" in out["context_block"]
    assert "F-SENTINEL" in out["context_block"]


def test_installed_mode_omits_domain_when_absent(monkeypatch):
    _installed(monkeypatch)
    calls = _install_remote(monkeypatch, {"results": [SENTINEL_RESULT]})

    memctx.handle_memory_context({"task": "db lock"})

    assert calls[0]["arguments"] == {
        "query": "db lock",
        "top": 5,
        "detail": "summary",
    }, calls[0]


@pytest.mark.parametrize(
    "top_n, expected",
    [
        (99, 10),
        ("99", 10),
        (0, 1),
        (-3, 1),
        ("abc", 5),
        (True, 5),
        (False, 5),
    ],
)
def test_installed_mode_requests_with_normalized_top_n(monkeypatch, top_n, expected):
    _installed(monkeypatch)
    calls = _install_remote(monkeypatch, {"results": []})

    memctx.handle_memory_context({"task": "db lock", "top_n": top_n})

    top = calls[0]["arguments"]["top"]
    assert top == expected, calls[0]
    assert 1 <= top <= 10


def test_installed_mode_uses_path_as_id_when_hosted_result_lacks_id(monkeypatch):
    _installed(monkeypatch)
    _install_remote(
        monkeypatch,
        {
            "results": [
                {
                    "title": "Path-only lesson",
                    "path": "lessons/core/path-only.md",
                    "problem": "P-PATH",
                    "fix": "F-PATH",
                }
            ]
        },
    )

    out = memctx.handle_memory_context({"task": "path only"})

    assert out["lesson_count"] == 1
    assert out["lessons"][0]["id"] == "lessons/core/path-only.md"
    assert "lessons/core/path-only.md" in out["context_block"]


def test_installed_mode_excludes_hosted_drafts_and_truncates_safely(monkeypatch):
    _installed(monkeypatch)
    _install_remote(
        monkeypatch,
        {
            "results": [
                {"id": "draft-status", "title": "Draft status", "status": "draft"},
                {"id": "draft-path", "title": "Draft path", "path": "lessons/draft/d.md"},
                {"id": "drafts-path", "title": "Drafts path", "path": "lessons/drafts/e.md"},
                {"id": "pub-1", "title": "Published 1", "path": "lessons/core/p1.md"},
                {"id": "pub-2", "title": "Published 2", "path": "lessons/core/p2.md"},
                {"id": "pub-3", "title": "Published 3", "path": "lessons/core/p3.md"},
            ]
        },
    )

    out = memctx.handle_memory_context({"task": "db lock", "top_n": 5})

    assert "error" not in out, out
    assert out["lesson_count"] == 3
    assert [r["id"] for r in out["lessons"]] == ["pub-1", "pub-2", "pub-3"]
    assert all(r.get("status") != "draft" for r in out["lessons"])

    _install_remote(
        monkeypatch,
        {
            "results": [
                {"id": "draft-status", "title": "Draft status", "status": "draft"},
                {"id": "draft-path", "title": "Draft path", "path": "lessons/drafts/d.md"},
                {"id": "pub-only", "title": "Only published", "path": "lessons/core/p.md"},
            ]
        },
    )
    fewer = memctx.handle_memory_context({"task": "db lock", "top_n": 5})
    assert "error" not in fewer, fewer
    assert fewer["lesson_count"] == 1
    assert [r["id"] for r in fewer["lessons"]] == ["pub-only"]
    assert fewer["voice"] == "lesson-found"


def test_installed_mode_true_empty_remote_result_is_zero_with_warning(monkeypatch):
    """A real hosted empty result is allowed; the network failure branch is not this shape."""
    _installed(monkeypatch)
    calls = _install_remote(monkeypatch, {"results": []})

    out = memctx.handle_memory_context({"task": "nothing matches"})

    assert len(calls) == 1
    assert "error" not in out, out
    assert out["lesson_count"] == 0
    assert out["lessons"] == []
    assert out["voice"] == "failure-warning"
    assert "## Relevant MisakaNet Lessons (0 found)" in out["context_block"]


# ── failures: readable structured errors, never a success-shaped zero ───────────────────────────


def test_remote_error_is_reported_without_fake_negative(monkeypatch):
    _installed(monkeypatch)
    _install_remote(monkeypatch, exc=remote.RemoteError("endpoint unreachable"))

    out = memctx.handle_memory_context({"task": "db lock"})

    assert isinstance(out, dict)
    assert "endpoint unreachable" in out["error"], out
    assert out["code"] == "hosted_endpoint_unavailable", out
    assert out["voice"] == "failure-warning", out
    assert "hint" in out and out["hint"], out
    assert "MISAKANET_SERVER_LOCAL_ONLY" in out["hint"], out
    assert "lesson_count" not in out, out
    assert "lessons" not in out, out
    assert "context_block" not in out, out


def test_unexpected_transport_exception_is_also_a_structured_error(monkeypatch):
    _installed(monkeypatch)
    _install_remote(monkeypatch, exc=RuntimeError("socket closed"))

    out = memctx.handle_memory_context({"task": "db lock"})

    assert "socket closed" in out["error"], out
    assert out["code"] == "hosted_endpoint_unavailable", out
    assert out["voice"] == "failure-warning", out
    assert "lesson_count" not in out, out
    assert "context_block" not in out, out


@pytest.mark.parametrize(
    "payload, expected_code, expected_error",
    [
        ({"error": "rate limited"}, "hosted_endpoint_unavailable", "rate limited"),
        (
            {"error": "bad request", "code": "invalid_request", "hint": "fix the query"},
            "invalid_request",
            "bad request",
        ),
        ({"unexpected": True}, "hosted_endpoint_unavailable", None),
    ],
)
def test_structured_error_payloads_never_return_success_shape(
    monkeypatch, payload, expected_code, expected_error
):
    _installed(monkeypatch)
    _install_remote(monkeypatch, payload)

    out = memctx.handle_memory_context({"task": "db lock"})

    assert out["code"] == expected_code, out
    assert out["voice"] == "failure-warning", out
    assert out.get("error"), out
    if expected_error is not None:
        assert expected_error in out["error"], out
    assert "lesson_count" not in out, out
    assert "lessons" not in out, out
    assert "context_block" not in out, out


# ── validation happens before any network call ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "args, expected_error",
    [
        (None, "arguments must be an object"),
        ("not-a-dict", "arguments must be an object"),
        ([], "arguments must be an object"),
        ({}, "task is required"),
        ({"task": None}, "task is required"),
        ({"task": "   "}, "task is required"),
        ({"task": 123}, "task must be a string"),
        ({"task": ["pip install"]}, "task must be a string"),
    ],
)
def test_validation_failures_make_zero_remote_calls(monkeypatch, args, expected_error):
    _installed(monkeypatch)
    calls = _install_remote(monkeypatch, exc=AssertionError("must not be called"))

    out = memctx.handle_memory_context(args)

    assert calls == [], calls
    assert out.get("error") == expected_error, out
    assert out.get("voice") == "failure-warning"


# ── local path controls: local-only guard and real checkout corpus ─────────────────────────────


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on", " 1 "])
def test_local_only_env_forces_the_local_path_without_a_corpus(monkeypatch, value):
    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", value)
    monkeypatch.setattr(memctx, "_has_local_corpus", lambda: False)
    remote_calls = _remote_must_not_run(monkeypatch)
    seen = {}
    _local_stub(
        monkeypatch,
        [{"title": "LOCAL-SENTINEL", "path": "lessons/core/local.md"}],
        seen=seen,
    )

    out = memctx.handle_memory_context({"task": "db lock", "domain": "python", "top_n": 2})

    assert remote_calls == []
    assert seen == {"task": "db lock", "domain": "python", "top": 6}, seen
    assert out["lesson_count"] == 1
    assert out["lessons"][0]["title"] == "LOCAL-SENTINEL"
    assert out["voice"] == "lesson-found"
    assert "LOCAL-SENTINEL" in out["context_block"]


def test_local_corpus_checkout_uses_local_path_and_never_network(monkeypatch, tmp_path):
    lessons = tmp_path / "lessons" / "core"
    lessons.mkdir(parents=True)
    (lessons / "x.md").write_text("# local lesson\n", encoding="utf-8")
    monkeypatch.setattr(_config, "REPO_ROOT", tmp_path)
    monkeypatch.delenv("MISAKANET_SERVER_LOCAL_ONLY", raising=False)
    assert memctx._has_local_corpus() is True

    remote_calls = _remote_must_not_run(monkeypatch)
    seen = {}
    _local_stub(
        monkeypatch,
        [{"title": "CHECKOUT-SENTINEL", "path": str(lessons / "x.md")}],
        seen=seen,
    )

    out = memctx.handle_memory_context({"task": "db lock", "top_n": 2})

    assert remote_calls == []
    assert seen == {"task": "db lock", "domain": None, "top": 6}, seen
    assert out["lesson_count"] == 1
    assert out["lessons"][0]["title"] == "CHECKOUT-SENTINEL"
    assert "CHECKOUT-SENTINEL" in out["context_block"]


@pytest.mark.parametrize(
    "layout, expected",
    [
        ("missing", False),
        ("empty_lessons", False),
        ("markdown", True),
        ("nested_markdown", True),
        ("lessons_json", True),
    ],
)
def test_has_local_corpus_distinguishes_real_corpus_from_empty_dirs(
    monkeypatch, tmp_path, layout, expected
):
    if layout == "empty_lessons":
        (tmp_path / "lessons").mkdir()
    elif layout == "markdown":
        (tmp_path / "lessons").mkdir()
        (tmp_path / "lessons" / "x.md").write_text("# x\n", encoding="utf-8")
    elif layout == "nested_markdown":
        nested = tmp_path / "lessons" / "core" / "deep"
        nested.mkdir(parents=True)
        (nested / "x.md").write_text("# x\n", encoding="utf-8")
    elif layout == "lessons_json":
        (tmp_path / "data").mkdir()
        (tmp_path / "data" / "lessons.json").write_text("[]", encoding="utf-8")

    monkeypatch.setattr(_config, "REPO_ROOT", tmp_path)

    assert memctx._has_local_corpus() is expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("1", True),
        ("true", True),
        ("YES", True),
        ("on", True),
        ("0", False),
        ("false", False),
        ("no", False),
        ("off", False),
        ("", False),
    ],
)
def test_local_only_env_truthy_values(monkeypatch, value, expected):
    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", value)
    assert memctx._local_only() is expected


def test_local_only_env_unset_is_false(monkeypatch):
    monkeypatch.delenv("MISAKANET_SERVER_LOCAL_ONLY", raising=False)
    assert memctx._local_only() is False
