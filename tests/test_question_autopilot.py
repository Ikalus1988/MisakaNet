#!/usr/bin/env python3
"""The question autopilot must triage without ever answering, and must not cry wolf while doing it.

Two failure modes matter more here than in most scripts, because its output is public:

* **claiming coverage it did not measure.** An unreachable endpoint must come back `unknown`, never
  "the corpus has nothing on this" — the second is the one verdict a human acts on.
* **collapsing every question into one cluster.** The first version did exactly that (one 12-member
  group) because it shared a hand-written stopword list instead of measuring which tokens distinguish
  anything; the sweep that fixed it is recorded above `CLUSTER_MIN_SHARED`.

And one structural property: the receipt must be registered as an automated marker, or the sync script
would store a triage comment in D1 as if a maintainer had answered.
"""
from __future__ import annotations

import importlib.util
import pathlib
import re
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

spec = importlib.util.spec_from_file_location("question_autopilot", REPO / "scripts" / "question_autopilot.py")
qa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qa)

from scripts.sync_answered_questions import AUTOMATED_MARKERS, ANSWER_MARKERS, extract_answer  # noqa: E402
from scripts import consolidate_question_clusters as cqc  # noqa: E402


def _item(number: int, text: str, title: str = "") -> dict:
    return {"number": number, "title": title or text[:60], "tokens": qa.tokens(text)}


# ── coverage verdicts ───────────────────────────────────────────────────────

def test_an_unreachable_endpoint_is_unknown_not_uncovered(monkeypatch):
    def dead(*_a, **_k):
        raise ConnectionResetError("connection reset by peer")

    monkeypatch.setattr(qa.urllib.request, "urlopen", dead)
    result = qa.corpus_answers("anything")
    assert result["ok"] is False
    assert result["no_match"] is None, "an unreachable endpoint reported a coverage verdict"
    assert result["lessons"] == [] and result["faq"] == []


def test_an_unparseable_body_is_unknown_too(monkeypatch):
    class Resp:
        def read(self): return b'{"result":{"content":[{"text":"not json"}]}}'
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(qa.urllib.request, "urlopen", lambda *a, **k: Resp())
    assert qa.corpus_answers("q")["ok"] is False


def test_faq_hits_are_not_counted_as_lesson_coverage(monkeypatch):
    payload = ('{"no_match": false, "results": ['
               '{"id": "faq-issue-1", "type": "faq"}, {"id": "real-lesson", "type": "lesson"}]}')
    class Resp:
        def read(self): return ('{"result":{"content":[{"text":%s}]}}' % qa.json.dumps(payload)).encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(qa.urllib.request, "urlopen", lambda *a, **k: Resp())
    got = qa.corpus_answers("q")
    assert got["ok"] and [r["id"] for r in got["lessons"]] == ["real-lesson"]
    assert [r["id"] for r in got["faq"]] == ["faq-issue-1"]


# ── clustering ──────────────────────────────────────────────────────────────

def test_two_questions_on_the_same_subject_cluster():
    items = [
        _item(2255, "How should Chrome headless PDF generation be supervised on macOS when the PDF file "
                    "is written but the process does not exit before a 40 second timeout"),
        _item(2259, "What causes macOS Chrome headless print-to-pdf to remain alive after writing a "
                    "complete local PDF and which supported flags allow clean termination"),
    ]
    qa.distinctive(items)
    groups = qa.cluster(items)
    assert groups and groups[0]["members"] == [2255, 2259], groups


def test_two_unrelated_questions_do_not_cluster():
    items = [
        _item(2169, "What is the least disruptive way to pause and later resume a detached Git "
                    "maintenance loose-objects pack-objects process that saturates many CPU cores"),
        _item(2266, "For Codex CLI on macOS with cli_auth_credentials_store=keyring which supported "
                    "read-only checks distinguish item access-control denial"),
    ]
    qa.distinctive(items)
    assert qa.cluster(items) == []


def test_complete_linkage_does_not_chain():
    """The regression that made the first version useless: 12 questions in one cluster.

    Calls `cluster()` **without** `distinctive()`, because the property under test is the linkage rule,
    not the token filter — the first version of this test built a chain whose shared tokens the filter
    then removed, so it passed trivially and a single-linkage mutation went unnoticed. Here 1-2 share
    three tokens and 2-3 share three, but 1-3 share only two: single linkage merges all three, complete
    linkage must not.
    """
    items = [
        {"number": 1, "tokens": {"p", "q", "r", "s"}},
        {"number": 2, "tokens": {"p", "q", "r", "t"}},
        {"number": 3, "tokens": {"p", "q", "t", "u"}},
    ]
    groups = qa.cluster(items)
    assert [g["members"] for g in groups] == [[1, 2]], groups
    for group in groups:                      # ...and the invariant that makes it meaningful
        for i in group["members"]:
            for j in group["members"]:
                if i == j:
                    continue
                a = next(x for x in items if x["number"] == i)["tokens"]
                b = next(x for x in items if x["number"] == j)["tokens"]
                assert len(a & b) >= qa.CLUSTER_MIN_SHARED, (i, j, sorted(a & b))


def test_a_token_in_most_questions_is_dropped():
    items = [_item(n, f"macos configuration check token{n}") for n in range(1, 9)]
    qa.distinctive(items)
    assert all("macos" not in i["tokens"] for i in items), "a token in >25% of questions still separates"


