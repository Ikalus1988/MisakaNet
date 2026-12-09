#!/usr/bin/env python3
"""The independent population check must fail closed in every direction.

Four outcomes are tested against fake HTTP responses — never the network — because the one thing a
*check* may not do is turn "I could not tell" into "consistent":

* equal numbers → 0, one line naming all three;
* a different number → 1, with both sides printed;
* no token → 2 (nothing was checked);
* a D1 refusal → non-zero, carrying Cloudflare's own `code` (HTTP 400 + `code: 7500` is a quota
  refusal, not a malformed request — see `intake_pipeline._d1_query`).
"""
from __future__ import annotations

import importlib.util
import io
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "verify_question_population", REPO / "scripts" / "verify_question_population.py")
vqp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vqp)


class _Resp:
    def __init__(self, payload):
        self._body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _fake_d1(aggregate: int, grouped_pending: int, seen: list | None = None):
    """A `urlopen` stand-in that answers by the SQL it is given."""

    def opener(req, timeout=None):
        sql = json.loads(req.data.decode())["sql"]
        if seen is not None:
            seen.append({"url": req.full_url, "sql": sql})
        if "GROUP BY" in sql:
            return _Resp({"success": True, "errors": [], "result": [{
                "success": True,
                "results": [{"status": "answered", "n": 10},
                            {"status": "pending", "n": grouped_pending}]}]})
        return _Resp({"success": True, "errors": [], "result": [{
            "success": True, "results": [{"n": aggregate}]}]})

    return opener


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")


def test_agreement_passes_and_prints_three_numbers(monkeypatch, capsys):
    monkeypatch.setattr(urllib.request, "urlopen", _fake_d1(501, 501))
    assert vqp.main(["--expected", "501"]) == 0
    out = capsys.readouterr().out
    assert "PASS" in out
    assert "501" in out and out.count("501") == 3, out


def test_a_different_number_fails_with_both_sides(monkeypatch, capsys):
    monkeypatch.setattr(urllib.request, "urlopen", _fake_d1(501, 501))
    assert vqp.main(["--expected", "499"]) == 1
    err = capsys.readouterr().err
    assert "MISMATCH" in err
    assert "501" in err and "499" in err, err


def test_the_two_aggregates_must_agree_too(monkeypatch, capsys):
    # The job's own number matches the COUNT(*), but the GROUP BY disagrees — that is a bug in one
    # of the two statements, and this check exists exactly to notice it instead of picking a winner.
    monkeypatch.setattr(urllib.request, "urlopen", _fake_d1(501, 500))
    assert vqp.main(["--expected", "501"]) == 1
    err = capsys.readouterr().err
    assert "501" in err and "500" in err, err


def test_no_token_is_not_a_pass(monkeypatch, capsys):
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)

    def boom(*_a, **_k):
        raise AssertionError("a missing token must not reach the network")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert vqp.main(["--expected", "501"]) == 2
    err = capsys.readouterr().err
    assert "NOT CHECKED" in err


def test_a_d1_refusal_carries_the_cloudflare_code(monkeypatch, capsys):
    body = json.dumps({"success": False, "errors": [
        {"code": 7500, "message": "daily read quota exceeded"}]}).encode()

    def refuse(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(body))

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    rc = vqp.main(["--expected", "501"])
    assert rc != 0 and rc != 1
    err = capsys.readouterr().err
    assert "7500" in err and "quota" in err, err


def test_the_read_does_not_go_through_the_shared_query_function(monkeypatch):
    """The whole point: its own POST to the D1 HTTP API, not `intake_pipeline._d1_query`."""
    seen: list = []
    monkeypatch.setattr(urllib.request, "urlopen", _fake_d1(501, 501, seen))
    assert vqp.main(["--expected", "501"]) == 0
    assert len(seen) == 2
    for call in seen:
        assert call["url"].startswith("https://api.cloudflare.com/client/v4/accounts/")
        assert "/d1/database/" in call["url"] and call["url"].endswith("/query")
    assert any("COUNT(*)" in c["sql"] for c in seen)
    assert any("GROUP BY status" in c["sql"] for c in seen)
