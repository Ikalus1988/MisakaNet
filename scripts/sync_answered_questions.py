#!/usr/bin/env python3
"""Sync answered/pending question intakes into the D1 ``questions`` table.

PRD ⑤ §9 (pull-based answer delivery): the worker records ``pending`` rows
for new question intakes; this script closes the loop from GitHub:

- open ``kind=question`` issues  -> ensure a ``pending`` row exists
- closed issues carrying the ``answered`` label -> extract the maintainer's
  answer comment and upsert a ``status='answered'`` row (issue_number unique)

The dedup_hash mirrors the worker's FNV-1a ``hashString(dedupSource)`` where
``dedupSource = f"{kind}:{problem}:"`` — the error excerpt is deliberately
excluded, so a later same-question re-submission with a different excerpt still
finds the row and returns the answer.

Usage:
    python3 scripts/sync_answered_questions.py            # full sync
    python3 scripts/sync_answered_questions.py --issue 1362 --execute
    python3 scripts/sync_answered_questions.py --dry-run
    python3 scripts/sync_answered_questions.py --sync-closed          # D1 terminal-state cleanup
    python3 scripts/sync_answered_questions.py --sync-closed --dry-run

Auth:
    GH_TOKEN / GITHUB_TOKEN (read issues+comments)
    CLOUDFLARE_API_TOKEN + account/db from scripts.intake_pipeline
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = "Ikalus1988/MisakaNet"
API = f"https://api.github.com/repos/{REPO}"

ANSWER_MARKERS = ("<!-- misakanet-answer -->", "## ✅ Answered", "## [ANSWER]")
AUTOMATED_MARKERS = ("<!-- misakanet-intake-triage -->", "<!-- misakanet-intake-question -->",
                     "<!-- misakanet-question-clarification -->", "<!-- misakanet-question-reclassification -->",
                     "<!-- misakanet-smoke-test -->", "<!-- misakanet-duplicate -->",
                     # The autopilot's triage receipt (scripts/question_autopilot.py). It is *not* an
                     # answer — it states the measured coverage and asks for the missing pieces — and
                     # `extract_answer`'s rule is "has an answer marker AND no automated marker", so
                     # registering it here is what keeps a receipt out of the FAQ.
                     "<!-- misakanet-question-autopilot -->",
                     # A closing receipt (`scripts/close_settled_intakes.py`). Measured 2026-12-06:
                     # closing an answered question with a comment made that comment the *last* long
                     # non-bot one, so `extract_answer`'s fallback stored the receipt as the answer and
                     # the reporter's `me_inbox` served it back as the maintainer's reply. A receipt
                     # describing the closure is never the answer to the question.
                     "<!-- close-settled-intakes -->",
                     "## MCP Intake Triage", "## [QUESTION]", "## [REJECTED]")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path ...
    from console_utf8 import force_utf8_streams
except ImportError:  # ... `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams  # type: ignore[no-redef]


def fnv1a_hex(s: str) -> str:
    """Mirror workers/register-proxy-sw.js hashString (FNV-1a 32-bit, hex8).

    The loop walks **UTF-16 code units**, not code points, because that is what `hashString` does:
    `str.charCodeAt(i)` returns one 16-bit unit of the JS string. Python's `for ch in s` yields code
    points, so an astral character (anything above U+FFFF — an emoji, a CJK extension ideograph) is
    one step in Python and two in JS, and the two implementations silently produce different hashes.

    That is not hypothetical: `👇` (U+1F447) appears in the problem text of five real question
    intakes (#2818, #2833, #2834, #2844, and #2981), and for each of them the D1 row ended up with a
    `dedup_hash` the worker could never compute — so the reporter re-submitting their own words got
    "duplicate" instead of the maintainer's answer (#2983).
    """
    h = 0x811C9DC5
    units = str(s).encode("utf-16-le")
    for offset in range(0, len(units), 2):
        # Little-endian byte pair -> the same 16-bit value `charCodeAt` would return.
        unit = units[offset] | (units[offset + 1] << 8)
        h ^= unit
        h = (h * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def _token() -> str:
    for env in ("GH_TOKEN", "GITHUB_TOKEN"):
        t = os.environ.get(env, "").strip()
        if t:
            return t
    cred = Path.home() / ".git-credentials"
    if cred.exists():
        m = re.match(r"https://[^:]+:([^@]+)@", cred.read_text(errors="replace", encoding="utf-8").strip())
        if m:
            return m.group(1)
    return ""


def gh_api(path: str, retries: int = 4) -> dict | list:
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(API + path, headers={
            "Authorization": f"Bearer {_token()}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "misakanet-question-sync",
        })
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 404 and "/search/" not in path:
                return []
            last = e
        except Exception as e:
            last = e
        time.sleep(2 * (attempt + 1))
    raise last


def parse_kind_and_problem(body: str) -> tuple[str, str, str]:
    """Return (kind, problem, error) as the worker would have stored them."""
    kind = ""
    m = re.search(r"\*\*Kind:\*\*\s*([^\n]+)", body, re.I)
    if m:
        kind = m.group(1).strip().lower()
    def section(name: str) -> str:
        m = re.search(rf"##\s+{name}\s*\n(.*?)(?=\n##|\n---|\Z)", body, re.S)
        return m.group(1).strip() if m else ""
    problem = section("Problem")
    error = section("Error")
    if not problem:
        cleaned = re.sub(r"<details>[\s\S]*?</details>", " ", body)
        cleaned = re.sub(r"^\*\*(Kind|Source|Dedup):\*\*.*$", "", cleaned, flags=re.M)
        problem = "\n".join(l for l in cleaned.splitlines() if l.strip())
    # No length cap here. This function's job is to reproduce the text the worker hashed, and the
    # worker hashed the whole thing (`String(safeProblem).trim()`). A `problem[:2000]` used to sit
    # on this return, which made every intake with a problem longer than 2,000 characters store a
    # hash that no re-submission could ever match — the answer existed in D1 and was unreachable.
    # `questions.problem` is a SQLite `TEXT` column with no length limit, so nothing downstream
    # wanted the cap either (#2983).
    return kind, problem, error


# (issue number, the kind the body actually declares) for issues carrying the `question` label
# whose body says otherwise. Reported by the sweep so the disagreement is visible without
# having to close an issue and notice a red workflow (#3012).
MISMATCHES: list[tuple[int | None, str]] = []

# ── The weekly digest (#6390 stage 3: answers, not just questions) ──────────────────────────
#
# A question filed on its week's `Questions — YYYY-Www` issue is **one comment**, and the answer to it
# is **another comment carrying `<!-- answer-for: <dedup8> -->`**. Neither comment is an issue, so the
# per-issue path above cannot see either of them, and this second pass is what closes the loop the
# stage-2 worker opened.
#
# Two rules decide what an answer is, and both exist because of an observed failure:
#
# 1. **The marker, not the position.** A reply under a question without the marker is *not* an answer
#    to anything. Position-based pairing is the #6383 shape: a closing receipt was the last long
#    non-bot comment in the thread, `extract_answer`'s fallback took it, and the reporter's `me_inbox`
#    served the receipt back as the maintainer's reply.
# 2. **A human, not a body that looks like one.** `author_association` in OWNER/MEMBER/COLLABORATOR
#    and a login that is not `…[bot]`. The autopilot, the triage receipt and the closure receipt all
#    write into these threads, and none of them is an answer.
DIGEST_LABEL = "question-digest"
# Anchored: a maintainer's reply that *quotes* the digest (the whole body of a question, marker and
# all) must not register as a new question under a new id.
DIGEST_QUESTION_RE = re.compile(r"^\s*<!--\s*question:\s*([0-9a-f]{8})\s*-->", re.I)
# Not anchored: the hint tells a maintainer to put the marker on the first line, but the contract is
# "the body carries it". A marker that drifted below a salutation still names its question.
DIGEST_ANSWER_RE = re.compile(r"<!--\s*answer-for:\s*([0-9a-f]{8})\s*-->", re.I)
HUMAN_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}
# Both caps are *reported*, never applied silently — the same honesty the per-issue readers owe their
# callers (see `fetch_question_issues`, which stops at 10 pages per state).
DIGEST_PAGE_CAP = 10      # 1000 digest issues (one per ISO week: ~19 years)
DIGEST_THREAD_PAGE_CAP = 10   # 1000 comments in one week's thread
MAX_STORED_ANSWER = 20000    # the per-issue path's cap, so both halves of the FAQ are bounded alike


def fetch_question_issues(closed: bool) -> list[dict]:
    """Issues with the 'question' label whose body Kind == question."""
    results: list[dict] = []
    page = 1
    while page <= 10:
        state = "closed" if closed else "open"
        d = gh_api(f"/issues?state={state}&labels=question&per_page=100&page={page}")
        if not isinstance(d, list) or not d:
            break
        for issue in d:
            if "pull_request" in issue:
                continue
            kind, _, _ = parse_kind_and_problem(issue.get("body") or "")
            if kind == "question":
                results.append(issue)
            else:
                # The label says question, the body says something else, and until now the two
                # paths disagreed about what that means: this one skipped it in silence while
                # `--issue` returned 1 and turned the closing workflow red (#3012). Neither wrote
                # a row — which is the safe outcome — but the silence is what made it invisible.
                # Collect them and say so; do not guess which source is right.
                MISMATCHES.append((issue.get("number"), kind))
        if len(d) < 100:
            break
        page += 1
    return results


def fetch_issue_comments(issue_number: int) -> list[dict]:
    out: list[dict] = []
    page = 1
    while page <= 5:
        d = gh_api(f"/issues/{issue_number}/comments?per_page=100&page={page}")
        if not isinstance(d, list) or not d:
            break
        out.extend(d)
        if len(d) < 100:
            break
        page += 1
    return out


def fetch_comments_paged(issue_number: int, page_cap: int = DIGEST_THREAD_PAGE_CAP
                         ) -> tuple[list[dict], bool]:
    """All comments of one thread, and whether the page cap cut it short.

    `True` means "there are more and this reader did not see them", which the caller reports. A
    digest thread is the one thread that accumulates, so "100 comments, we stopped" with no word said
    would look exactly like "that week had no more answers".
    """
    out: list[dict] = []
    page = 1
    while page <= page_cap:
        d = gh_api(f"/issues/{issue_number}/comments?per_page=100&page={page}")
        if not isinstance(d, list) or not d:
            return out, False
        out.extend(d)
        if len(d) < 100:
            return out, False
        page += 1
    return out, True


def fetch_digest_issues(state: str = "all", page_cap: int = DIGEST_PAGE_CAP
                        ) -> tuple[list[dict], bool]:
    """Issues carrying `question-digest` in every state, plus "the cap cut this short".

    `state=all` on purpose: the worker closes each week's digest when the next one opens, and answers
    keep arriving on closed weeks (the closure comment says so). Reading only open issues would drop
    every answer given after the week rolled over.
    """
    results: list[dict] = []
    page = 1
    while page <= page_cap:
        d = gh_api(f"/issues?state={state}&labels={DIGEST_LABEL}&per_page=100&page={page}")
        if not isinstance(d, list) or not d:
            return results, False
        for issue in d:
            if "pull_request" in issue:
                continue
            results.append(issue)
        if len(d) < 100:
            return results, False
        page += 1
    return results, True


def is_human_comment(comment: dict) -> bool:
    """A person with write access, as opposed to the automation that also writes in these threads."""
    login = str((comment.get("user") or {}).get("login") or "")
    if login.endswith("[bot]"):
        return False
    return str(comment.get("author_association") or "").upper() in HUMAN_ASSOCIATIONS


def strip_answer_marker(body: str, marker: str) -> str:
    """The answer text: the body with the routing marker removed.

    The marker is a signal *to this script*, not content — `questions.answer` is served verbatim to
    agents as an FAQ entry, and the `<!-- misakanet-answer -->` incident (2026-09-25) is what happens
    when a routing comment is stored as the first line of someone's answer.
    """
    kept = [line for line in (body or "").splitlines() if line.strip() != marker.strip()]
    return "\n".join(kept).replace(marker, "").strip()


def pair_digest_answers(comments: list[dict]) -> dict:
    """Pair answers to questions in one digest thread. Pure data: no D1, no network.

    Returns:
      ``questions``      dedup8 -> {comment_id, problem, issue_url, created_at} (a real question
                         comment: body *starts* with `<!-- question:<dedup8> -->`)
      ``answers``        dedup8 -> {text, comment_id, created_at} (last human answer wins, newest by
                         ``created_at``; ties broken by comment id so a re-run pairs the same one)
      ``orphans``        answer markers naming a dedup8 that no question comment in the thread carries
      ``ambiguous``      answer markers naming two different questions in one body (stored nowhere)
      ``ignored``        markers whose author is not a human (``[{dedup8, login, association}]``)
      ``unmarked_human`` human replies in the thread carrying no marker at all — counted, never used
    """
    questions: dict[str, dict] = {}
    for comment in comments:
        body = comment.get("body") or ""
        m = DIGEST_QUESTION_RE.match(body)
        if not m:
            continue
        dedup8 = m.group(1).lower()
        _, problem, _ = parse_kind_and_problem(body)
        question = {
            "comment_id": comment.get("id"),
            "problem": problem,
            "issue_url": comment.get("html_url") or "",
            "created_at": comment.get("created_at") or "",
        }
        # The earliest comment wins: a later *quote* of the same question must not overwrite the
        # comment id the row needs — that id is the permalink the reporter was handed.
        if dedup8 not in questions or (question["created_at"] and
                                       question["created_at"] < questions[dedup8]["created_at"]):
            questions[dedup8] = question

    answers: dict[str, dict] = {}
    orphans: list[str] = []
    ambiguous: list[str] = []
    ignored: list[dict] = []
    unmarked_human = 0
    for comment in comments:
        body = comment.get("body") or ""
        markers = DIGEST_ANSWER_RE.findall(body)
        if not markers:
            continue
        if DIGEST_QUESTION_RE.match(body):
            # A question comment can carry an `answer-for` only by being quoted; it is not an answer.
            continue
        if not is_human_comment(comment):
            ignored.append({
                "dedup8": markers[0].lower(),
                "login": str((comment.get("user") or {}).get("login") or ""),
                "association": str(comment.get("author_association") or ""),
            })
            continue
        if any(a in body for a in AUTOMATED_MARKERS):
            # The receipt shape (#6383): automation that happens to have write access is still not an
            # answer, marker or not. Reported through the same `ignored` list so it stays visible.
            ignored.append({
                "dedup8": markers[0].lower(),
                "login": str((comment.get("user") or {}).get("login") or ""),
                "association": str(comment.get("author_association") or ""),
            })
            continue
        named = sorted({m.lower() for m in markers})
        if len(named) > 1:
            ambiguous.append(",".join(named))
            continue
        dedup8 = named[0]
        marker = DIGEST_ANSWER_RE.search(body).group(0)
        text = strip_answer_marker(body, marker)
        if not text:
            continue
        if dedup8 not in questions:
            orphans.append(dedup8)
            continue
        candidate = {
            "text": text[:MAX_STORED_ANSWER],
            "comment_id": comment.get("id"),
            "created_at": comment.get("created_at") or "",
        }
        current = answers.get(dedup8)
        if current is None or _newer(candidate, current):
            answers[dedup8] = candidate

    for comment in comments:
        body = comment.get("body") or ""
        if is_human_comment(comment) and not DIGEST_ANSWER_RE.search(body) \
                and not DIGEST_QUESTION_RE.match(body):
            unmarked_human += 1

    return {
        "questions": questions,
        "answers": answers,
        "orphans": orphans,
        "ambiguous": ambiguous,
        "ignored": ignored,
        "unmarked_human": unmarked_human,
    }


def _newer(candidate: dict, current: dict) -> bool:
    """Is `candidate` the later comment? Timestamp first, comment id as the tie-break."""
    c_at, k_at = str(candidate.get("created_at") or ""), str(current.get("created_at") or "")
    if c_at != k_at:
        return c_at > k_at
    try:
        return int(candidate.get("comment_id") or 0) > int(current.get("comment_id") or 0)
    except (TypeError, ValueError):
        return False


def _strip_routing_markers(body: str) -> str:
    """Remove the **invisible** markers from a stored answer.

    `ANSWER_MARKERS` mixes two different things and only one of them should be removed:

    * `<!-- misakanet-answer -->` is a signal *to this script* — an HTML comment nobody reads in the
      issue. It is not content.
    * `## ✅ Answered` and `## [ANSWER]` are headings a maintainer deliberately wrote. They are content,
      and stripping them would be editing the answer.

    Stored answers are served verbatim to agents: `misakanet_search` returns them as `type=faq`, and the
    re-submission pull path returns them as `answer`. Measured 2026-09-25 on issue #2099 — the first
    answer written with the HTML-comment marker — the stored text began with `<!-- misakanet-answer -->`,
    so every agent retrieving it got an HTML comment as the first line of the FAQ entry. The earlier
    answers used the `## ✅ Answered` heading and were unaffected, which is why nobody noticed.
    """
    for marker in ANSWER_MARKERS:
        if marker.startswith("<!--"):
            body = body.replace(marker, "")
    return body.strip()


def extract_answer(comments: list[dict]) -> tuple[str | None, str | None, int | None]:
    """Find the maintainer answer comment. Returns (answer, created_at, comment_id).

    The body returned here is what gets **stored and later served**, so the routing markers are stripped
    at this point rather than at a display site — the D1 row is the only copy that exists.
    """
    for c in comments:
        body = c.get("body") or ""
        if any(m in body for m in ANSWER_MARKERS) and not any(a in body for a in AUTOMATED_MARKERS):
            return _strip_routing_markers(body), c.get("created_at"), c.get("id")
    # Fallback: last non-automated, non-bot comment.
    for c in reversed(comments):
        body = c.get("body") or ""
        user = (c.get("user") or {}).get("login") or ""
        if user.endswith("[bot]"):
            continue
        if any(a in body for a in AUTOMATED_MARKERS):
            continue
        if len(body) > 100:
            return _strip_routing_markers(body), c.get("created_at"), c.get("id")
    return None, None, None


def d1_query(sql: str, params: list | None = None) -> dict:
    """Run a query against the misakanet-db D1 (same helper as intake_pipeline)."""
    from scripts.intake_pipeline import _d1_query  # local import
    return _d1_query(sql, params)


def _d1_rows(res) -> list[dict]:
    """The `results` list of a one-statement D1 answer, or `[]`. One parser for **both** transports.

    Two envelopes reach this function and they are not the same shape:

    * **token path** (`intake_pipeline._d1_query` with `CLOUDFLARE_API_TOKEN`) returns the Cloudflare
      REST envelope: ``{"result": [{"results": [...], "meta": {...}}], "success": true}``.
    * **mcporter OAuth path** returns ``r.result`` — the *inner* array — so the identical answer
      arrives as a bare list: ``[{"results": [...], "meta": {...}}]``.

    Reading only ``res["result"][0]["results"]`` made every mcporter read look empty. Measured
    2026-12-14: `digest_questions` had 3 rows and this parser answered 0 — the shape of a silent
    "nothing matched", which is why the fallback is a list and not an error. The token path's
    behaviour is unchanged; it is still the dict envelope.

    Anything else is ``[]``: an unreadable answer must look empty, never like a row.
    """
    try:
        if isinstance(res, dict):
            first = (res.get("result") or [None])[0]
        elif isinstance(res, list):
            first = res[0] if res else None
        else:
            first = None
        rows = first.get("results") if isinstance(first, dict) else None
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def row_exists(issue_number: int) -> bool:
    res = d1_query(
        "SELECT issue_number FROM questions WHERE issue_number = ?1 LIMIT 1", [issue_number])
    return len(_d1_rows(res)) > 0


def upsert_pending(issue: dict) -> bool:
    body = issue.get("body") or ""
    kind, problem, error = parse_kind_and_problem(body)
    dedup = fnv1a_hex(f"{kind}:{problem}:".strip())
    issue_url = issue.get("html_url") or ""
    if not row_exists(issue["number"]):
        d1_query(
            "INSERT INTO questions (issue_number, dedup_hash, problem, source, status, issue_url, created, updated) "
            "VALUES (?1, ?2, ?3, 'github', 'pending', ?4, datetime('now'), datetime('now'))",
            [issue["number"], dedup, problem, issue_url])
        return True
    # refresh dedup hash (schema older rows may lack it)
    d1_query(
        "UPDATE questions SET dedup_hash=?1, updated=datetime('now') WHERE issue_number=?2 AND (dedup_hash IS NULL OR dedup_hash='')",
        [dedup, issue["number"]])
    return False


def promoted_pin(issue_number: int, query=None) -> dict | None:
    """The promoted acceptance pin for one question, or None.

    This is the only read of the new table in the delivery path. A deployment that has not applied
    `answer_acceptances` yet must behave exactly as before, so an unreadable table is a logged
    fallback to the positional extractor, not an exception that stops the sync.
    """
    query = query or d1_query
    try:
        rows = _d1_rows(query(
            "SELECT comment_id, answer_snapshot, answer_created_at FROM answer_acceptances "
            "WHERE surface='questions' AND question_key=?1 AND status='promoted' LIMIT 1",
            [str(issue_number)]))
    except Exception as exc:
        print(f"! #{issue_number}: answer_acceptances pin unavailable ({exc}); "
              "falling back to extract_answer", file=sys.stderr)
        return None
    return rows[0] if rows else None


def current_answer_pin(issue_number: int, query=None) -> object | None:
    query = query or d1_query
    rows = _d1_rows(query(
        "SELECT answer_comment_id FROM questions WHERE issue_number=?1 LIMIT 1",
        [issue_number]))
    return rows[0].get("answer_comment_id") if rows else None


def upsert_answered(issue: dict) -> bool:
    body = issue.get("body") or ""
    kind, problem, error = parse_kind_and_problem(body)
    dedup = fnv1a_hex(f"{kind}:{problem}:".strip())
    comments = fetch_issue_comments(issue["number"])
    pin = promoted_pin(issue["number"])
    if pin:
        current = current_answer_pin(issue["number"])
        if current not in (None, "") and str(current) != str(pin.get("comment_id")):
            # A manual answer replaced the pin after promotion. The sync must not undo that edit.
            print(f"#{issue['number']}: kept existing answer_comment_id {current} over promoted "
                  f"pin {pin.get('comment_id')}", file=sys.stderr)
            return False
        if not any(c.get("id") == pin.get("comment_id") for c in comments):
            # The pin comment is gone. Keeping the current row is safer than writing a snapshot
            # back over an answer a human may have changed; the audit row remains in D1.
            print(f"#{issue['number']}: promoted pin comment {pin.get('comment_id')} is missing; "
                  "leaving the current answer unchanged", file=sys.stderr)
            return False
        answer = str(pin.get("answer_snapshot") or "")
        answered_at = str(pin.get("answer_created_at") or "")
        comment_id = pin.get("comment_id")
        if not answer:
            print(f"#{issue['number']}: promoted pin has no snapshot; leaving the current answer "
                  "unchanged", file=sys.stderr)
            return False
    else:
        answer, answered_at, comment_id = extract_answer(comments)
    if not answer:
        return False
    issue_url = issue.get("html_url") or ""
    closed_at = issue.get("closed_at") or ""
    ts = answered_at or closed_at or datetime.now(timezone.utc).isoformat()
    if row_exists(issue["number"]):
        d1_query(
            "UPDATE questions SET status='answered', answer=?1, answer_comment_id=?2, issue_url=?3, "
            "dedup_hash=?4, answered_at=?5, updated=datetime('now') WHERE issue_number=?6",
            [answer[:20000], comment_id, issue_url, dedup, ts, issue["number"]])
    else:
        d1_query(
            "INSERT INTO questions (issue_number, dedup_hash, problem, source, status, answer, "
            "answer_comment_id, issue_url, answered_at, created, updated) "
            "VALUES (?1, ?2, ?3, 'github', 'answered', ?4, ?5, ?6, ?7, datetime('now'), datetime('now'))",
            [issue["number"], dedup, problem, answer[:20000], comment_id, issue_url, ts])
    return True


def upsert_digest_answer(dedup8: str, digest_issue: int, question: dict, answer: dict) -> str:
    """Store one paired digest answer.

    Digest v1 deliberately does not read `answer_acceptances`: a promoted pin is per-issue only,
    and the digest reader keeps its marker/pairing rule. A future digest pin must be added here,
    not inferred from the issue path.

    Returns what happened, as a word the report can count.

    * ``inserted`` — the question comment exists but the D1 row the worker wrote at submit time did
      not (a D1 miss, a row deleted, or a digest filed by an older worker). Everything needed is in
      the comment: `digest_issue`, `comment_id`, `dedup_hash`, and the comment's `html_url`.
    * ``updated`` — a newer human answer than the stored one.
    * ``unchanged`` — the same answer comment this row already carries (the common case: the cron
      re-reads every digest every day).
    * ``older`` — the stored answer came from a later comment than the one in GitHub now; kept, because
      an answer must not move backwards (an edited/deleted comment, or a row written by hand).
    * ``pending-left`` — no answer paired; a row that exists stays ``pending`` and nothing is written.
    """
    rows = _d1_rows(d1_query(
        "SELECT dedup_hash, status, answer_comment_id, answered_at FROM digest_questions "
        "WHERE dedup_hash = ?1 LIMIT 1", [dedup8]))
    if answer is None:
        return "pending-left" if rows else "no-row-unanswered"

    answered_at = str(answer.get("created_at") or "")
    existing = rows[0] if rows else None
    if existing is not None:
        if existing.get("answer_comment_id") == answer.get("comment_id"):
            return "unchanged"
        stored_at = str(existing.get("answered_at") or "")
        if existing.get("status") == "answered" and stored_at and answered_at \
                and stored_at > answered_at:
            return "older"
        d1_query(
            "UPDATE digest_questions SET status='answered', answer=?1, answer_comment_id=?2, "
            "answered_at=?3, updated=datetime('now') WHERE dedup_hash=?4",
            [answer["text"], answer["comment_id"], answered_at, dedup8])
        return "updated"

    d1_query(
        "INSERT INTO digest_questions (dedup_hash, digest_issue, comment_id, problem, source, status, "
        "answer, answer_comment_id, issue_url, answered_at, created, updated) "
        "VALUES (?1, ?2, ?3, ?4, 'github', 'answered', ?5, ?6, ?7, ?8, datetime('now'), datetime('now'))",
        [dedup8, digest_issue, question.get("comment_id"), question.get("problem") or "",
         answer["text"], answer["comment_id"], question.get("issue_url") or "", answered_at])
    return "inserted"


def sync_digest_answers(dry_run: bool = False,
                       issues: list[dict] | None = None) -> dict:
    """The digest half: read every `question-digest` thread, pair, store. Returns the counts.

    Separate from the per-issue sweep because it is a different reader (comments, not issues) and a
    different table (`digest_questions`, keyed by `dedup_hash`) — and because the `issue_comment`
    trigger must be able to run *just* this half: the per-issue path pages whole issue lists on every
    invocation.

    `issues` narrows the pass to issues the caller already fetched (the `--issue N` recovery path).
    """
    stats: dict = {
        "digests": 0, "questions": 0, "paired": 0,
        "inserted": 0, "updated": 0, "unchanged": 0, "older": 0, "pending_left": 0,
        "orphans": [], "ambiguous": [], "ignored": [], "unmarked_human": 0,
        "over_cap_issues": False, "over_cap_threads": [],
    }
    if issues is None:
        issues, over_cap = fetch_digest_issues()
        stats["over_cap_issues"] = over_cap
    stats["digests"] = len(issues)
    for issue in issues:
        number = issue.get("number")
        if number is None:
            continue
        comments, cut = fetch_comments_paged(int(number))
        if cut:
            stats["over_cap_threads"].append(int(number))
        paired = pair_digest_answers(comments)
        stats["questions"] += len(paired["questions"])
        stats["orphans"].extend(paired["orphans"])
        stats["ambiguous"].extend(paired["ambiguous"])
        stats["ignored"].extend(paired["ignored"])
        stats["unmarked_human"] += paired["unmarked_human"]
        for dedup8, question in paired["questions"].items():
            answer = paired["answers"].get(dedup8)
            if answer is not None:
                stats["paired"] += 1
            if dry_run:
                # The dry run still reads D1 (so "would insert" vs "would update" is not a guess).
                rows = _d1_rows(d1_query(
                    "SELECT dedup_hash, status, answer_comment_id, answered_at FROM digest_questions "
                    "WHERE dedup_hash = ?1 LIMIT 1", [dedup8]))
                if answer is None:
                    if rows:
                        stats["pending_left"] += 1
                    continue
                if not rows:
                    stats["inserted"] += 1
                elif rows[0].get("answer_comment_id") == answer.get("comment_id"):
                    stats["unchanged"] += 1
                elif rows[0].get("status") == "answered" \
                        and str(rows[0].get("answered_at") or "") > str(answer.get("created_at") or ""):
                    # The dry run has to reach the same verdict as the real one, or "would update"
                    # is a plan the run would not carry out.
                    stats["older"] += 1
                else:
                    stats["updated"] += 1
                continue
            outcome = upsert_digest_answer(dedup8, int(number), question, answer)
            if outcome == "inserted":
                stats["inserted"] += 1
            elif outcome == "updated":
                stats["updated"] += 1
            elif outcome == "unchanged":
                stats["unchanged"] += 1
            elif outcome == "older":
                stats["older"] += 1
            elif outcome == "pending-left":
                stats["pending_left"] += 1
    return stats


def report_digest(stats: dict, dry_run: bool) -> None:
    """Print the digest pass's counts, and everything that did not land. Never silent about a gap."""
    verb = "would upsert" if dry_run else "upserted"
    print(
        f"digest: {stats['digests']} issue(s), {stats['questions']} question comment(s), "
        f"{stats['paired']} answered")
    print(
        f"{verb} digest answered: inserted={stats['inserted']} updated={stats['updated']} "
        f"unchanged={stats['unchanged']} kept-newer={stats['older']} "
        f"still-pending={stats['pending_left']}")
    if stats["unmarked_human"]:
        print(
            f"  {stats['unmarked_human']} human comment(s) in digest threads carry no "
            "`<!-- answer-for: <dedup8> -->` marker, so none of them was stored as an answer "
            "(#6383: a reply is not an answer until it says which question it answers)")
    for item in stats["ignored"]:
        print(
            f"  ignored an `answer-for: {item['dedup8']}` marker from {item['login'] or '?'} "
            f"({item['association'] or 'no association'}) — not a human answer",
            file=sys.stderr)
    if stats["orphans"]:
        print(
            f"  {len(stats['orphans'])} answer marker(s) name a dedup8 that no question comment in "
            f"that thread carries, so they were stored nowhere: {sorted(set(stats['orphans']))}",
            file=sys.stderr)
    if stats["ambiguous"]:
        print(
            f"  {len(stats['ambiguous'])} answer comment(s) name more than one question and were "
            f"stored nowhere: {sorted(set(stats['ambiguous']))}", file=sys.stderr)
    if stats["over_cap_issues"]:
        print(
            f"::warning::stopped after {DIGEST_PAGE_CAP} pages of `{DIGEST_LABEL}` issues — "
            "there are more, and this run did not read them", file=sys.stderr)
    for number in stats["over_cap_threads"]:
        print(
            f"::warning::digest #{number} has more than {DIGEST_THREAD_PAGE_CAP * 100} comments; "
            "answers below the cut were not read in this run", file=sys.stderr)


# ── terminal-state sync for closed non-answered question rows (D7 backlog cleanup) ──────────────
#
# `questions.status` has three reader meanings (workers/register-proxy-sw.js):
# `pending` feeds the public question board's unanswered pool, `answered` carries the deliverable
# answer, and `closed` retires a row that reached a final non-answer state. Without this pass a
# closed `auto-rejected` / `duplicate` / withdrawn question stays `pending` forever, so the board's
# closed-question lookup has to page it out (8 pages = 800 issues) and starts degrading the board.
#
# Two rules keep this pass strictly narrower than the board's own visibility rule:
#
# 1. **Terminal label or human withdrawal only.** A closed issue carrying one of the terminal labels
#    below is a recorded decision; one closed without a terminal label is a manual withdrawal unless
#    it was closed by the automation window sweep (`github-actions[bot]` with no excluded label),
#    which the board deliberately keeps visible from its `pending` row.
# 2. **Never touch `answered`.** An issue carrying the `answered` label is excluded outright (even
#    if it also has a terminal label), and every generated SQL statement carries
#    `AND status = 'pending'` so an existing answered row / its answer can never be overwritten.
CLOSED_TERMINAL_LABELS = (
    "auto-rejected", "not-a-lesson", "duplicate", "invalid", "spam", "wontfix",
    "auto-attention-gate",
)
CLOSE_QUESTION_SQL = (
    "UPDATE questions SET status = 'closed', updated = datetime('now') "
    "WHERE issue_number = ? AND status = 'pending'"
)


def _issue_labels(issue: dict) -> set[str]:
    labels: set[str] = set()
    for label in issue.get("labels") or []:
        name = label if isinstance(label, str) else (label or {}).get("name")
        if name:
            labels.add(str(name).strip().lower())
    return labels


def _closed_by_automation(issue: dict) -> bool:
    """Same closer test as the question board's `questionBoardClosedByAutomation`."""
    closed_by = issue.get("closed_by") or issue.get("closedBy")
    if not closed_by:
        return False
    if isinstance(closed_by, dict):
        if str(closed_by.get("type") or "").lower() == "bot":
            return True
        login = str(closed_by.get("login") or "")
    else:
        login = str(closed_by)
    return login == "github-actions[bot]"


def classify_closed_for_d1(issue: dict) -> str | None:
    """Reason a closed issue's D1 row should become `closed`, or None to leave it alone.

    Returns the matched terminal label, or ``"withdrawn"`` for a manual close. Returns None for
    open issues / pull requests, for anything carrying `answered`, and for the automation window
    sweep (closed by `github-actions[bot]` with no terminal label), which stays `pending` so the
    board keeps showing it.
    """
    if not isinstance(issue, dict) or issue.get("pull_request"):
        return None
    if str(issue.get("state") or "").strip().lower() != "closed":
        return None
    labels = _issue_labels(issue)
    if "answered" in labels:
        return None
    for label in CLOSED_TERMINAL_LABELS:
        if label in labels:
            return label
    if _closed_by_automation(issue):
        return None
    return "withdrawn"


def build_close_sql_plan(issues: list[dict]) -> list[dict]:
    """Turn closed issues into idempotent, guarded D1 update statements.

    Each entry is ``{issue_number, reason, sql, params}`` where ``sql`` is
    ``CLOSE_QUESTION_SQL`` with strict ``WHERE issue_number = ? AND status = 'pending'``.
    Duplicate issue numbers collapse to one statement; entries sort by issue number so two runs
    produce the same plan.
    """
    plan: list[dict] = []
    seen: set[int] = set()
    for issue in issues or []:
        reason = classify_closed_for_d1(issue)
        if reason is None:
            continue
        number = issue.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
            continue
        if number in seen:
            continue
        seen.add(number)
        plan.append({
            "issue_number": number,
            "reason": reason,
            "sql": CLOSE_QUESTION_SQL,
            "params": [number],
        })
    plan.sort(key=lambda item: item["issue_number"])
    return plan


def summarize_close_plan(issues: list[dict]) -> dict:
    """Offline summary of what `--sync-closed` would do, without D1 or GitHub access.

    Counts are mutually exclusive: every examined entry lands in exactly one of
    would_close / preserved_answered / preserved_automation_window / skipped_other.
    """
    plan = build_close_sql_plan(issues)
    by_reason: dict[str, int] = {}
    for item in plan:
        reason = item["reason"]
        by_reason[reason] = by_reason.get(reason, 0) + 1
    preserved_answered = 0
    preserved_automation_window = 0
    for issue in issues:
        if not isinstance(issue, dict) or issue.get("pull_request"):
            continue
        if str(issue.get("state") or "").strip().lower() != "closed":
            continue
        labels = _issue_labels(issue)
        if "answered" in labels:
            preserved_answered += 1
            continue
        if any(label in labels for label in CLOSED_TERMINAL_LABELS):
            continue
        if _closed_by_automation(issue):
            preserved_automation_window += 1
    examined = len(issues)
    would_close = len(plan)
    skipped_other = examined - would_close - preserved_answered - preserved_automation_window
    return {
        "examined": examined,
        "would_close": would_close,
        "by_reason": dict(sorted(by_reason.items())),
        "preserved_answered": preserved_answered,
        "preserved_automation_window": preserved_automation_window,
        "skipped_other": skipped_other,
        "plan": plan,
    }


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--issue", type=int, help="sync a single issue number (any kind=question state)")
    ap.add_argument("--digest", action="store_true",
                    help="run only the digest pass (answers on `question-digest` threads)")
    ap.add_argument("--sync-closed", action="store_true",
                    help="mark closed terminal-label / withdrawn question rows closed in D1 "
                         "(strictly status='pending'; never touches answered or window-swept rows)")
    ap.add_argument("--dry-run", action="store_true", help="report what would change without writing")
    ap.add_argument("--issues-json", metavar="PATH",
                    help="offline issue snapshot for `--sync-closed --dry-run` (0 D1/0 GitHub calls; "
                         "refused unless both --sync-closed and --dry-run are given)")
    ap.add_argument("--json", action="store_true", dest="as_json",
                    help="print the offline `--sync-closed --dry-run` summary as JSON")
    args = ap.parse_args(argv)

    offline_issues: list[dict] | None = None
    if args.issues_json:
        if not (args.sync_closed and args.dry_run) or args.issue or args.digest:
            print("--issues-json requires exactly `--sync-closed --dry-run` (offline preview); "
                  "refusing to run", file=sys.stderr)
            return 2
        try:
            with open(args.issues_json, encoding="utf-8") as fh:
                loaded = json.load(fh)
        except Exception as exc:
            print(f"--issues-json: cannot read {args.issues_json}: {exc}", file=sys.stderr)
            return 2
        if not isinstance(loaded, list):
            print(f"--issues-json: expected a JSON list, got {type(loaded).__name__}",
                  file=sys.stderr)
            return 2
        offline_issues = loaded
    elif args.as_json:
        print("--json is only supported with --sync-closed --dry-run --issues-json",
              file=sys.stderr)
        return 2

    if args.dry_run and offline_issues is None:
        print("dry-run mode: no D1 writes")
        # Verify table exists (schema applied) without writing.
        try:
            d1_query("SELECT COUNT(*) AS n FROM questions")
            print("questions table present")
        except Exception as e:
            print(f"questions table NOT present — apply workers/d1/schema.sql first ({e})")
            return 2
        # The digest table is a *second* statement on purpose: a deployment between stage 2 and this
        # change has `questions` and may not have `digest_questions`, and "the other one is fine" is
        # not a reason to skip the pass without saying so.
        try:
            d1_query("SELECT COUNT(*) AS n FROM digest_questions")
            print("digest_questions table present")
        except Exception as e:
            print(f"digest_questions table NOT present — the digest pass would write nothing ({e})")

    if args.sync_closed:
        if offline_issues is not None:
            summary = summarize_close_plan(offline_issues)
            if args.as_json:
                print(json.dumps(summary, ensure_ascii=False, indent=2))
            else:
                print(f"offline preview: examined {summary['examined']} issue(s), "
                      f"would close {summary['would_close']} D1 question row(s)")
                for reason, count in summary["by_reason"].items():
                    print(f"  reason {reason}: {count}")
                print(f"  preserved answered: {summary['preserved_answered']}")
                print(f"  preserved automation window: {summary['preserved_automation_window']}")
                print(f"  skipped other: {summary['skipped_other']}")
                for item in summary["plan"]:
                    print(f"  #{item['issue_number']}  {item['reason']}")
            return 0
        if args.issue:
            issues = [gh_api(f"/issues/{args.issue}")]
        else:
            issues = fetch_question_issues(closed=True)
        plan = build_close_sql_plan(issues)
        if args.dry_run:
            print(f"would close {len(plan)} D1 question row(s)")
            for item in plan:
                print(f"  #{item['issue_number']}  {item['reason']}")
            return 0
        for item in plan:
            d1_query(item["sql"], item["params"])
        print(f"closed: issued {len(plan)} guarded update(s)")
        return 0

    if args.digest:
        # The `issue_comment` trigger's entry point: only this half, so a comment does not page whole
        # issue lists (the per-issue sweep does, twice).
        stats = sync_digest_answers(dry_run=args.dry_run)
        report_digest(stats, args.dry_run)
        return 0

    if args.issue:
        issue = gh_api(f"/issues/{args.issue}")
        labels = {l["name"] for l in issue.get("labels", [])}
        if DIGEST_LABEL in labels:
            # A digest is not a question intake: one `**Kind:**` line cannot describe N comments, so
            # the per-issue branch below would answer "nothing to sync" about a thread full of
            # answers. Read the thread instead — this is the recovery command for one missed run.
            stats = sync_digest_answers(dry_run=args.dry_run, issues=[issue])
            report_digest(stats, args.dry_run)
            return 0
        kind, _, _ = parse_kind_and_problem(issue.get("body") or "")
        # Only a body that declares a known kind can be hashed the way the worker hashed it; an
        # empty kind (label/body mismatch) keeps the old "nothing to sync" message.
        _SYNCABLE_KINDS = {"missing_lesson", "stale_lesson", "new_lesson_candidate", "proposal"}
        if kind in _SYNCABLE_KINDS and "answered" in labels:
            # An answered intake of another kind. The worker's re-submission pull looks the dedup
            # hash up in this same table (`workers/register-proxy-sw.js`: "works for questions and
            # any intake"), so storing the answer makes it reachable through `misakanet_me_inbox`
            # instead of only on the GitHub thread. This is the salvage queue's receipt channel for
            # reports that were answered rather than converted (#4454).
            if args.dry_run:
                print(f"#{args.issue}: would store the answer (body declares kind={kind!r})")
            else:
                ok = upsert_answered(issue)
                print(
                    f"#{args.issue}: {'answered row upserted' if ok else 'no answer comment found (skipped)'} "
                    f"(body declares kind={kind!r})"
                )
            return 0
        if kind != "question":
            # Not a failure of the sync — there is nothing to sync. Returning 1 here made every
            # such close turn the workflow red for a reason that was never going to resolve itself
            # (#3012). If the issue really is a question its body needs the marker; if it is not,
            # the label needs removing. Say which, and skip cleanly.
            print(
                f"#{args.issue}: not a question intake "
                f"(body declares kind={kind!r}); nothing to sync. "
                "If this IS a question, add '**Kind:** question' to its body; "
                "if it is not, drop the 'question' label."
            )
            return 0
        labels = {l["name"] for l in issue.get("labels", [])}
        if issue["state"] == "open":
            if args.dry_run:
                print(f"#{args.issue}: would ensure pending row")
            else:
                upsert_pending(issue)
                print(f"#{args.issue}: pending row ensured")
        else:
            if "answered" in labels:
                if args.dry_run:
                    print(f"#{args.issue}: would mark answered")
                else:
                    ok = upsert_answered(issue)
                    print(f"#{args.issue}: {'answered row upserted' if ok else 'no answer comment found (skipped)'}")
            else:
                print(f"#{args.issue}: closed without 'answered' label — skipped")
        return 0

    open_issues = fetch_question_issues(closed=False)
    closed_issues = fetch_question_issues(closed=True)
    print(f"open question issues: {len(open_issues)}, closed: {len(closed_issues)}")

    pending_n = 0
    for issue in open_issues:
        if args.dry_run:
            pending_n += 1
        elif upsert_pending(issue):
            pending_n += 1
    answered_n = 0
    for issue in closed_issues:
        labels = {l["name"] for l in issue.get("labels", [])}
        if "answered" not in labels:
            continue
        if args.dry_run:
            answered_n += 1
        elif upsert_answered(issue):
            answered_n += 1
    print(f"{'would upsert' if args.dry_run else 'upserted'} pending={pending_n} answered={answered_n}")

    # The second pass (#6390 stage 3). It runs here as well as on `--digest` so the daily cron repairs
    # an answer whose `issue_comment` run was lost or cancelled — a webhook is a hint, the cron is the
    # one that eventually reads the thread.
    report_digest(sync_digest_answers(dry_run=args.dry_run), args.dry_run)
    if MISMATCHES:
        # Say it out loud. A skipped issue is the right outcome, but a silent one is how this sat
        # unnoticed while a different code path turned the same data into a red workflow (#3012).
        print(
            f"\n{len(MISMATCHES)} issue(s) carry the 'question' label but their body declares "
            "another kind, so they were skipped in both directions:",
            file=sys.stderr,
        )
        for number, kind in MISMATCHES:
            print(f"  #{number}  body kind={kind!r}", file=sys.stderr)
        print(
            "  Add '**Kind:** question' to the body if these are questions; "
            "remove the 'question' label if they are not.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