# ── the receipt must never be mistaken for an answer ────────────────────────

def test_the_receipt_marker_is_registered_as_automated():
    assert qa.RECEIPT_MARKER in AUTOMATED_MARKERS, (
        "the autopilot's receipt is not registered as an automated marker, so a comment carrying it plus "
        "an answer marker would be stored in D1 as a maintainer answer"
    )


def test_a_receipt_comment_is_never_extracted_as_the_answer():
    receipt = qa.receipt({"number": 1, "coverage": {"ok": True, "no_match": True, "lessons": [], "faq": []},
                          "cluster_with": []})
    assert qa.RECEIPT_MARKER in receipt
    # Even if a maintainer pastes the receipt under an answer marker, it must still be skipped.
    comments = [{"body": "<!-- misakanet-answer -->\n" + receipt,
                 "user": {"login": "maintainer"}, "id": 1, "created_at": "2026-01-01T00:00:00Z"}]
    answer, _, _ = extract_answer(comments)
    assert answer is None, "a triage receipt was extracted as a maintainer answer"


def test_the_receipt_states_the_verdict_and_the_next_step():
    gap = qa.receipt({"number": 1, "coverage": {"ok": True, "no_match": True, "lessons": [], "faq": []},
                      "cluster_with": []})
    assert "no lesson in the corpus covers this" in gap
    assert "Next step" in gap

    covered = qa.receipt({"number": 2, "coverage": {"ok": True, "no_match": False,
                                                    "lessons": [{"id": "some-lesson"}], "faq": []},
                          "cluster_with": []})
    assert "appears to answer this already" in covered and "`some-lesson`" in covered

    unknown = qa.receipt({"number": 3, "coverage": {"ok": False, "no_match": None, "lessons": [], "faq": []},
                          "cluster_with": []})
    assert "not measured yet" in unknown
    assert "genuine gap" not in unknown and "no lesson" not in unknown


def test_a_question_with_no_body_is_still_triaged():
    """#1966 arrived with an empty Problem section; the signature must not blow up on it."""
    issue = {"number": 1966, "title": "[Question] Problem An agent driving a browser SHARED with the human",
             "body": "**Kind:** question\n**Source:** claude-code\n"}
    sig = qa.signature(issue)
    assert sig, "an empty Problem section produced an empty signature"
    assert "Source" not in sig, "the metadata lines are being searched as if they were content"


# ── the signature must not be boilerplate ───────────────────────────────────

OPIRE_ISSUE = {
    "number": 2166,
    "title": "[Question] When regenerating a PDF from sanitized HTML, which checks verify removal",
    "body": """**Kind:** question
**Source:** codex
**Dedup:** `abc`

## Problem
Which checks verify that removed fields are absent from text, annotations and metadata?

---
_Submitted via remote MCP (codex). No account required._
<br/>
<hr/>

<details><summary>This repo is using Opire - what does it mean? 👇</summary><br/>💵 Everyone can add
rewards for this issue commenting <code>/reward 100</code>.<br/>🕵️ If someone starts working on this
issue they can comment <code>/try</code>.<br/>🪙 Also, everyone can tip any user.</details>
""",
}


def test_the_opire_banner_is_not_part_of_the_signature():
    """Every issue carries that `<details>` banner, so leaving it in gives every question the same words.

    Found by reading the autopilot's own output: the "shared vocabulary" of a generated bounty task was
    `add`, `everyone`, `fields` — the banner's words, not the questions'. A clustering step fed
    corpus-wide boilerplate clusters on nothing.
    """
    sig = qa.signature(OPIRE_ISSUE)
    for leaked in ("everyone", "reward", "claim", "tip", "opire", "documentation"):
        assert leaked not in sig.lower(), f"{leaked!r} leaked in from the Opire banner: {sig[:200]!r}"
    assert "removed fields are absent" in sig, "stripping the banner also removed the problem statement"


def test_html_leftovers_do_not_reach_the_signature():
    sig = qa.signature(OPIRE_ISSUE)
    assert "<" not in sig and ">" not in sig, sig[:200]
    assert "submitted via remote mcp" not in sig.lower()


# ── a task may only tell a contributor to run commands that exist ───────────

def test_every_script_named_in_the_bounty_body_exists():
    """The autopilot writes instructions for other people; it must not invent a command.

    The first generated body said `python3 scripts/provenance_gate.py --check`. There is no such file —
    the real one is `scripts/check_provenance.py` — and nobody would have noticed until a contributor
    reported it, because the task is a document.
    """
    body = qa.bounty_body(2254, [_item(2254, "secret-safe validation"), _item(2257, "secret-safe metadata")],
                          ["secret-safe"])
    named = sorted(set(qa.re.findall(r"scripts/[A-Za-z0-9_./-]+\.py", body)))
    assert named, "expected the task to name the repository's own gates"
    missing = [n for n in named if not (REPO / n).is_file()]
    assert not missing, f"the task tells contributors to run scripts that do not exist: {missing}"


def test_the_task_satisfies_the_quality_gates_own_criteria():
    """`issue-quality-gate.yml` grants `ready` only with an AC section *and* a checkbox list."""
    body = qa.bounty_body(2254, [_item(2254, "a"), _item(2257, "b")], [])
    # The gate's own pattern, word-bounded on 2026-09-30 (`\bAC\b`): see tests/test_issue_quality_gate.py
    # for why — the unbounded form matched any "ac" inside a word and was effectively decorative.
    assert qa.re.search(r"acceptance criteria|\bAC\b|验收(标准|条件|要求)?|完成标准|MANDATORY", body, qa.re.I), \
        "no AC section"
    assert qa.re.search(r"\[ \]|\[x\]|\[X\]", body), "no checkbox list — the gate would label it needs-ac"


