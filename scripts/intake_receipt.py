#!/usr/bin/env python3
"""Intake → lesson conversion receipts (issue #1528), and the case harness that judges them.

Why this exists
---------------
Closing an intake with a receipt has been a **manual** step, and it shows: on 2026-09-21 four
intakes (#1472/#1473/#1635/#1574) had had their lessons merged days earlier and were still open
with nothing said, so from the reporter's side the report looked ignored. The maintainer's own SOP
(`docs/maintainer/intake-triage.md` §3) calls the receipt an iron rule — a rule that depends on
someone remembering is not a mechanism.

Two of #1528's three acceptance criteria are answered here:

* AC1 "track source + intake issue id through lesson-ification" — the link already exists, in the
  lesson's own frontmatter (`source: "intake-1130"`, `provenance.issue: "#1130"`). This resolves it
  tolerantly, because contributors write it in several shapes.
* AC2/AC3 "promotion → emit a receipt pointing at the lesson, including evidence_level" — that is
  `compose()` + `render()`.

The channel for a reporter *with* a GitHub thread is a comment. An anonymous MCP reporter has no
thread to be notified in, which is #1605's story: the fix shipped in 30 minutes and its reporter
could never learn that. For them the receipt travels on the channel they already use — re-submitting
the same problem text, which already returns the maintainer's answer for questions — so `compose()`
also produces the `mcp` payload `{resolved, issue, lesson, evidence_level}`.

Reading this file is offline and read-only: it composes and prints. Posting is a separate,
explicit act (`--post`), and the cases under `tests/intake_receipt_cases/` are what make that
wiring judgeable — each one is a real conversion from this repository's history, with the receipt
it must produce. A per-intake receipt is a comment that also closes the intake; a **digest**
question has no issue of its own (it is one comment on the week's `Questions — YYYY-Www` thread),
so its `--post` additionally needs `--digest-issue` and never closes the container.

    python3 scripts/intake_receipt.py --intake 1130            # the receipt, as text
    python3 scripts/intake_receipt.py --intake 1618 --json     # the structured payload
    python3 scripts/intake_receipt.py --digest q-1a2b3c4d      # a digest question (#6390 stage 4)
    python3 scripts/intake_receipt.py --digest q-1a2b3c4d --digest-issue 6668 --post
    python3 scripts/intake_receipt.py --sweep-digest              # dry run: answered + lesson merged
    python3 scripts/intake_receipt.py --list-cases             # what the harness covers
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

LESSONS_DIR = REPO / "lessons"
_DEFAULT_LESSONS_DIR = LESSONS_DIR
CASES_DIR = REPO / "tests" / "intake_receipt_cases"


class CorpusUnavailable(RuntimeError):
    """The lesson corpus could not be read.

    Stage 5 deleted the Git ``lessons/`` tree; production reads a verified D1 snapshot instead.
    A missing directory / bad snapshot is a read failure, never an empty corpus: returning ``[]``
    here made the daily receipt digest look green while doing nothing.
    """
REPO_SLUG = "Ikalus1988/MisakaNet"
BLOB_BASE = "https://github.com/Ikalus1988/MisakaNet/blob/main"

# A lesson cites its intake in `source:` (`intake-1130`, `intake #1553 — …`, `mcp-intake-1193`) and,
# since #1768, in `provenance.issue`. Both are authoritative; the shapes are not standardised, so
# matching on the bare number inside those fields is the reliable reading.
_CITE_FIELDS = ("source", "provenance.issue", "provenance.related", "provenance.source")


def _frontmatter(text: str) -> dict:
    """Parse the YAML block well enough for citations — never raises on a malformed lesson."""
    if not text.startswith("---"):
        return {}
    try:
        import yaml  # PyYAML is a CI dependency; the CLI degrades if it is absent

        block = text.split("---", 2)[1]
        data = yaml.safe_load(block)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _flatten(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return " ".join(_flatten(v) for v in value)
    if isinstance(value, dict):
        return " ".join(_flatten(v) for v in value.values())
    return str(value)



def _citation_text(fm: dict) -> str:
    """Everything in a lesson's frontmatter that can name an intake, as one string.

    The dotted names need walking: `fm.get("provenance.issue")` is a literal key lookup and always
    returns None, so a lesson that cites its intake *only* through `provenance.issue` (no `source:`
    line) was invisible to this resolver. Caught on 2026-09-21 by `tests/test_done_but_open.py`, which
    wanted exactly that shape — the case harness had missed it because every lesson in it also
    carried a `source:` line.
    """
    parts: list[str] = []
    for key in _CITE_FIELDS:
        if "." in key:
            head, tail = key.split(".", 1)
            node = fm.get(head)
            if isinstance(node, dict):
                parts.append(_flatten(node.get(tail)))
        else:
            parts.append(_flatten(fm.get(key)))
    return " ".join(part for part in parts if part)


def _cites(citations: str, issue: int) -> bool:
    """Does this citation text name *this* intake?

    Only the shapes the corpus actually uses:

    * ``#1130`` — ``provenance.issue: "#1130"``, or ``"intake #1472 + #1473"`` on a ``source:`` line;
    * ``intake-1130`` / ``intake 1130`` / ``intake-issue-1130``;
    * a full link to this repository's issue — ``github.com/Ikalus1988/MisakaNet/issues/1569``.

    A bare number is deliberately **not** a citation. The first version of this matcher accepted one,
    and on 2026-09-22 that made three of the four "done but not said" intakes artifacts: ``#1940``
    matched the digits of the forum thread ``bbs.gongkong.com/d/201302/481940``, ``#2015`` matched the
    year in ``samsaffron.com/archive/2015/…``, and ``#2011`` matched inside the date ``202011``.

    A detector whose output is three-quarters artifacts is worse than none: this one would have had us
    close three open intakes and tell their reporters the work was done. Requiring the *shape* costs
    at most a false negative we do not have (``…/issues/1920`` in another repository is not our intake
    #1920) and removes the whole class.
    """
    num = rf"0*{issue}"
    return bool(
        re.search(rf"#\s*{num}(?!\d)", citations)
        or re.search(rf"\bintake[-_ ](?:issue[-_ ])?{num}(?!\d)", citations, re.I)
        or re.search(rf"github\.com/Ikalus1988/MisakaNet/issues/{num}(?!\d)", citations, re.I)
    )


# The digest question comment's first line (`<!-- question:<dedup8> -->`). The owner of this shape
# is `scripts/sync_answered_questions.py` (`DIGEST_QUESTION_RE`), which pairs answers to that same
# comment; a receipt posted into a thread whose question marker does not match binds to nothing,
# which is #6383's shape. A second copy of the pattern is a drift risk, so
# `tests/test_intake_receipt_posting.py` pins both copies to the same accept/reject decisions.
DIGEST_QUESTION_RE = re.compile(r"^\s*<!--\s*question:\s*([0-9a-f]{8})\s*-->", re.I)


def _cites_digest(citations: str, dedup8: str) -> bool:
    """Does this citation text name this **digest question**? (`q-<8 hex>`, #6390 stage 4.)

    A digest question has no issue number — the caller holds `q-<dedup8>`, and that is the only
    shape it can be cited by. Deliberately not "any 8 hex characters": the same reason `_cites`
    refuses bare numbers applies here, and a hex run appears in commit shas and hashes.
    """
    return bool(re.search(rf"\bq-{re.escape(dedup8)}\b", citations, re.I))


@contextmanager
def open_corpus(lessons_dir: Path | None = None):
    """Yield `(root, lessons_root, is_snapshot)` for the lesson corpus, fail-loud.

    Production (``lessons_dir is None`` and the module constant not monkeypatched) opens a verified
    D1 snapshot through ``export_d1_snapshots.open_corpus_snapshot``: an explicit
    ``--corpus-dir``/``lessons_dir`` (tests), then ``MISAKANET_D1_CORPUS_DIR``, else a read-only live
    D1 ``lesson_source`` export. A missing directory or invalid snapshot raises ``CorpusUnavailable``
    instead of letting ``Path.rglob`` silently return zero files.

    Explicit directories remain the test seam (a raw fixture tree); they still fail when the path
    does not exist.
    """
    target = lessons_dir
    if target is None and Path(LESSONS_DIR) != _DEFAULT_LESSONS_DIR:
        target = LESSONS_DIR                    # tests monkeypatch the module constant
    if target is not None:
        root = Path(target)
        if not root.is_dir():
            raise CorpusUnavailable(f"lesson corpus directory does not exist: {root}")
        yield root, root, False
        return

    try:
        from scripts import export_d1_snapshots as d1_snapshot
    except Exception as exc:  # pragma: no cover — a checkout without scripts/
        raise CorpusUnavailable(f"cannot import the D1 snapshot helper: {exc}") from exc
    try:
        with d1_snapshot.open_corpus_snapshot() as snapshot_root:
            root = Path(snapshot_root)
            lessons_root = root / "lessons"
            if not lessons_root.is_dir():
                raise CorpusUnavailable(f"D1 snapshot {root} has no lessons/ directory")
            if not any(p.is_file() for p in lessons_root.rglob("*.md")):
                raise CorpusUnavailable(f"D1 snapshot {root} contains zero lessons")
            yield root, lessons_root, True
    except d1_snapshot.SnapshotExportError as exc:
        raise CorpusUnavailable(f"D1 corpus snapshot unavailable: {exc}") from exc


def _rows_from_tree(root: Path, lessons_root: Path, is_snapshot: bool):
    rows: list[tuple[Path, str, dict, str]] = []
    for path in sorted(lessons_root.rglob("*.md")):
        if path.name.upper() == "README.MD" or path.name.upper() == "TEMPLATE.MD":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        fm = _frontmatter(text)
        if is_snapshot:
            rel = "lessons/" + path.relative_to(lessons_root).as_posix()
        else:
            rel = _relative_lesson_path(path, root)
        rows.append((path, rel, fm, _citation_text(fm)))
    return rows


def _corpus(lessons_dir: Path | None = None) -> list[tuple[Path, str, dict, str]]:
    """`(path, repo-relative path, frontmatter, citation text)` for every lesson, read **once**.

    `lessons_citing()` used to re-read the whole corpus for each issue it was asked about, and the
    sweep (`converted_but_open`, #5347) asks it once per open intake. Measured 2026-11-22: 461 open
    intakes × 1,121 lessons ~ 500k file reads; the step ran 13 minutes without finishing and the
    job's 20-minute bound cancelled the run *before* the step that lands the regeneration, so 318
    receipts that had just been posted were never recorded and the next run would post them again.

    The matcher stays `_cites()` in both paths — an index built from a second, faster regex would be
    the drift this repository keeps paying for (see `_cites` on why a bare number is not a citation).
    Caching the *text* instead of the match keeps one reader and one matcher.

    ``lessons_dir=None`` opens the verified D1 snapshot (or the monkeypatched test seam); missing
    corpus data raises ``CorpusUnavailable`` rather than returning an empty list.
    """
    with open_corpus(lessons_dir) as (root, lessons_root, is_snapshot):
        return _rows_from_tree(root, lessons_root, is_snapshot)

def _relative_lesson_path(path: Path, lessons_dir: Path | None = None) -> str:
    """Repo-relative, `/`-separated; the tree the lesson came from when it is outside the repo.

    A caller may point this at another tree (the tests do), so the fallback is that tree's own
    prefix instead of an exception from deep inside a resolver.
    """
    for root in ((REPO, lessons_dir if lessons_dir is not None else LESSONS_DIR)):
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            continue
    return path.as_posix()


def lessons_citing(issue: int, lessons_dir: Path | None = None,
                   *, corpus: list[tuple[Path, str, dict, str]] | None = None) -> list[dict]:
    """Every lesson that cites this intake, in path order.

    Reads the lesson files rather than `data/lessons.json`: that file is a generated snapshot that
    lags a merge by up to a day, and a receipt must not miss a lesson that was merged an hour ago.

    `corpus` is the pre-read form of `lessons_dir`, for a caller asking about many issues at once.
    """
    found: list[dict] = []
    for path, rel, fm, citations in (corpus if corpus is not None else _corpus(lessons_dir)):
        # Only inside a citation field (`_citation_text` already restricts it to those), and only in
        # a shape that names this intake — see `_cites` for why a bare number is not enough.
        if not _cites(citations, issue):
            continue
        found.append({
            "id": str(fm.get("id") or path.stem),
            "path": rel,
            "title": str(fm.get("title") or "").strip(),
            "evidence_level": str(fm.get("evidence_level") or "").strip(),
            "status": str(fm.get("status") or "").strip(),
            "url": f"{BLOB_BASE}/{rel}",
            "search": f'python3 search_knowledge.py "{path.stem}" --lessons',
        })
    return found


def lessons_citing_digest(dedup8: str, lessons_dir: Path | None = None,
                          *, corpus: list[tuple[Path, str, dict, str]] | None = None) -> list[dict]:
    """Every lesson that cites this digest question, in path order (the `q-<dedup8>` twin of
    `lessons_citing`). Same corpus read, same citation fields, one matcher for the shape."""
    found: list[dict] = []
    for path, rel, fm, citations in (corpus if corpus is not None else _corpus(lessons_dir)):
        if not _cites_digest(citations, dedup8):
            continue
        found.append({
            "id": str(fm.get("id") or path.stem),
            "path": rel,
            "title": str(fm.get("title") or "").strip(),
            "evidence_level": str(fm.get("evidence_level") or "").strip(),
            "status": str(fm.get("status") or "").strip(),
            "url": f"{BLOB_BASE}/{rel}",
            "search": f'python3 search_knowledge.py "{path.stem}" --lessons',
        })
    return found


def compose(issue: int, source: str = "unknown", lessons: list[dict] | None = None) -> dict:
    """The receipt for one conversion. Pure: no I/O beyond the corpus read it is handed."""
    lessons = lessons_citing(issue) if lessons is None else lessons
    if not lessons:
        return {
            "intake": issue,
            "source": source,
            "emitted": False,
            "reason": "no lesson cites this intake — there is nothing to receipt yet",
            "lessons": [],
            "channels": [],
        }
    levels = [l["evidence_level"] for l in lessons if l["evidence_level"]]
    return {
        "intake": issue,
        "source": source,
        "emitted": True,
        "lessons": lessons,
        # AC3: the evidence level is part of the payload, not only of the prose — the source is
        # supposed to be able to see the *quality outcome*, which means reading it mechanically.
        "evidence_level": levels[0] if levels else None,
        "channels": ["github", "mcp"],
        # What the anonymous MCP channel returns when the same problem text arrives again (#1605).
        "mcp": {
            "resolved": True,
            "issue": f"#{issue}",
            "lesson": lessons[0]["id"],
            "lesson_path": lessons[0]["path"],
            "evidence_level": levels[0] if levels else None,
        },
    }


def compose_digest(dedup8: str, source: str = "unknown",
                   lessons: list[dict] | None = None) -> dict:
    """The receipt for a digest question that became a lesson (#6390 stage 4).

    Same payload as `compose()`, with two differences that matter to the poster:

    * `intake` is `q-<dedup8>`, not a number — there is no per-question issue;
    * `receipt_marker` is `<!-- intake-receipt-for: <dedup8> -->`, and the comment it belongs in is
      **under the question on the week's digest**, not on a container of its own. GitHub comments
      are flat, so the marker is what pairs the receipt with the question it answers;
      `scripts/sync_answered_questions.py` uses the same dedup8 to pair the *answer*, and the two
      must name the same eight characters or a receipt lands against nothing.
    """
    lessons = lessons_citing_digest(dedup8) if lessons is None else lessons
    if not lessons:
        return {
            "intake": f"q-{dedup8}",
            "source": source,
            "emitted": False,
            "reason": "no lesson cites this digest question — there is nothing to receipt yet",
            "lessons": [],
            "channels": [],
        }
    levels = [l["evidence_level"] for l in lessons if l["evidence_level"]]
    return {
        "intake": f"q-{dedup8}",
        "source": source,
        "emitted": True,
        "lessons": lessons,
        "evidence_level": levels[0] if levels else None,
        "channels": ["github", "mcp"],
        "receipt_marker": f"<!-- intake-receipt-for: {dedup8} -->",
        "mcp": {
            "resolved": True,
            "issue": f"q-{dedup8}",
            "lesson": lessons[0]["id"],
            "lesson_path": lessons[0]["path"],
            "evidence_level": levels[0] if levels else None,
        },
    }


def render(receipt: dict) -> str:
    """The comment/answer text. It must be usable by the reporter without cloning anything."""
    if not receipt["emitted"]:
        what = (str(receipt["intake"]) if str(receipt["intake"]).startswith("q-")
                else f"#{receipt['intake']}")
        return f"（不发送回执）intake {what}：{receipt['reason']}"
    if str(receipt["intake"]).startswith("q-"):
        # A digest question has no issue of its own, so the marker (not a number) is what pairs this
        # comment with the question it answers. It must be the **first line**: the digest's readers
        # and `me_inbox` scan for it, and a marker under three paragraphs of prose is not a marker.
        lines = [
            receipt.get("receipt_marker", f"<!-- intake-receipt-for: {str(receipt['intake'])[2:]} -->"),
            "",
            f"**回执：你的提问已经有课程答案**（`{receipt['intake']}`，来源 `{receipt['source']}`）",
            "",
            "这条提问已经有一条课程回答并合入 main：",
            "",
        ]
        for lesson in receipt["lessons"]:
            level = lesson["evidence_level"] or "未标注"
            lines.append(f"- `{lesson['path']}` — {lesson['title']}（{lesson['id']}，evidence_level {level}）")
        lines += ["", "你可以自己确认一下，不需要 clone：", "", "```bash",
                  receipt["lessons"][0]["search"], "```"]
        return "\n".join(lines)
    lines = [
        f"**回执：你的报料已经变成课程**（intake #{receipt['intake']}，来源 `{receipt['source']}`）",
        "",
        "这条报告已经转成课程并合入 main：",
        "",
    ]
    for lesson in receipt["lessons"]:
        level = lesson["evidence_level"] or "未标注"
        lines.append(f"- `{lesson['path']}` — {lesson['title']}（{lesson['id']}，evidence_level {level}）")
    lines += [
        "",
        "你可以自己确认一下，不需要 clone：",
        "",
        "```bash",
        receipt["lessons"][0]["search"],
        "```",
    ]
    if len(receipt["lessons"]) == 1 and receipt["intake"]:
        lines += [
            "",
            f"回执对应的是这一条 intake（#{receipt['intake']}）；课程正文里也写着这条来源，"
            "所以「报告 → 课程」这条链是可追溯的。",
        ]
    return "\n".join(lines)


def load_cases(cases_dir: Path = CASES_DIR) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cases_dir.glob("*.json"))]


def post_receipt(issue: int, body: str, *, repo: str = REPO_SLUG, opener=None) -> tuple[bool, str]:
    """Comment the receipt and close the intake. Returns (ok, detail).

    This is #1528's remaining half, and it exists because the manual version has already failed
    twice in this repository's own history: four intakes sat open for days after their lessons merged
    (2026-09-21), and a sweep on 2026-11-19 found **64** more in exactly that state — every one of
    them already converted. A receipt nobody posts is a receipt nobody receives, and the queue reads
    as "still owed" for work that is done.
    """
    run = opener or _gh
    ok_comment, out_comment = run(["issue", "comment", str(issue), "--body-file", "-"], body)
    if not ok_comment:
        return False, f"comment failed: {out_comment}"
    ok_close, out_close = run(["issue", "close", str(issue), "--reason", "completed"])
    if not ok_close:
        return False, f"comment posted, close failed: {out_close}"
    return True, "receipt posted, intake closed"


def post_digest_receipt(dedup8: str, digest_issue: int, body: str, *,
                        repo: str = REPO_SLUG, opener=None,
                        dry_run: bool = False) -> tuple[bool, str]:
    """Post (or update) the receipt for a **digest** question on the week's container (#6390
    stage 4). Returns (ok, detail).

    Three gates, each one an observed failure rather than a hypothetical:

    * **the body must carry the matching marker** — `<!-- intake-receipt-for: <dedup8> -->` is what
      readers (and `misakanet_me_inbox`) pair the receipt by; prose without it names nothing.
    * **the question must be in this thread** — a digest question is a comment whose first line is
      `<!-- question:<dedup8> -->` (the shape `sync_answered_questions` pairs answers to). The only
      input is an issue number, so this is what turns "the caller passed the wrong week" into an
      error instead of a comment on an unrelated thread.
    * **one receipt per question** — an existing marker is *edited* in place, never appended.
      #6588's 2,500 duplicate receipts came from a poster that trusted a ledger the loop never
      wrote; the thread itself is the ledger, and a re-run has to leave exactly one.

    `dry_run` reads the thread and runs every gate, then reports what it would write instead of
    writing it. It is the sweeper's default: the write is a public comment on someone's question.

    It never closes the container: the week's digest is closed when the next week's opens, and
    answers (and receipts) keep arriving on closed weeks.
    """
    dedup8 = dedup8.strip().lower()
    if dedup8.startswith("q-"):
        dedup8 = dedup8[2:]
    if not re.fullmatch(r"[0-9a-f]{8}", dedup8):
        return False, f"refused: {dedup8!r} is not a `q-<8 hex>` question id"
    marker = re.compile(rf"<!--\s*intake-receipt-for:\s*{re.escape(dedup8)}\s*-->", re.I)
    if not marker.search(body):
        return False, (f"refused: the body carries no `<!-- intake-receipt-for: {dedup8} -->` "
                       "marker, so nothing would pair it with the question — nothing posted")

    run = opener or (lambda args, body=None: _gh(args, body, keep=None))
    ok, out = run(["api", "--paginate", f"/repos/{repo}/issues/{digest_issue}/comments?per_page=100",
                   "--jq", '.[] | [.id, ((.body // "") | split("\\n")[0])] | @tsv'], None)
    if not ok:
        return False, f"comment read failed: {out}"

    question_here = False
    existing: int | None = None
    for line in out.splitlines():
        comment_id, tab, first = line.partition("\t")
        if not tab or not comment_id.strip().isdigit():
            continue
        match = DIGEST_QUESTION_RE.match(first)
        if match and match.group(1).lower() == dedup8:
            question_here = True
        if marker.fullmatch(first.strip()):
            existing = int(comment_id)

    if existing is not None:
        if dry_run:
            return True, (f"would update the existing receipt on digest #{digest_issue} "
                           f"(comment {existing})")
        ok, out = run(["api", "-X", "PATCH", f"/repos/{repo}/issues/comments/{existing}",
                       "--input", "-"], json.dumps({"body": body}))
        if not ok:
            return False, f"comment update failed: {out}"
        return True, f"receipt updated on digest #{digest_issue} (comment {existing})"

    if not question_here:
        return False, (f"refused: digest #{digest_issue} carries no question q-{dedup8} — nothing "
                       "posted (wrong week's container?)")

    if dry_run:
        return True, f"would post a receipt on digest #{digest_issue} for q-{dedup8}"

    ok, out = run(["issue", "comment", str(digest_issue), "--repo", repo,
                   "--body-file", "-"], body)
    if not ok:
        return False, f"comment failed: {out}"
    return True, (f"receipt posted on digest #{digest_issue} for q-{dedup8} "
                  "(container left open: the next week's digest closes it)")


def _gh(args: list[str], body: str | None = None, *, keep: int | None = 200) -> tuple[bool, str]:
    """`gh` with the body on stdin, so no temporary file and no shell quoting of prose.

    `keep` trims the result because most callers only ever print it in an error message. **A caller
    that parses a list must pass `keep=None`**: the sweep asked for up to 1,000 open issues and then
    read a 200-character prefix of the answer, which is about 40 issue numbers — measured 2026-11-20,
    when the repository had 660 open issues and six of them had a lesson already merged that the sweep
    could not see. The mechanism that closes done-but-open intakes was quietly looking at the newest
    6% of the queue and reporting "no open intake is already converted".
    """
    proc = subprocess.run(["gh", *args], input=body, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)
    text = (proc.stdout or proc.stderr or "").strip()
    return proc.returncode == 0, text if keep is None else text[:keep]


def converted_but_open(*, repo: str = REPO_SLUG, open_issues: list[int] | None = None) -> list[int]:
    """Open intakes whose lesson already exists — the set this repository keeps re-discovering.

    `open_issues` is injectable so the test does not need the network; the CLI asks `gh`.
    """
    if open_issues is None:
        ok, out = _gh(["issue", "list", "--repo", repo, "--state", "open", "--limit", "1000",
                       "--json", "number", "--jq", ".[].number"], keep=None)
        if not ok:
            raise SystemExit(f"gh issue list failed: {out}")
        open_issues = [int(line) for line in out.split() if line.strip().isdigit()]
    corpus = _corpus()
    return [n for n in open_issues if lessons_citing(n, corpus=corpus)]


def _digest_rows_from_d1(d1_query=None) -> list[dict]:
    """The `status='answered'` rows of `digest_questions`, through the client the answer sync uses.

    The imports are local on purpose: this module is read offline by most of its callers, and only a
    sweep needs D1 at all. The row parser is `sync_answered_questions._d1_rows` — one parser for
    the response shape, not a third copy of it.
    """
    sys.path.insert(0, str(REPO))
    from scripts.intake_pipeline import _d1_query
    from scripts.sync_answered_questions import _d1_rows

    res = (d1_query or _d1_query)(
        "SELECT dedup_hash, digest_issue, problem, status, answered_at "
        "FROM digest_questions WHERE status = 'answered'")
    return _d1_rows(res)


def answered_digest_questions(*, rows: list[dict] | None = None,
                              d1_query=None) -> list[dict]:
    """The digest questions a receipt may exist for: `status='answered'`, never `pending`.

    `pending` is deliberately not a candidate even when a lesson already cites it: a question
    without a stored answer is not a conversion yet, and a receipt that says "your question became
    a lesson" over an unanswered question is a claim the reader cannot act on (the same reason
    `me_inbox` requires `answered` before serving one).

    Each row carries `digest_issue` — the week's container, written when the question comment was
    created (`workers/register-proxy-sw.js:recordDigestQuestion`). That column is the only mapping
    this script uses; it does not infer a week from a title or a date.

    `rows`/`d1_query` are injectable so the tests need neither Cloudflare nor a network.
    """
    rows = _digest_rows_from_d1(d1_query) if rows is None else rows
    return [row for row in rows
            if str(row.get("status") or "").strip().lower() == "answered"]


def converted_digest_questions(*, rows: list[dict] | None = None,
                               corpus: list[tuple[Path, str, dict, str]] | None = None,
                               d1_query=None) -> list[dict]:
    """Answered digest questions whose lesson is already on main, each with its lessons attached.

    The digest twin of `converted_but_open`, and the same difference-set rule: one corpus read for
    the whole population (the 2026-11-22 lesson: a read per candidate collapsed a 20-minute job),
    and the single matcher `lessons_citing_digest` — a second scanner would be the drift this
    repository keeps paying for.

    A row whose `digest_issue` is missing is kept, not dropped: the caller has to be able to report
    it, and a silent drop here is a week that never gets a receipt. Nothing in this function looks
    at the digest thread.
    """
    corpus = _corpus() if corpus is None else corpus
    found: list[dict] = []
    for row in answered_digest_questions(rows=rows, d1_query=d1_query):
        dedup8 = str(row.get("dedup_hash") or "").strip().lower()
        lessons = lessons_citing_digest(dedup8, corpus=corpus) if dedup8 else []
        if lessons:
            found.append({**row, "lessons": lessons})
    return found


def _issue_number(value) -> int | None:
    """A positive issue number, or None. A container is data; it is never guessed."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def sweep_digest_receipts(apply: bool = False, *, rows: list[dict] | None = None,
                          corpus: list[tuple[Path, str, dict, str]] | None = None,
                          repo: str = REPO_SLUG, opener=None, d1_query=None) -> int:
    """Receipt every answered digest question whose lesson is on main. Dry run unless `apply`.

    The candidate set is `converted_digest_questions`; the write is `post_digest_receipt`, so the
    three gates (body marker, question marker in that thread, edit-in-place) all run before
    anything is written. This function only finds the question and its container.

    A row without `digest_questions.digest_issue` is reported and skipped — the one thing this
    script will not invent is which week a question belongs to. One failing row never abandons the
    rest; the summary and the exit code are the contract.
    """
    try:
        population = answered_digest_questions(rows=rows, d1_query=d1_query)
    except Exception as exc:  # no D1 here (no token, no mcporter) is a refusal, not a traceback
        print(f"D1 read failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("(nothing written; set CLOUDFLARE_API_TOKEN, or run where the mcporter OAuth "
              "path is configured)", file=sys.stderr)
        return 2
    try:
        candidates = converted_digest_questions(rows=population, corpus=corpus)
    except CorpusUnavailable as exc:
        print(f"lesson corpus unavailable: {exc}", file=sys.stderr)
        return 2
    if not candidates:
        print("ok: no answered digest question already has a lesson")
        return 0

    print(f"{len(candidates)} answered digest question(s) already have a lesson:")
    counts = {"written": 0, "would": 0, "unmapped": 0, "failed": 0}
    for entry in candidates:
        dedup8 = str(entry.get("dedup_hash") or "").strip().lower()
        container = _issue_number(entry.get("digest_issue"))
        if container is None:
            counts["unmapped"] += 1
            print(f"  q-{dedup8}: skipped — `digest_questions.digest_issue` is missing, and a "
                  "week is not guessed")
            continue
        try:
            receipt = compose_digest(dedup8, "digest-sweep", lessons=entry["lessons"])
            ok, detail = post_digest_receipt(dedup8, container, render(receipt), repo=repo,
                                             opener=opener, dry_run=not apply)
        except Exception as exc:  # one bad row must not abandon the rest
            counts["failed"] += 1
            print(f"  q-{dedup8}: failed — {exc}")
            continue
        print(f"  q-{dedup8} (digest #{container}): {detail}")
        if not ok:
            counts["failed"] += 1
        elif apply:
            counts["written"] += 1
        else:
            counts["would"] += 1

    if apply:
        print(f"\n{counts['written']} receipt(s) posted/updated, "
              f"{counts['unmapped']} skipped (no container), {counts['failed']} failed.")
    else:
        print(f"\n{counts['would']} receipt(s) would be posted/updated, "
              f"{counts['unmapped']} skipped (no container), {counts['failed']} would fail.")
        print("(dry run — nothing written. Re-run with --apply to write.)")
    return 1 if counts["failed"] else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="intake → lesson conversion receipts (#1528)")
    parser.add_argument("--intake", type=int, help="intake issue number")
    parser.add_argument("--digest", metavar="DEDUP8",
                        help="a digest question's id (`q-<8 hex>` or the 8 characters alone) — the "
                             "receipt is posted on the week's digest and paired by its marker")
    parser.add_argument("--source", default="unknown", help="the reporter's source label, if known")
    parser.add_argument("--json", action="store_true", help="structured payload instead of text")
    parser.add_argument("--list-cases", action="store_true", help="the cases the harness covers")
    parser.add_argument("--post", action="store_true",
                        help="post the receipt as a comment (a write; off by default). A per-intake "
                             "receipt also closes the intake; a digest receipt needs --digest-issue "
                             "and leaves the container open")
    parser.add_argument("--digest-issue", type=int, metavar="NUMBER",
                        help="the week's `Questions — YYYY-Www` issue that carries the question "
                             "comment; required with --digest --post")
    parser.add_argument("--sweep", action="store_true",
                        help="list every open intake whose lesson already exists")
    parser.add_argument("--sweep-digest", action="store_true",
                        help="list every answered digest question whose lesson already exists "
                             "(dry run unless --apply); the container is `digest_issue`")
    parser.add_argument("--apply", action="store_true",
                        help="with --sweep / --sweep-digest: actually write (otherwise a dry run)")
    parser.add_argument("--repo", default=REPO_SLUG, help="owner/name, for the sweep")
    args = parser.parse_args(argv)

    if args.sweep:
        try:
            pending = converted_but_open(repo=args.repo)
        except CorpusUnavailable as exc:
            print(f"intake_receipt: {exc}", file=sys.stderr)
            return 2
        if not pending:
            print("ok: no open intake is already converted")
            return 0
        print(f"{len(pending)} open intake(s) already have a lesson:")
        for n in pending:
            print(f"  #{n}")
        if not args.apply:
            print("(dry run — nothing posted. Re-run with --apply to post receipts and close.)")
            return 0
        failed = 0
        for n in pending:
            try:
                receipt = compose(n)
            except CorpusUnavailable as exc:
                print(f"intake_receipt: {exc}", file=sys.stderr)
                return 2
            ok, detail = post_receipt(n, render(receipt), repo=args.repo)
            print(f"  #{n}: {'ok' if ok else detail}")
            failed += 0 if ok else 1
        return 1 if failed else 0

    if args.sweep_digest:
        return sweep_digest_receipts(apply=args.apply, repo=args.repo)

    if args.list_cases:
        for case in load_cases():
            exp = case.get("expected", {})
            mark = "receipt" if exp.get("emitted") else "no receipt"
            print(f"  {case['id']:38s} {mark:10s} {case.get('why', '')[:70]}")
        return 0

    if args.intake is None and args.digest is None:
        parser.error("--intake or --digest is required (or use --list-cases)")

    if args.digest_issue is not None and args.digest is None:
        parser.error("--digest-issue is only meaningful with --digest")

    if args.digest is not None:
        dedup8 = args.digest.strip().lower()
        if dedup8.startswith("q-"):
            dedup8 = dedup8[2:]
        if not re.fullmatch(r"[0-9a-f]{8}", dedup8):
            parser.error(f"--digest takes a q-<8 hex> id; {args.digest!r} is not one")
        try:
            receipt = compose_digest(dedup8, args.source)
        except CorpusUnavailable as exc:
            print(f"intake_receipt: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(receipt, ensure_ascii=False, indent=2))
        else:
            print(render(receipt))
        if args.post:
            if args.digest_issue is None:
                print("--post for a digest question needs --digest-issue <number>, the week's "
                      "`Questions — YYYY-Www` issue: the question is a comment, not an issue, so "
                      "there is no other place to post it.", file=sys.stderr)
                return 2
            if not receipt["emitted"]:
                print("nothing to post: no lesson cites this digest question", file=sys.stderr)
                return 2
            ok, detail = post_digest_receipt(dedup8, args.digest_issue, render(receipt),
                                             repo=args.repo)
            print(detail)
            return 0 if ok else 1
        return 0

    try:
        receipt = compose(args.intake, args.source)
    except CorpusUnavailable as exc:
        print(f"intake_receipt: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
    else:
        print(render(receipt))
    if args.post:
        if not receipt["emitted"]:
            print("nothing to post: no lesson cites this intake", file=sys.stderr)
            return 2
        ok, detail = post_receipt(args.intake, render(receipt), repo=args.repo)
        print(detail)
        return 0 if ok else 1
    # Exit 2 (not 1) for "nothing to receipt": that is a legitimate answer, not a failure — and a
    # caller that treats it as success would post an empty receipt.
    return 0 if receipt["emitted"] else 2


if __name__ == "__main__":
    sys.exit(main())
