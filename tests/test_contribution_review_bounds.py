#!/usr/bin/env python3
"""Boundary and integrity regression tests for scripts/contribution_review.py.

Covers:
- accept_contribution parameter validation before any queue write
- rollback when grant_credits raises or reports an error
- malformed queue rows (missing status/type/id) never raise KeyError
- convert_to_draft slug sanitization, path traversal guard, atomic write
- frontmatter scalar escaping (no YAML injection)
"""
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts import contribution_review as review
from scripts import contribution_queue
from scripts.contribution_queue import get_contribution, submit_contribution
from scripts.usage_meter import grant_credits as real_grant


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    queue_file = tmp_path / "contribution_queue.jsonl"
    usage_file = tmp_path / "usage_credits.jsonl"
    repo_root = tmp_path / "repo"
    monkeypatch.setattr(contribution_queue, "QUEUE_FILE", queue_file)
    monkeypatch.setattr("scripts.usage_meter.USAGE_FILE", usage_file)
    monkeypatch.setattr(review, "REPO_ROOT", repo_root)
    return {
        "tmp_path": tmp_path,
        "queue_file": queue_file,
        "usage_file": usage_file,
        "repo_root": repo_root,
    }


def _write_queue(queue_file: Path, items: list[dict]) -> None:
    queue_file.parent.mkdir(parents=True, exist_ok=True)
    queue_file.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items),
        encoding="utf-8",
    )


# ── accept_contribution validation ──


@pytest.mark.parametrize("bad_credits", [-5, True, False, "10", 1.5, None])
def test_accept_rejects_invalid_credits_without_touching_queue(isolated, monkeypatch, bad_credits):
    created = submit_contribution(contrib_type="intake", message="good fix", user="anon:test")
    cid = created["id"]
    grant_mock = Mock(side_effect=real_grant)
    monkeypatch.setattr(review, "grant_credits", grant_mock)

    result = review.accept_contribution(cid, credits=bad_credits)

    assert "error" in result
    assert grant_mock.call_count == 0
    current = get_contribution(cid)
    assert current is not None
    assert current["status"] == "pending"


def test_accept_grants_then_marks_accepted(isolated, monkeypatch):
    created = submit_contribution(contrib_type="intake", message="good fix", user="anon:test")
    cid = created["id"]

    result = review.accept_contribution(cid, credits=20, note="verified")

    assert result["accepted"] is True
    assert result["credits_granted"] == 20
    assert get_contribution(cid)["status"] == "accepted"
    assert isolated["usage_file"].exists()


@pytest.mark.parametrize("exc", [ValueError("bad credits"), OSError("disk full")])
def test_accept_rolls_back_pending_when_grant_raises(isolated, monkeypatch, exc):
    created = submit_contribution(contrib_type="intake", message="good fix", user="anon:rollback")
    cid = created["id"]
    failing = Mock(side_effect=exc)
    monkeypatch.setattr(review, "grant_credits", failing)

    result = review.accept_contribution(cid, credits=10)

    assert "error" in result
    assert get_contribution(cid)["status"] == "pending"
    assert not isolated["usage_file"].exists()

    # A retry after the failure must succeed instead of being stuck in "accepted".
    monkeypatch.setattr(review, "grant_credits", real_grant)
    retry = review.accept_contribution(cid, credits=10)
    assert retry["accepted"] is True
    assert retry["credits_granted"] == 10
    assert get_contribution(cid)["status"] == "accepted"


def test_accept_rolls_back_when_grant_returns_error(isolated, monkeypatch):
    created = submit_contribution(contrib_type="intake", message="good fix", user="anon:test")
    cid = created["id"]
    monkeypatch.setattr(
        review,
        "grant_credits",
        Mock(return_value={"error": "credits must be a positive integer", "granted": False}),
    )

    result = review.accept_contribution(cid, credits=10)

    assert "error" in result
    assert get_contribution(cid)["status"] == "pending"


# ── malformed queue rows ──


def test_malformed_queue_rows_do_not_raise_key_error(isolated, monkeypatch):
    _write_queue(
        isolated["queue_file"],
        [
            {"id": "contrib_no_status", "type": "intake"},
            {"id": "contrib_no_type", "status": "pending", "message": "hello"},
            {"status": "pending", "message": "no id"},
            {"id": "contrib_bad_status", "status": "unknown", "type": "intake"},
        ],
    )

    assert "error" in review.accept_contribution("contrib_no_status")
    assert "error" in review.reject_contribution("contrib_no_status")
    assert "error" in review.convert_to_draft("contrib_no_status", "lesson", "general")
    assert "error" in review.accept_contribution("contrib_bad_status")

    # Empty/missing type falls back to default reward without KeyError.
    grant_mock = Mock(side_effect=real_grant)
    monkeypatch.setattr(review, "grant_credits", grant_mock)
    accepted = review.accept_contribution("contrib_no_type")
    assert accepted["accepted"] is True
    assert accepted["credits_granted"] == 10
    assert accepted["user"] == "anonymous"

    summary = review.show_review_summary()
    assert summary["pending"] >= 1
    assert all("id" in item and "type" in item for item in summary["pending_items"])