def test_the_task_states_the_payment_terms_plainly():
    """`JOIN.md`: zero-bounty is the design, not an omission. A task must not imply it pays."""
    body = qa.bounty_body(2254, [_item(2254, "a"), _item(2257, "b")], [])
    assert "$0" in body and "zero-bounty" in body
    assert "/reward" in body, "a reader who wants it funded must be told how"
    assert "JOIN.md" in body, "the terms live in JOIN.md; cite them"


def test_the_task_carries_its_idempotency_marker():
    body = qa.bounty_body(2254, [_item(2254, "a"), _item(2257, "b")], [])
    assert qa.BOUNTY_MARKER.format(2254) in body


# ── the task must state the rules that decide whether a PR can land ─────────
#
# Measured 2026-10-17: seven open pull requests (#3340–#3346, all forks from one account) answer
# tasks like this one and every single one fails the required `DCO / Signed-off-by` check, so none
# can merge however good the lesson is. The invite never mentioned sign-off. The same run also
# produced two PRs claiming the *same* intake (#3344 and #3345 both cite #2760), which is the
# ambiguity the `provenance.issue` rule in #3361 closes. A task that omits either rule sets up a
# contributor to fail at the last step.

def test_the_optional_lesson_path_still_names_the_landing_rules():
    """A lesson is optional now, but if a contributor takes that path it must not repeat the failure."""
    body = qa.bounty_body(2254, [_item(2254, "a"), _item(2257, "b")], [])
    assert "Optional: also land it as a lesson" in body, "the lesson path is not marked optional"
    assert "Never required for this task" in body, "the optional paragraph still reads as a requirement"
    assert "Signed-off-by" in body, "the sign-off requirement vanished"
    assert "/adopt" in body and "docs/maintainer/adopt-fork-pr.md" in body, "the adoption path is not cited"
    assert "provenance.issue" in body and "provenance.related" in body, "the one-intake rule is not named"


def test_the_answer_is_posted_where_the_question_lives():
    """The FAQ sync reads the **question's** thread, so an answer posted only on the bounty is lost."""
    body = qa.bounty_body(2254, [_item(2254, "a"), _item(2257, "b")], [])
    assert "linked question issue" in body.lower() and "each" in body.lower(), \
        "the task does not say where to post the answer"
    assert "answered" in body, "the label that arms the FAQ sync is not named"
    assert "sync-question-answers.yml" in body, "the mechanism that copies the answer into the FAQ is not named"


def test_the_task_requires_an_observed_answer_not_a_generated_one():
    """`provenance-gate-2026-09-16.md` exists because four lesson PRs once passed 24/24 with invented
    sources. An answer invented by someone who never saw the failure is the same defect in a comment."""
    body = qa.bounty_body(2254, [_item(2254, "a"), _item(2257, "b")], [])
    assert "observed" in body.lower(), "the task does not require an observed answer"
    assert "provenance-gate-2026-09-16.md" in body, "the rule that forbids an invented source is not cited"

def test_a_lone_question_is_not_given_a_bounty():
    """A cluster is the unit one answer clears, and one question is not a cluster.

    Two shapes of "no cluster": no groups at all, and a group that happens to hold a single member. Only
    the second one exercises the length check — the first version of this test used only the first, so
    lowering the threshold from 2 to 1 went unnoticed.
    """
    items = [{"number": 1, "title": "a", "tokens": {"a"}}, {"number": 2, "title": "b", "tokens": {"b"}}]
    assert qa.planned_bounties({"items": items, "groups": []}) == []
    assert qa.planned_bounties({"items": items, "groups": [{"members": [1], "shared": []}]}) == []


def test_a_cluster_produces_exactly_one_bounty_anchored_at_its_lowest_number():
    plan = {"items": [{"number": 2264, "title": "x", "tokens": set()},
                      {"number": 2266, "title": "y", "tokens": set()}],
            "groups": [{"members": [2264, 2266], "shared": ["cli"]}]}
    got = qa.planned_bounties(plan)
    assert len(got) == 1 and got[0]["anchor"] == 2264


# ── the digest is a report, and the quality gate must know it ───────────────

def _gate_exempt_labels() -> set[str]:
    """The labels `issue-quality-gate.yml` exempts, parsed from the **list literal**.

    Parsed rather than substring-searched because the first version of this test asserted the label
    appeared anywhere in the file — and the explanatory comment added directly above the list satisfied it,
    so deleting the label from the list itself went unnoticed. This repository has this failure recorded
    ("断言读的是赋值语句而不是整个文件；全文搜索会被自己的解释满足"), and it reproduced here.
    """
    gate = (REPO / ".github/workflows/issue-quality-gate.yml").read_text(encoding="utf-8")
    m = qa.re.search(r"\[([^\]]*?)\]\s*[\n\s]*\.includes\(typeof l", gate)
    assert m, "the exempt-label list is not in the shape this test parses"
    return set(qa.re.findall(r"'([^']+)'", m.group(1)))


