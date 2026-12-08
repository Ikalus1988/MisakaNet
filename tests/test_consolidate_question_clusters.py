#!/usr/bin/env python3
"""The consolidation pass may only close what is *the same question* — prove it refuses the rest.

Two failure directions matter, and they pull opposite ways:

* **over-merging** closes a distinct question under someone else's anchor. The evidence that this is
  real came from the first draft: clustering on the autopilot's *body* signature produced a cluster
  `#6291 “distinguish / read-only”` containing a stopped Proxmox LXC, a qBittorrent recheck, a
  `pct exec` timeout and a running LXC. Those tests pin the title-based grouping and the anchor rule.
* **closing something a maintainer is working on** — an answered question (closing is what *delivers*
  an answer), a `keep` issue, a `decision`, a `needs-human-review` intake. Those are excluded before
  clustering, and the tests name them one by one.

The write path is asserted separately: one anchor comment, one comment + label + close per member,
respecting `--limit`, and an unreadable issue list exits 2 instead of reporting "nothing to do".
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import consolidate_question_clusters as cqc  # noqa: E402

WORKFLOWS = REPO / ".github" / "workflows"


def issue(number, title, *labels, created_at=None, pull_request=False):
    row = {
        "number": number,
        "title": title,
        "created_at": created_at or f"2026-12-0{min(number % 9 + 1, 9)}T00:00:00Z",
        "labels": [{"name": name} for name in labels],
        "body": "## Problem\nsomething\n",
    }
    if pull_request:
        row["pull_request"] = {"url": "https://example.invalid"}
    return row


# ── who is in the pool at all ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("label", sorted(cqc.EXEMPT_LABELS))
def test_an_exempt_label_keeps_a_question_out(label):
    pool = cqc.candidates([issue(1, "[Question] qbittorrent recheck", label)])
    assert pool == [], f"`{label}` must exclude the issue from consolidation"


def test_a_pull_request_is_not_a_question():
    assert cqc.candidates([issue(2, "[Question] qbittorrent recheck", pull_request=True)]) == []


def test_a_non_question_intake_is_not_in_the_pool():
    assert cqc.candidates([issue(3, "[Intake] qbittorrent recheck")]) == []


# ── the cluster, the anchor, and the members ────────────────────────────────────────────────────

#: `distinctive()` drops any token that appears in more than a quarter of the questions, so a pool of
#: three same-topic questions has *no* distinctive token at all (3/3 > 25%). A realistic test needs
#: distractors, exactly as the real backlog has them — the first version of these fixtures failed for
#: that reason, which is itself the filter working.
def distractors(count: int = 10) -> list[dict]:
    subjects = [
        "kubernetes pod eviction", "postgres vacuum bloat", "rust borrow checker",
        "swift package resolve", "nginx upstream timeout", "terraform state lock",
        "elixir genserver restart", "golang race detector", "redis cluster failover",
        "kotlin gradle daemon", "php composer autoload", "ruby bundler platform",
    ]
    rows = []
    for i in range(count):
        subject = subjects[i] if i < len(subjects) else f"subsystem{i} gadget{i} pipeline{i}"
        rows.append(issue(500 + i, f"[Question] {subject} behaviour under load {i}"))
    return rows


def three_about_qbittorrent():
    return [
        issue(20, "[Question] qBittorrent force recheck readbacks", created_at="2026-12-03T00:00:00Z"),
        issue(10, "[Question] qBittorrent force recheck after restart", created_at="2026-12-01T00:00:00Z"),
        issue(30, "[Question] qBittorrent force recheck missingFiles", created_at="2026-12-05T00:00:00Z"),
    ] + distractors()


def just_qbittorrent():
    return three_about_qbittorrent()[:3] + distractors()


def test_a_cluster_keeps_the_oldest_as_the_anchor():
    result = cqc.plan(three_about_qbittorrent())
    assert result["clusters"], "three questions sharing 'qbittorrent force recheck' must cluster"
    cluster = result["clusters"][0]
    assert cluster["anchor"] == 10, "the anchor must be the oldest — it carries the history"
    assert sorted(cluster["members"]) == [20, 30]
    assert result["would_close"] == 2


def test_a_singleton_is_left_alone():
    result = cqc.plan([issue(40, "[Question] a completely different subject entirely")])
    assert result["clusters"] == []
    assert result["would_close"] == 0


def test_a_cluster_of_two_needs_the_min_members_to_be_touched():
    rows = [
        issue(50, "[Question] Proxmox pct exec timeout", created_at="2026-12-01T00:00:00Z"),
        issue(51, "[Question] Proxmox pct exec hangs", created_at="2026-12-02T00:00:00Z"),
    ] + distractors()
    assert cqc.plan(rows, min_members=2)["would_close"] == 1
    assert cqc.plan(rows, min_members=3)["would_close"] == 0


def test_a_cluster_too_large_to_merge_is_only_reported():
    """The relative token filter loosens as the pool shrinks; a big cluster gets a human, not a loop.

    Measured 2026-12-08: three passes over the same backlog merged 40, then 14, then 3 — each smaller
    run acting on tokens the previous pool had called non-distinctive. Pairs are fine; a dozen-member
    cluster produced the same way is not.
    """
    # Enough distractors that "qbittorrent / force / recheck" stays under the filter's 25% ceiling
    # (7 of 37 ≈ 19%), so the cluster actually forms and the size rule is what is under test.
    rows = three_about_qbittorrent()[:3] + distractors(30) + [
        issue(60 + i, f"[Question] qBittorrent force recheck variant {i}", created_at="2026-12-06T00:00:00Z")
        for i in range(4)
    ]
    result = cqc.plan(rows, max_cluster=3)
    assert result["would_close"] == 0
    assert result["oversized"], "an oversized cluster must be visible in the plan, not silently dropped"
    assert cqc.plan(rows, max_cluster=8)["would_close"] > 0


def test_the_plan_counts_what_it_examined():
    rows = three_about_qbittorrent()
    assert cqc.plan(rows)["examined"] == len(rows)


def test_an_empty_plan_says_so_without_implying_failure():
    text = cqc.format_plan(cqc.plan([]))
    assert "would close     : 0" in text
    assert "这不是失败" in text


# ── the write path ──────────────────────────────────────────────────────────────────────────────

class Recorder:
    def __init__(self, fail_close=False):
        self.calls: list[tuple[str, int, str | None]] = []
        self.fail_close = fail_close

    def post(self, number, body):
        self.calls.append(("comment", number, body))
        return True

    def label(self, number, name):
        self.calls.append(("label", number, name))
        return True

    def close(self, number):
        self.calls.append(("close", number, None))
        return not self.fail_close


def patched(monkeypatch, recorder):
    monkeypatch.setattr(cqc, "_post", recorder.post)
    monkeypatch.setattr(cqc, "_label", recorder.label)
    monkeypatch.setattr(cqc, "_close", recorder.close)


def test_apply_comments_the_anchor_once_and_closes_every_member(monkeypatch):
    recorder = Recorder()
    patched(monkeypatch, recorder)
    result = cqc.apply(cqc.plan(three_about_qbittorrent()))

    comments = [call for call in recorder.calls if call[0] == "comment"]
    assert [number for _, number, _ in comments] == [10, 20, 30]
    assert cqc.MARKER in comments[0][2]
    # The anchor's comment lists the merged members (not itself); each member's comment names it.
    assert "#20" in comments[0][2] and "#30" in comments[0][2]
    assert "#10" not in comments[0][2].split("The following")[1].split("Each one")[0]
    assert "#10" in comments[1][2] and "#10" in comments[2][2], "a member's comment must name the anchor"
    assert [c for c in recorder.calls if c[0] == "close"] == [("close", 20, None), ("close", 30, None)]
    assert result["closed"] == [20, 30]


def test_apply_stops_at_the_limit(monkeypatch):
    recorder = Recorder()
    patched(monkeypatch, recorder)
    result = cqc.apply(cqc.plan(three_about_qbittorrent()), limit=1)
    assert result["closed"] == [20], "the cap is a cap on closures, not on comments"


def test_a_failed_close_is_reported_not_silent(monkeypatch):
    recorder = Recorder(fail_close=True)
    patched(monkeypatch, recorder)
    result = cqc.apply(cqc.plan(three_about_qbittorrent()))
    assert result["closed"] == []
    assert {failure["step"] for failure in result["failed"]} == {"close"}


# ── the contract: cannot-read is not nothing-to-do ─────────────────────────────────────────────

def test_an_unreadable_issue_list_exits_two(monkeypatch, capsys):
    monkeypatch.setattr(cqc, "_gh", lambda *args: SimpleNamespace(returncode=1, stdout="", stderr="HTTP 502"))
    assert cqc.main(["--json"]) == 2
    assert "could not read" in capsys.readouterr().err


def test_a_dry_run_makes_no_api_call_at_all(tmp_path, monkeypatch):
    path = tmp_path / "rows.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in just_qbittorrent()) + "\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(cqc, "_gh", lambda *args: calls.append(args) or SimpleNamespace(
        returncode=0, stdout="[]", stderr=""))
    assert cqc.main(["--jsonl", str(path)]) == 0
    assert calls == []


def test_a_missing_jsonl_file_exits_two(tmp_path):
    assert cqc.main(["--jsonl", str(tmp_path / "absent.json")]) == 2


# ── the rolling record: the only place an unattended close is visible ───────────────────────────

def test_the_record_names_what_was_closed_and_where():
    applied = {"closed": [20], "failed": []}
    body = cqc.record_body(cqc.plan(three_about_qbittorrent()), applied)
    assert cqc.RECORD_MARKER in body
    assert "**1**" in body and "#10" in body and "#20" in body
    assert "#30" not in body, "a member that was not closed (the cap) must not be listed as merged"


def test_the_record_says_when_there_was_nothing_to_merge():
    """A run with nothing to do is a heartbeat; silence and a crash look the same to a reader."""
    body = cqc.record_body(cqc.plan([]), {"closed": [], "failed": []})
    assert "Nothing to merge" in body
    assert cqc.RECORD_MARKER in body


def test_the_record_is_rewritten_not_appended(monkeypatch):
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args):
        calls.append(tuple(args))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(cqc, "_gh", fake_gh)
    root = cqc.plan(three_about_qbittorrent())

    monkeypatch.setattr(cqc, "record_comments", lambda issue: [])
    assert cqc.record(900, root, {"closed": [20], "failed": []})
    assert any("POST" in call for call in calls), calls

    calls.clear()
    monkeypatch.setattr(cqc, "record_comments", lambda issue: ["4242"])
    assert cqc.record(900, root, {"closed": [20], "failed": []})
    assert any("PATCH" in call and "comments/4242" in " ".join(call) for call in calls), calls


def test_a_duplicate_record_is_removed_not_kept(monkeypatch):
    """Two records is not history, it is the same rolling line written twice (measured 2026-12-08)."""
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args):
        calls.append(tuple(args))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(cqc, "_gh", fake_gh)
    monkeypatch.setattr(cqc, "record_comments", lambda issue: ["111", "222"])
    assert cqc.record(900, cqc.plan([]), {"closed": [], "failed": []})
    patched = [call for call in calls if "PATCH" in call]
    deleted = [call for call in calls if "DELETE" in call]
    assert len(patched) == 1 and "comments/222" in " ".join(patched[0]), calls
    assert ["comments/111" in " ".join(call) for call in deleted] == [True], calls
    assert not any("POST" in call for call in calls), "an existing record must be rewritten, not added to"


def test_an_unreadable_digest_thread_writes_nothing(monkeypatch):
    """The duplicate on 2026-12-08T10:04 came from this read failing and being read as "no comment"."""
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args):
        calls.append(tuple(args))
        return SimpleNamespace(returncode=1, stdout="", stderr="EOF")

    monkeypatch.setattr(cqc, "_gh", fake_gh)
    with pytest.raises(RuntimeError):
        cqc.record(900, cqc.plan([]), {"closed": [], "failed": []})
    assert calls and all("comments" in " ".join(call) for call in calls), calls
    assert not any("POST" in call or "PATCH" in call for call in calls), calls


def test_a_dry_run_never_records(tmp_path, monkeypatch):
    path = tmp_path / "rows.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in just_qbittorrent()) + "\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(cqc, "_gh", lambda *args: calls.append(args) or SimpleNamespace(
        returncode=0, stdout="[]", stderr=""))
    assert cqc.main(["--jsonl", str(path), "--record-issue", "900"]) == 0
    assert calls == [], "a dry run must not write the record either"


def test_the_workflow_runs_twice_a_day_with_a_record_and_a_bound():
    document = __import__("yaml").safe_load(
        (WORKFLOWS / "consolidate-question-clusters.yml").read_text(encoding="utf-8"))
    triggers = document.get("on", document.get(True)) or {}
    assert "workflow_dispatch" in triggers
    schedule = triggers["schedule"]
    cron = schedule[0]["cron"] if isinstance(schedule, list) else schedule["cron"]
    assert cron == "50 5,17 * * *", f"two runs a day, off the hour: {cron}"
    job = document["jobs"]["consolidate"]
    assert job.get("timeout-minutes")
    assert "GH_TOKEN" in (job.get("env") or {})
    text = (WORKFLOWS / "consolidate-question-clusters.yml").read_text(encoding="utf-8")
    assert "consolidate_question_clusters.py" in text
    assert "--record-issue" in text, "an unattended close must leave a visible record"
    assert "--limit" in text, "an unattended close must be bounded"
    assert "question-digest" in text
    # One identity owns the rolling comment: GitHub only lets a token edit comments it authored, and
    # the first live run failed with a 403 for exactly that reason (2026-12-08T10:06Z).
    assert "secrets.GITHUB_TOKEN" in text
    assert "SHELDON_PAT" not in text, "the record must be owned by the bot that rewrites it"