def test_reject_cannot_read_status_on_missing_row(isolated):
    _write_queue(isolated["queue_file"], [{"id": "contrib_nostatus", "message": "x"}])
    result = review.reject_contribution("contrib_nostatus")
    assert "error" in result


# ── convert_to_draft validation / traversal ──


def test_convert_rejects_invalid_draft_type(isolated):
    created = submit_contribution(
        contrib_type="lesson", title="Fix DCO", problem="DCO fails", fix="amend"
    )
    cid = created["id"]

    for bad in ("published", "", None, ["lesson"]):
        result = review.convert_to_draft(cid, bad, "devops")
        assert "error" in result

    drafts_dir = isolated["repo_root"] / "lessons" / "drafts"
    assert not drafts_dir.exists() or list(drafts_dir.iterdir()) == []
    assert get_contribution(cid)["status"] == "pending"


def test_convert_accepts_rescue_type(isolated):
    created = submit_contribution(
        contrib_type="lesson", title="Rescue Case", problem="P", fix="F"
    )
    result = review.convert_to_draft(created["id"], "rescue", "devops")
    assert result["converted"] is True
    content = (isolated["repo_root"] / result["draft_path"]).read_text(encoding="utf-8")
    assert "rescue" in content


def test_convert_path_traversal_contained_in_drafts_dir(isolated):
    cid = "../../escaped"
    _write_queue(
        isolated["queue_file"],
        [
            {
                "id": cid,
                "type": "lesson",
                "status": "pending",
                "title": "纯中文标题",
                "message": "中文描述",
                "problem": "问题",
                "fix": "修复",
            }
        ],
    )

    result = review.convert_to_draft(cid, "lesson", "devops")

    assert result["converted"] is True
    tmp_path = isolated["tmp_path"]
    assert not (tmp_path / "escaped.md").exists()
    assert not (isolated["repo_root"] / "lessons" / "escaped.md").exists()

    drafts_dir = (isolated["repo_root"] / "lessons" / "drafts").resolve()
    draft_path = (isolated["repo_root"] / result["draft_path"]).resolve()
    assert draft_path.is_relative_to(drafts_dir)
    assert draft_path.exists()
    assert [p.name for p in drafts_dir.iterdir()] == [draft_path.name]
    assert not any(p.suffix == ".tmp" for p in drafts_dir.iterdir())


def test_convert_slug_fallback_hash_for_all_symbol_id(isolated):
    cid = "../.."
    _write_queue(
        isolated["queue_file"],
        [{"id": cid, "type": "lesson", "status": "pending", "title": "!!!", "message": "m"}],
    )

    result = review.convert_to_draft(cid, "lesson", "general")

    assert result["converted"] is True
    drafts_dir = (isolated["repo_root"] / "lessons" / "drafts").resolve()
    draft_path = (isolated["repo_root"] / result["draft_path"]).resolve()
    assert draft_path.is_relative_to(drafts_dir)
    assert draft_path.name.startswith("contrib-")
    assert len(draft_path.stem.split("-", 1)[1]) == 12


# ── frontmatter injection ──


def test_convert_frontmatter_escapes_injection(isolated):
    cid = 'contrib_evil"\ninjected_id: 1\nx: "'
    title = 'Evil " title\nstatus: published\nfoo: bar'
    domain = 'devops"\nstatus: published\nx: "'
    source = 'src"\nstatus: published\nnested: "value'
    _write_queue(
        isolated["queue_file"],
        [
            {
                "id": cid,
                "type": "lesson",
                "status": "pending",
                "title": title,
                "message": "body",
                "problem": "p",
                "fix": "f",
                "source": source,
            }
        ],
    )

    result = review.convert_to_draft(cid, "lesson", domain)

    assert result["converted"] is True
    content = (isolated["repo_root"] / result["draft_path"]).read_text(encoding="utf-8")
    assert content.startswith("---\n")
    frontmatter_text = content.split("---", 2)[1]
    parsed = yaml.safe_load(frontmatter_text)

    assert isinstance(parsed, dict)
    assert parsed["status"] == "draft"
    assert parsed["title"] == title
    assert parsed["domain"] == domain
    assert parsed["source"] == source
    assert parsed["contrib_id"] == cid
    assert parsed["tags"] == ["contributed", "lesson"]
    assert set(parsed) == {
        "title",
        "domain",
        "tags",
        "language",
        "status",
        "source",
        "contrib_id",
        "created",
        "confidence",
    }


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