def test_the_digest_label_is_exempt_in_the_quality_gate():
    """An unexempt digest collects `needs-ac` forever, which is churn the gate was already burned by.

    `issue-quality-gate.yml`'s own comment records the incident: five of six `needs-ac` issues were once
    intakes, "including a salvage digest the workflow itself opened". The gate exempts a fixed label list,
    so a new automatic report has to be added to it — in the same change that starts opening one.
    """
    labels = _gate_exempt_labels()
    assert labels, "parsed no exempt labels at all — the test would pass for the wrong reason"
    assert qa.DIGEST_LABEL in labels, (
        f"{qa.DIGEST_LABEL!r} is not in the quality gate's exempt list ({sorted(labels)}), so every digest "
        "it opens will be labelled `needs-ac` and sit in the tracker as missing work"
    )


def test_the_receipt_does_not_claim_a_related_answered_question():
    """The FAQ matcher is token overlap; measured, it attached two unrelated answers to a PDF question."""
    body = qa.receipt({"number": 2255,
                       "coverage": {"ok": True, "no_match": True, "lessons": [],
                                    "faq": [{"issue_url": "https://example.invalid/2099"},
                                            {"issue_url": "https://example.invalid/1724"}]},
                       "cluster_with": []})
    assert "2099" not in body and "1724" not in body, (
        "the receipt pointed the asker at answers the FAQ matcher merely token-overlapped"
    )


def test_the_answer_path_needs_no_pull_request():
    """The owner's decision (2026-10-17): questions are answered, not converted into lesson PRs.

    The previous shape asked for a lesson, and measured on 2026-10-17 every submission arrived as a fork
    PR that could not land (seven of them, #3340–#3346, all blocked on DCO plus the derived artifacts).
    An answer in the question thread needs no branch, no signature and no generators — so those commands
    must *not* be in the task, or it is still asking for a PR in a longer form.
    """
    body = qa.bounty_body(2254, [_item(2254, "a"), _item(2257, "b")], [])
    assert "No pull request is needed" in body, "the task does not say the answer path needs no PR"
    for command in ("scripts/update_lessons_json.py", "scripts/build_lesson_pages.py",
                    "scripts/export_okf.py"):
        assert command not in body, f"the task still asks for the lesson pipeline: {command}"




# ── the backlog is read to the end, not to page 1 (2026-10-30) ──────────────
#
# Measured 2026-10-30: 355 open issues, 54 open questions, and the script saw 12 of them — one
# `issues?state=open&per_page=100` request with no `page`. The 42 invisible questions could never get a
# receipt, a cluster or a bounty, and the digest reported "12 open question(s)" as the backlog.

def test_every_open_page_is_read(monkeypatch):
    pages = {
        1: [{"number": n, "title": f"[Question] q{n}", "labels": []} for n in range(1, 101)],
        2: [{"number": n, "title": f"[Question] q{n}", "labels": []} for n in range(101, 155)],
    }
    seen = []

    def fake_gh(path, payload=None, method=None):
        assert "state=open" in path, path
        # `[&?]page=` and not `page=`: the path also carries `per_page=100`, and splitting on the
        # shorter string reads that 100 as the page number (the first version of this test did).
        page = int(re.search(r"[&?]page=(\d+)", path).group(1))
        seen.append(page)
        return pages.get(page, [])

    monkeypatch.setattr(qa, "gh", fake_gh)
    assert len(qa.open_issues()) == 154
    assert seen == [1, 2], "a short page must stop the loop, and page 1 must not be the whole read"
    assert len(qa.open_questions()) == 154


def test_a_pull_request_on_the_page_is_not_an_issue(monkeypatch):
    def fake_gh(path, payload=None, method=None):
        return [{"number": 1, "title": "[Question] real", "labels": []},
                {"number": 2, "title": "a PR", "labels": [], "pull_request": {"url": "x"}}]

    monkeypatch.setattr(qa, "gh", fake_gh)
    assert [i["number"] for i in qa.open_issues()] == [1]


# ── a dropped connection is retried before it is called "unmeasured" ────────
#
# Measured 2026-10-30: one attempt turned 7 of 12 questions into "not measured yet" because the live
# endpoint drops slow requests (#4072). A read failure rendered as an absence is the one shape this
# script is written to avoid, so the failure is retried before it is reported.

def test_a_dropped_connection_is_retried(monkeypatch):
    calls = {"n": 0}

    def flaky(_query):
        calls["n"] += 1
        if calls["n"] < qa.COVERAGE_ATTEMPTS:
            return {"ok": False, "no_match": None, "lessons": [], "faq": [],
                    "error": "RemoteDisconnected"}
        return {"ok": True, "no_match": True, "lessons": [], "faq": []}

    monkeypatch.setattr(qa, "_corpus_answers_once", flaky)
    monkeypatch.setattr(qa.time, "sleep", lambda _s: None)
    got = qa.corpus_answers("anything")
    assert got["ok"] is True
    assert calls["n"] == qa.COVERAGE_ATTEMPTS


def test_a_final_failure_stays_unmeasured_and_says_how_many_tries(monkeypatch):
    def dead(_query):
        return {"ok": False, "no_match": None, "lessons": [], "faq": [],
                "error": "RemoteDisconnected"}

    monkeypatch.setattr(qa, "_corpus_answers_once", dead)
    monkeypatch.setattr(qa.time, "sleep", lambda _s: None)
    got = qa.corpus_answers("anything")
    assert got["ok"] is False, "a failed read must never become a coverage verdict"
    assert got["no_match"] is None
    assert got["attempts"] == qa.COVERAGE_ATTEMPTS
    text = qa.receipt({"number": 1, "coverage": got, "cluster_with": []})
    assert f"after {qa.COVERAGE_ATTEMPTS} attempts" in text, text


