#!/usr/bin/env python3
"""The digest receipt **sweeper** (#6390 stage 4, vol 66 §5-2).

`--digest-issue N --post` can put a receipt on the right week's thread, but nothing found the set of
questions that need one: a digest question has no issue of its own, so `--sweep` (which lists open
*issues*) cannot see it. The population is `digest_questions` rows — `status='answered'`, carrying
the week in `digest_issue` — and the difference that matters is "a lesson already cites
`q-<dedup8>`".

Three properties are the point of this file, and each is a failure the neighbouring code already
paid for:

* **pending is not answered.** A receipt says "your question became a lesson"; over a question that
  has no stored answer, that is a claim the reader cannot act on.
* **the container is data, never a guess.** It is read from `digest_questions.digest_issue`, the
  column written when the comment was created; a row without one is reported and skipped.
* **dry run is the default, and the run is idempotent.** `--apply` is the only write path, and the
  second run edits the receipt the first one posted instead of posting another (#6588).

The D1 client is injectable and these tests never touch the network. The response shapes are not
guessed: on 2026-12-14 the mcporter OAuth read was reproduced against the live `misakanet-db`
(read-only, 3 rows in `digest_questions`) and returned a bare array — the shape one test below pins,
because `_d1_rows` only knew the token API's envelope and silently answered 0 rows.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

import intake_receipt  # noqa: E402


def _corpus(tmp_path, *citations: str):
    """A lessons tree whose frontmatter cites the given digest ids."""
    tree = tmp_path / "lessons"
    (tree / "contrib").mkdir(parents=True, exist_ok=True)
    for i, citation in enumerate(citations):
        (tree / "contrib" / f"q_{i}.md").write_text(
            '---\ntitle: "answer to a digest question"\ndomain: test\nstatus: published\n'
            f'evidence_level: "E1"\nprovenance:\n  issue: "{citation}"\n'
            '---\n\n## Problem\n\nTest.\n',
            encoding="utf-8")
    return intake_receipt._corpus(tree)


def _row(dedup="1a2b3c4d", container=6668, status="answered", **over):
    row = {"dedup_hash": dedup, "digest_issue": container, "problem": "a question",
           "status": status, "answered_at": "2026-12-14T00:00:00Z"}
    row.update(over)
    return row


class DigestGh:
    """A digest thread as a read/write surface: `--paginate` reads, one write per call.

    Stateful on purpose: the idempotency test has to run the sweep twice and see the receipt the
    first run posted, not a stub that forgets it.
    """

    def __init__(self, threads: dict[int, list[str]] | None = None, fail_comment_on=()):
        self.threads = {n: list(first_lines) for n, first_lines in (threads or {}).items()}
        self.fail_comment_on = set(fail_comment_on)
        self.calls: list[tuple[list[str], str | None]] = []
        self.created = 0
        self.updated = 0
        self._next_id = 1000

    def __call__(self, args, body=None):
        self.calls.append((list(args), body))
        if "--paginate" in args:
            match = re.search(r"/issues/(\d+)/comments", args[2])
            issue = int(match.group(1)) if match else 0
            rows = self.threads.get(issue, [])
            return True, "\n".join(f"{self._next_id + i}\t{first}" for i, first in enumerate(rows))
        if args[:2] == ["issue", "comment"]:
            issue = int(args[2])
            if issue in self.fail_comment_on:
                return False, "boom"
            self.created += 1
            self._next_id += 1
            self.threads.setdefault(issue, []).append((body or "").splitlines()[0])
            return True, "ok"
        if "PATCH" in args:
            self.updated += 1
            return True, "ok"
        return True, "ok"


def test_only_an_answered_digest_question_is_a_candidate(tmp_path):
    corpus = _corpus(tmp_path, "q-1a2b3c4d")
    rows = [_row(), _row(status="pending")]
    found = intake_receipt.converted_digest_questions(rows=rows, corpus=corpus)
    assert [row["status"] for row in found] == ["answered"], found


def test_a_question_no_lesson_cites_is_not_a_candidate(tmp_path):
    corpus = _corpus(tmp_path, "q-ffffffff")
    assert intake_receipt.converted_digest_questions(rows=[_row()], corpus=corpus) == []


def test_the_container_is_the_digest_issue_column(tmp_path, capsys):
    corpus = _corpus(tmp_path, "q-1a2b3c4d")
    gh = DigestGh({6668: ["<!-- question:1a2b3c4d -->"]})
    rc = intake_receipt.sweep_digest_receipts(
        rows=[_row(container=6668)], corpus=corpus, opener=gh)
    assert rc == 0
    read = gh.calls[0][0][2]
    assert read == "/repos/Ikalus1988/MisakaNet/issues/6668/comments?per_page=100", read
    assert "digest #6668" in capsys.readouterr().out


def test_the_default_is_a_dry_run_and_writes_nothing(tmp_path, capsys):
    corpus = _corpus(tmp_path, "q-1a2b3c4d")
    gh = DigestGh({6668: ["<!-- question:1a2b3c4d -->"]})
    rc = intake_receipt.sweep_digest_receipts(
        rows=[_row()], corpus=corpus, opener=gh)
    out = capsys.readouterr().out
    assert rc == 0
    assert gh.created == 0 and gh.updated == 0, "dry run wrote a comment"
    assert "would post" in out and "--apply" in out, out


def test_apply_posts_once_and_the_next_run_edits_in_place(tmp_path, capsys):
    corpus = _corpus(tmp_path, "q-1a2b3c4d")
    gh = DigestGh({6668: ["<!-- question:1a2b3c4d -->"]})

    assert intake_receipt.sweep_digest_receipts(
        apply=True, rows=[_row()], corpus=corpus, opener=gh) == 0
    assert gh.created == 1 and gh.updated == 0
    posted = gh.threads[6668][-1]
    assert posted == "<!-- intake-receipt-for: 1a2b3c4d -->", posted

    assert intake_receipt.sweep_digest_receipts(
        apply=True, rows=[_row()], corpus=corpus, opener=gh) == 0
    assert gh.created == 1, "a second receipt was posted"
    assert gh.updated == 1, "the existing receipt was not edited"
    assert "receipt updated on digest #6668" in capsys.readouterr().out


def test_a_dry_run_of_an_existing_receipt_reports_the_update_and_does_not_write(tmp_path, capsys):
    corpus = _corpus(tmp_path, "q-1a2b3c4d")
    gh = DigestGh({6668: ["<!-- question:1a2b3c4d -->", "<!-- intake-receipt-for: 1a2b3c4d -->"]})
    assert intake_receipt.sweep_digest_receipts(
        rows=[_row()], corpus=corpus, opener=gh) == 0
    out = capsys.readouterr().out
    assert gh.created == 0 and gh.updated == 0
    assert "would update the existing receipt" in out, out


def test_a_row_without_a_container_is_reported_and_skipped(tmp_path, capsys):
    corpus = _corpus(tmp_path, "q-1a2b3c4d")
    gh = DigestGh({6668: ["<!-- question:1a2b3c4d -->"]})
    rc = intake_receipt.sweep_digest_receipts(
        apply=True, rows=[_row(container=None)], corpus=corpus, opener=gh)
    out = capsys.readouterr().out
    assert rc == 0
    assert gh.created == 0 and gh.calls == [], "a container was guessed or read"
    assert "digest_issue` is missing" in out and "no container" in out, out


def test_one_failing_row_does_not_abandon_the_rest(tmp_path, capsys):
    corpus = _corpus(tmp_path, "q-1a2b3c4d", "q-2b3c4d5e")
    rows = [_row(container=6668), _row(dedup="2b3c4d5e", container=6669)]
    gh = DigestGh({6668: ["<!-- question:1a2b3c4d -->"],
                   6669: ["<!-- question:2b3c4d5e -->"]}, fail_comment_on={6668})
    rc = intake_receipt.sweep_digest_receipts(apply=True, rows=rows, corpus=corpus, opener=gh)
    out = capsys.readouterr().out
    assert rc == 1, "a failed row must be visible in the exit code"
    assert "failed" in out and "1 failed" in out, out
    assert gh.created == 1, gh.threads
    assert gh.threads[6669][-1].startswith("<!-- intake-receipt-for: 2b3c4d5e"), gh.threads


def test_the_d1_response_uses_the_shared_parser_and_filters_pending():
    seen = {}

    def fake_d1(sql, params=None):
        seen["sql"] = sql
        return {"result": [{"results": [
            {"dedup_hash": "1a2b3c4d", "digest_issue": 6668, "status": "answered"},
            {"dedup_hash": "ffffffff", "digest_issue": 6668, "status": "pending"},
        ], "meta": {}}]}

    rows = intake_receipt.answered_digest_questions(d1_query=fake_d1)
    assert [row["dedup_hash"] for row in rows] == ["1a2b3c4d"], rows
    assert rows[0]["digest_issue"] == 6668
    assert "digest_questions" in seen["sql"] and "answered" in seen["sql"], seen["sql"]


def test_an_unreachable_d1_is_a_clear_refusal(capsys):
    def broken_d1(sql, params=None):
        raise RuntimeError("no token")

    rc = intake_receipt.sweep_digest_receipts(rows=None, d1_query=broken_d1)
    err = capsys.readouterr().err
    assert rc == 2, "no D1 must not look like a clean sweep"
    assert "D1 read failed" in err and "nothing written" in err, err


def test_three_pending_rows_in_the_mcporter_shape_are_filtered_not_lost():
    """The bug that motivated this file's shape test: a bare-array answer read as 0 rows.

    Live `digest_questions` had 3 rows, all `pending`; `_d1_rows` returned [] because it only knew
    the token API's `{"result": [...]}` envelope. Both facts still produce an empty answer from
    `answered_digest_questions`, so the assertions have to separate them: the parser must see 3
    rows first, and the filtered answer is then 0 *because of status*, not because the transport
    was unreadable.
    """
    from scripts.sync_answered_questions import _d1_rows

    rows = [{"dedup_hash": f"{i:08x}", "digest_issue": 6668, "status": "pending"}
            for i in (1, 2, 3)]
    response = [{"results": rows, "success": True, "meta": {"rows_read": 3}}]

    parsed = _d1_rows(response)
    assert len(parsed) == 3, f"the parser lost rows on the mcporter shape: {parsed}"
    assert {row["status"] for row in parsed} == {"pending"}
    assert intake_receipt.answered_digest_questions(
        d1_query=lambda sql, params=None: response) == []