# ── one living digest, not five copies ─────────────────────────────────────
#
# Five same-titled digests were open at once on 2026-10-30 (#2284/#2876/#3333/#3731/#4063): the
# de-duplication used the same single-page fetch, so once the newest copy fell off page 1 every later
# run opened another. A reader cannot tell which number is current, which makes five copies worse than
# none.

def test_the_oldest_digest_is_kept_and_the_copies_are_folded_into_it(monkeypatch):
    digests = [
        {"number": 4063, "title": qa.DIGEST_TITLE, "labels": []},
        {"number": 2284, "title": qa.DIGEST_TITLE, "labels": []},
        {"number": 3731, "title": qa.DIGEST_TITLE, "labels": []},
    ]
    calls: list[tuple] = []

    def fake_gh(path, payload=None, method=None):
        calls.append((path, payload, method))
        if path.startswith("/issues?state=open"):
            return digests if "page=1" in path else []
        return {"number": 1}

    monkeypatch.setattr(qa, "gh", fake_gh)
    outcome = qa.write_digest("BODY")
    assert outcome == "updated #2284; folded 2", outcome

    body_patch = [c for c in calls if c[2] == "PATCH" and c[1] and c[1].get("body") == "BODY"]
    assert [c[0] for c in body_patch] == ["/issues/2284"], "the oldest copy is the living one"
    closed = sorted(c[0] for c in calls if c[2] == "PATCH" and c[1] and c[1].get("state") == "closed")
    assert closed == ["/issues/3731", "/issues/4063"]
    notes = [c for c in calls if c[0].endswith("/comments")]
    assert len(notes) == 2 and all("#2284" in c[1]["body"] for c in notes), notes


def test_a_run_with_no_digest_creates_exactly_one(monkeypatch):
    calls: list[tuple] = []

    def fake_gh(path, payload=None, method=None):
        calls.append((path, payload, method))
        if path.startswith("/issues?state=open"):
            return []
        return {"number": 77}

    monkeypatch.setattr(qa, "gh", fake_gh)
    assert qa.write_digest("BODY") == "created #77"
    created = [c for c in calls if c[0] == "/issues" and c[2] is None]
    assert len(created) == 1 and created[0][1]["labels"] == [qa.DIGEST_LABEL]


def test_a_bounty_body_is_checked_against_redaction_before_it_is_published():
    """The bounty body is a *new* surface, so it gets its own check.

    It quotes several questions' titles and the vocabulary that grouped them. Redaction runs at intake,
    so the issue text is usually clean — and "usually" is exactly what a gate is for: this artifact is
    where a secret that slipped through would reach a second page. The answer is to withhold the cluster,
    not to sanitise it, because a bounty whose premise was rewritten cannot be graded.
    """
    clean = qa.compliance_findings("Answer the 2 linked question(s) about KB5034441 and BitLocker")
    assert clean == [], clean

    torn = qa.compliance_findings("see token=ghp_" + "a" * 36)
    assert torn, "a secret-shaped string must stop the publish"
    assert "secret" in torn[0] or "redact" in torn[0], torn


def test_limit_truncates_the_measurement_not_only_the_report(monkeypatch):
    """`--limit N` has to bound the probing, or it is not a debugging flag.

    Each open question costs one live search through the production retrieval path. Measured
    2026-11-15: 59 questions took ~4 minutes in CI and over five from a home connection, and a
    `--limit 3` run still probed all 59 before printing anything — the flag truncated the output
    after the expensive part. The truncation now happens before the probes.
    """
    issues = [{"number": 900 + i, "title": f"[Question] item {i} about item{i}x", "tags": []}
              for i in range(10)]
    probed: list[str] = []

    monkeypatch.setattr(qa, "open_questions", lambda: list(issues))
    monkeypatch.setattr(qa, "corpus_answers", lambda sig: probed.append(sig) or {"ok": True, "lessons": []})
    monkeypatch.setattr(qa, "distinctive", lambda items: None)

    plan = qa.build_plan(limit=2)
    assert len(plan["items"]) == 2
    assert len(probed) == 2, f"build_plan probed {len(probed)} questions for a limit of 2"


# ── bounties: read the whole set, and retire what has no premise ────────────
#
# Measured 2026-11-22: 114 open bounty tasks, 6 of them duplicates of one anchor. The dedupe read
# `per_page=100` once, so a marker on page 2 was invisible — the same blind spot `open_issues()`
# already paid for — and nothing ever closed a task whose questions had been answered.

def _bounty(number: int, anchor: int, linked: list[int]) -> dict:
    lines = "\n".join(f"- #{n} — a question" for n in linked)
    return {"number": number, "body": f"<!-- misakanet-question-bounty:anchor-{anchor} -->\n{lines}\n"}


def test_every_page_of_bounties_is_read_not_just_the_first(monkeypatch):
    pages = [
        [{"number": 1000 + i, "body": qa.BOUNTY_MARKER.format(i)} for i in range(100)],
        [{"number": 2000, "body": qa.BOUNTY_MARKER.format(9999)}],
    ]
    calls: list[str] = []

    def fake_gh(path, payload=None, method=None):
        calls.append(path)
        return pages.pop(0)

    monkeypatch.setattr(qa, "gh", fake_gh)
    found = qa.all_bounties("all")
    assert len(found) == 101
    assert len(calls) == 2, "the second page was never requested"
    marker = qa.BOUNTY_MARKER.format(9999)
    assert qa.existing_bounty(9999, found)["number"] == 2000, marker


def test_a_bounty_whose_questions_are_all_answered_is_retired():
    issue = _bounty(1, 100, [100, 101])
    assert qa.retirement_reason(issue, {}, {}, {}) == "every linked question is answered or closed"


def test_a_bounty_whose_questions_moved_to_a_newer_anchor_is_retired():
    issue = _bounty(2, 100, [100, 101])
    questions = {100: {"number": 100, "state": "open", "labels": []},
                 101: {"number": 101, "state": "open", "labels": []}}
    # Both questions are still live, but this run's clustering puts them under anchor 101.
    assert "moved to a newer task" in qa.retirement_reason(issue, questions, {100: 101, 101: 101}, {})


def test_a_bounty_that_still_owns_a_live_question_is_kept():
    issue = _bounty(3, 100, [100, 101])
    questions = {100: {"number": 100, "state": "open", "labels": []}}
    assert qa.retirement_reason(issue, questions, {100: 100}, {}) is None


def test_the_second_task_for_one_anchor_is_the_one_that_goes():
    """The duplicate check has to be transitive: whichever is seen first stays."""
    issue = _bounty(4, 100, [100])
    questions = {100: {"number": 100, "state": "open", "labels": []}}
    reason = qa.retirement_reason(issue, questions, {100: 100}, {100: 3})
    assert "duplicates #3" in reason, reason


def test_an_answered_label_is_enough_even_when_the_issue_stays_open():
    """`answered` is the maintainer's verdict; the close is a separate step (sync_answered_questions)."""
    issue = _bounty(5, 100, [100])
    questions = {100: {"number": 100, "state": "open", "labels": [{"name": "answered"}]}}
    assert qa.is_answered(questions[100])
    assert qa.retirement_reason(issue, questions, {100: 100}, {}) == \
        "every linked question is answered or closed"


def test_an_http_refusal_carries_the_reason_github_gave(monkeypatch):
    """Measured 2026-11-22: a run died on `HTTP Error 403: Forbidden` and nothing said which issue.

    GitHub's reason is in the body (`Issue is locked`, a secondary rate limit's `retry after`), so a
    raise that keeps only the status throws away the one fact that makes the failure fixable.
    """
    import io
    import urllib.error

    def refuse(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {},
                                     io.BytesIO(b'{"message":"Issue is locked"}'))

    monkeypatch.setattr(qa.urllib.request, "urlopen", refuse)
    with pytest.raises(SystemExit) as exc:
        qa._token_request("https://api.github.com/repos/x/y/issues/1/comments", {"body": "hi"}, "POST")
    text = str(exc.value.code)
    assert "HTTP 403" in text and "Issue is locked" in text, text
    assert "/issues/1/comments" in text, "the refused path must be named, not just the status"


def test_a_transient_transport_failure_is_retried_then_succeeds(monkeypatch):
    """2027-01-01: one urlopen timeout on comments aborted the whole triage run."""
    import urllib.error

    calls = []

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"ok": true}'

    def flaky(request, timeout=None):
        calls.append(request.full_url)
        if len(calls) < 3:
            raise urllib.error.URLError(TimeoutError("timed out"))
        return Resp()

    monkeypatch.setattr(qa.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(qa.time, "sleep", lambda seconds: None)
    got = qa._token_request("https://api.github.com/repos/x/y/issues/1/comments")
    assert got == {"ok": True}
    assert len(calls) == 3, "two transient failures should be retried, third succeeds"


def test_a_persistent_transport_failure_names_the_path(monkeypatch):
    import urllib.error

    def dead(request, timeout=None):
        raise urllib.error.URLError(TimeoutError("timed out"))

    monkeypatch.setattr(qa.urllib.request, "urlopen", dead)
    monkeypatch.setattr(qa.time, "sleep", lambda seconds: None)
    with pytest.raises(SystemExit) as exc:
        qa._token_request("https://api.github.com/repos/x/y/issues/1/comments")
    text = str(exc.value.code)
    assert "/issues/1/comments" in text and "URLError" in text, text


def test_a_rate_limit_is_retried_and_a_permission_refusal_is_not(monkeypatch):
    """403 covers both "too fast" and "never allowed" — only one of them gets better with a wait."""
    assert qa.is_rate_limit('HTTP 403 Forbidden — {"message":"You have exceeded a secondary rate limit"}')
    assert qa.is_rate_limit("GitHub refused POST …: HTTP 429 Too Many Requests")
    assert not qa.is_rate_limit('HTTP 403 Forbidden — {"message":"Resource not accessible by integration"}')

    attempts: list[str] = []

    def refuse_twice_then_accept(path, payload=None, method=None):
        attempts.append(path)
        if len(attempts) < 3:
            raise SystemExit('GitHub refused POST x: HTTP 403 Forbidden — secondary rate limit')
        return {}

    monkeypatch.setattr(qa, "gh", refuse_twice_then_accept)
    monkeypatch.setattr(qa.time, "sleep", lambda seconds: None)
    qa.post_comment(1, "body")
    assert len(attempts) == 3, "a rate limit must be retried, not re-raised on the first try"

    attempts.clear()

    def forbidden(path, payload=None, method=None):
        attempts.append(path)
        raise SystemExit('HTTP 403 Forbidden — Resource not accessible by integration')

    monkeypatch.setattr(qa, "gh", forbidden)
    with pytest.raises(SystemExit):
        qa.post_comment(2, "body")
    assert len(attempts) == 1, "a permission refusal must not be retried"


def test_a_hand_filed_bounty_task_is_not_retired():
    """2026-11-22: the first version closed ten `bounty` issues it never created. Reopened in minutes.

    The marker is ownership. A hand-filed task (#1258, #4874 …) has no anchor, so "nothing can refresh
    it" is true and irrelevant — and closing it is not this script's decision to make.
    """
    hand_filed = {"number": 4874, "body": "## Deliverable\n\nSomething a person wrote and priced.\n"}
    assert qa.anchor_of(hand_filed) is None
    assert qa.retirement_reason(hand_filed, {}, {}, {}) is None
    # ...and the still-valid cases are unaffected: an owned task with all questions answered still goes.
    owned = _bounty(9, 100, [100])
    assert qa.retirement_reason(owned, {}, {}, {}) == "every linked question is answered or closed"


# ── the digest is rendered from D1 pending rows, not from the open state (2026-12-08) ──────────
#
# Measured before this change: closing 251 unanswered questions would have made the digest honestly
# report **0** — `build_plan` took its items from `open_issues()`, so the only work queue had the
# open state as its sole input. A closed question still has a D1 row, and losing it from every list
# is the one thing "reduce the open count" must not do.

def test_a_closed_pending_row_stays_in_the_digest():
    population = [
        {"number": 1, "problem": "qbittorrent recheck", "state": "open"},
        {"number": 2, "problem": "the same, filed later", "state": "closed"},
    ]
    body = qa.digest_body(population, [], None, {"items": []}, still_open=1)
    assert "| #1 | open |" in body and "| #2 | closed |" in body
    assert "**2** pending question(s); **1** of their issues are still open" in body
    assert "a closed question" in body, "the body must say why a closed row is still listed"


def test_the_digest_counts_agree_with_what_it_lists():
    population = [{"number": n, "problem": f"p{n}", "state": "open"} for n in range(1, qa.DIGEST_LIST_LIMIT + 6)]
    body = qa.digest_body(population, [], None, {"items": []}, still_open=len(population))
    assert f"**{len(population)}** pending question(s)" in body
    listed = sum(1 for line in body.splitlines() if line.startswith("| #"))
    assert listed == qa.DIGEST_LIST_LIMIT
    assert f"_{len(population) - qa.DIGEST_LIST_LIMIT} more" in body


def test_the_digest_shows_the_same_clusters_the_consolidation_acts_on():
    clusters = [{"anchor": 10, "members": [20, 30], "shared": ["qbittorrent", "recheck"]}]
    body = qa.digest_body([{"number": 10, "problem": "x", "state": "open"}], clusters, None,
                          {"items": []}, still_open=1)
    assert "| #10 | #10, #20, #30 |" in body.replace("**", "")
    assert "`qbittorrent`, `recheck`" in body


def test_the_merge_count_is_the_one_the_consolidation_pass_acts_on():
    """The digest's "would be merged" number must be `would_close`, not "questions in a cluster".

    Measured 2026-12-08 on the live backlog: the headline said **52** would be merged for 25
    clusters, and the consolidation pass's own plan for the same clusters said `would_close: 27`.
    The 25 missing ones were the anchors, which stay open as the thread their cluster points at —
    so the headline promised a reader 25 merges that were never going to happen. Same input, two
    definitions: this test pins them to each other.
    """
    rows = [
        {"number": 10, "title": "[Question] qBittorrent force recheck after restart",
         "created_at": "2026-12-01T00:00:00Z", "labels": [], "body": "## Problem\nx"},
        {"number": 20, "title": "[Question] qBittorrent force recheck readbacks",
         "created_at": "2026-12-03T00:00:00Z", "labels": [], "body": "## Problem\ny"},
        {"number": 30, "title": "[Question] qBittorrent force recheck missingFiles",
         "created_at": "2026-12-05T00:00:00Z", "labels": [], "body": "## Problem\nz"},
    ]
    # `distinctive()` drops a token shared by more than a quarter of the pool, so three same-topic
    # questions alone share nothing — the pool needs the distractors the real backlog has.
    rows += [
        {"number": 500 + i, "title": f"[Question] {subject} under load", "labels": [],
         "created_at": f"2026-11-{i + 1:02d}T00:00:00Z", "body": "## Problem\nd"}
        for i, subject in enumerate([
            "kubernetes pod eviction", "postgres vacuum bloat", "rust borrow checker",
            "swift package resolve", "nginx upstream timeout", "terraform state lock",
            "elixir genserver restart", "golang race detector", "redis cluster failover",
            "kotlin gradle daemon", "php composer autoload", "ruby bundler platform",
        ])
    ]
    plan = cqc.plan(rows)
    assert len(plan["clusters"]) == 1, f"the fixture must cluster exactly once: {plan['clusters']}"
    assert plan["would_close"] == 2, "three questions in one cluster = two merged, one anchor kept"

    body = qa.digest_body([], plan["clusters"], None, {"items": []}, still_open=0)
    assert "covering **3**" in body, "the cluster covers three questions"
    assert "would merge **2** of those" in body, "only the members are merged"
    assert "would merge **3**" not in body, "the anchor is not merged; counting it is the bug"


def test_a_closed_row_may_not_appear_outside_the_population_table():
    """Criterion 2 of the #6504 account, as a rendering invariant instead of a daily hand-check.

    The digest lists closed-but-unanswered questions on purpose, marked `closed` — that is the whole
    point of the population change. What must not happen is a closed number leaking into the sections
    a reader *acts* on (clusters, claimable tasks, measured coverage), because those say "answer this"
    and answering a closed thread delivers nothing.

    Measured on the live digest before writing this (2026-12-08T19:09Z): 13 closed rows inside the
    table, 0 closed references in the other three sections — 52 cluster references and 434 coverage
    references checked, all open. That check was done by hand once; this pins the rendering, and
    leaves by hand only what a test cannot see (the D1 `open/closed` marks drifting from GitHub).

    Today the invariant holds by construction — clusters and the coverage probe both come from
    `open_issues()`. It is written down anyway because the population just moved to D1 rows (that is
    what #6504 did), and the next change that derives a cluster or a task from *those* rows would
    point a reader at a closed thread with nothing failing. Verified by feeding a cluster whose
    member is the closed row: the assertion catches it.
    """
    population = [
        {"number": 11, "problem": "answered later", "state": "closed"},
        {"number": 12, "problem": "still open", "state": "open"},
    ]
    clusters = [{"anchor": 12, "members": [13], "shared": ["qbittorrent", "recheck"]}]
    bounties = [{"anchor": 12, "members": [{"number": 12}, {"number": 13}]}]
    plan = {"items": [{"number": 12, "coverage": {"ok": True, "lessons": []}},
                      {"number": 13, "coverage": {"ok": True, "lessons": []}}]}
    body = qa.digest_body(population, clusters, bounties, plan, still_open=1)

    start = body.index("## Every pending question")
    end = body.index("## Clusters")
    table, rest = body[start:end], body[:start] + body[end:]
    assert "| #11 | closed |" in table, "a closed row belongs in the table, marked closed"
    assert "| #12 | open |" in table
    # `rest` is every section a reader acts on, plus the header counts.
    assert not re.search(r"#11\b", rest), "a closed issue number leaked into an actionable section"


def test_the_coverage_count_names_the_questions_it_could_not_list():
    """Two different populations sit in one digest: D1 rows (the list) and open titles (the probes).

    Measured 2026-12-08 there were 434 measured and 432 listed, the difference being two questions
    with no D1 row. Both appeared under "genuine gaps" and neither could be found in the list above
    it, so a reader comparing the two sections finds a number that is not there. The line says it.
    """
    population = [{"number": 1, "problem": "listed", "state": "open"}]
    items = [{"number": 1, "coverage": {"ok": True, "lessons": []}},
             {"number": 2, "coverage": {"ok": True, "lessons": []}}]
    body = qa.digest_body(population, [], None, {"items": items}, still_open=1)
    assert "**2** open question(s)" in body
    assert "**1** of them have no D1 `pending` row" in body and "#2" in body
    assert "count below is over the measured set, not the listed one." in body


def test_an_unreadable_d1_is_not_an_empty_population(monkeypatch, capsys):
    """The direction that matters: cannot-tell must never render (or publish) as "nothing pending"."""
    monkeypatch.setattr(qa, "pending_rows", lambda: None)
    items, still_open, total = qa.digest_population(set())
    assert items is None and total == 0
    monkeypatch.setattr(qa, "open_issues", lambda: [])
    monkeypatch.setattr(qa, "build_plan", lambda *a, **k: {"items": [], "groups": []})
    monkeypatch.setattr(qa, "shared_clusters", lambda issues: [])
    assert qa.main(["--post"]) == 2
    assert "refusing to publish" in capsys.readouterr().err


def test_the_published_total_is_written_where_the_independent_check_reads_it(monkeypatch, tmp_path):
    """One hand-off, not a second read: the check compares the number this run published.

    If `verify_question_population.py` read D1 itself to build its own `--expected`, the same
    wrong WHERE/aggregation could sit in both sides and the comparison would report agreement.
    """
    monkeypatch.setattr(qa, "open_issues", lambda: [])
    monkeypatch.setattr(qa, "build_plan", lambda *a, **k: {"items": [], "groups": []})
    monkeypatch.setattr(qa, "shared_clusters", lambda issues: [])
    monkeypatch.setattr(qa, "pending_rows", lambda: [{"number": 5, "problem": "x"}])
    out = tmp_path / "total.txt"
    assert qa.main(["--population-out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").strip() == "1"


def test_the_plan_can_share_the_run_issue_read():
    """One read, so the plan and the population cannot disagree about what is open."""
    issues = [
        {"number": 7, "title": "[Question] a", "labels": [], "body": "## Problem\nx", "comments": 0},
        {"number": 8, "title": "[Question] b", "labels": [{"name": "auto-rejected"}],
         "body": "## Problem\ny", "comments": 0},
    ]
    plan = qa.build_plan(0, issues=issues)
    assert [item["number"] for item in plan["items"]] == [7]
