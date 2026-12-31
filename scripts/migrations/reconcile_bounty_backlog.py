#!/usr/bin/env python3
"""Offline, read-only reconciliation for the open ``bounty`` backlog (D7 Batch 3).

This script never mutates GitHub state. It takes an issue snapshot (or, only when no
snapshot is supplied, one read-only ``gh issue list`` call) and an offline lessons index,
then reports:

* which open ``bounty`` issues are also ``ready`` (Batch 2 overlap) or guarded;
* which already have a lesson citing them explicitly (strong evidence);
* which merely look similar to an existing lesson (weak clue, never "covered");
* which are uncovered;
* deterministic duplicate candidate clusters derived from boilerplate-stripped text and
  complete-linkage (every pair in a cluster must meet the similarity threshold).

Coverage evidence is deliberately split in two tiers:

* ``explicit_citation`` -- lesson metadata (``provenance.issue`` / ``source_issue`` /
  ``intake``) or the lesson title/summary names this issue via ``#N`` / ``intake-N``.
  Cross-repository references such as ``other/repo#N`` do not match.
* ``similarity_candidate`` -- normalized title+label token Jaccard at or above the
  similarity threshold. This is only a lead for a human; it is never classified as
  already covered.
* ``uncovered`` -- neither of the above.

Exit codes: ``0`` report produced (including an empty backlog); ``2`` invalid input or
argument. Offline ``--issues`` + ``--lessons-index`` mode makes zero subprocess and zero
network calls.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path ...
    from console_utf8 import force_utf8_streams
except ImportError:  # ... `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams  # type: ignore[no-redef]

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
def _default_lessons_index() -> Path:
    snapshot = os.environ.get("MISAKANET_D1_CORPUS_DIR")
    if snapshot and (Path(snapshot) / "lessons.json").is_file():
        return Path(snapshot) / "lessons.json"
    return REPO_ROOT / "data" / "lessons.json"


DEFAULT_LESSONS_INDEX = _default_lessons_index()
REPO_SLUG = os.environ.get("GITHUB_REPOSITORY") or "Ikalus1988/MisakaNet"

BOUNTY_LABEL = "bounty"
READY_LABEL = "ready"
GUARD_LABELS = frozenset({"keep", "decision", "needs-human-review", "do-not-merge"})
QUESTION_FAMILY_LABELS = frozenset({"question", "type:question", "needs-answer"})

DEFAULT_CLUSTER_THRESHOLD = 0.55
DEFAULT_SIMILARITY_THRESHOLD = 0.45

#: Prefix (after boilerplate stripping) used for duplicate clustering tokens.
BODY_PREFIX_CHARS = 1200
#: Stripped issues with fewer meaningful tokens than this do not participate in clustering.
MIN_CLUSTER_TOKENS = 3
#: Upper bound on similarity candidates retained per issue (sorted best-first).
MAX_SIMILARITY_CANDIDATES = 10

_CJK = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_WORD_RE = re.compile(r"[a-z0-9]+")
_CJK_RUN_RE = re.compile(f"[{_CJK}]+")
_HASH_REF_RE = re.compile(r"#(\d+)\b")
_URL_REF_RE = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)\b", re.I)
_INTAKE_REF_RE = re.compile(r"(?i)(?<![\w-])intake[-_#]?\s*(\d+)\b")
_PATH_PREFIX_RE = re.compile(r"([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)$")
_DIGITS_RE = re.compile(r"^\d+$")

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_DETAILS_RE = re.compile(r"<details\b[^>]*>.*?</details\s*>", re.I | re.S)
_SUB_TAG_RE = re.compile(r"<sub\b[^>]*>.*?</sub\s*>", re.I | re.S)
_BOUNTY_PREFIX_RE = re.compile(r"(?i)\[\s*bounty\s*\]")
_BOUNTY_TEMPLATE_PHRASE_RE = re.compile(
    r"(?i)\banswer(?:\s+the)?\s+\d+\s+linked\s+question\(s\)"
)
_BOUNTY_CONTEXT_PARAGRAPH_RE = re.compile(
    r"These intakes ask about something no lesson covers\..*?saw the failure\.", re.S
)
_CONTEXT_HEADING_RE = re.compile(r"(?mi)^#{1,3}[ \t]*Context[ \t]*$")
_TEMPLATE_SECTION_RE = re.compile(
    r"(?ms)^#{1,3}[ \t]*(?:"
    r"Deliverable"
    r"|How your answer reaches readers"
    r"|MANDATORY ACCEPTANCE CRITERIA[^\n]*"
    r"|Acceptance Criteria"
    r"|What the reward is[^\n]*"
    r"|Optional:[^\n]*lesson"
    r"|Closes"
    r"|How to claim"
    r")[ \t]*(?:\r?\n|$).*?(?=^#{1,3}[ \t]|\Z)"
)

_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is", "it",
    "of", "on", "or", "that", "the", "this", "to", "with",
})

GUARDED_ACTION = "DO NOT auto-close (guarded/question-protected)"


# ── input helpers ────────────────────────────────────────────────────────────────────────────────

def labels_of(issue: dict) -> set[str]:
    """Label names from either ``gh`` dict-shaped labels or a string list; never raises."""
    raw = issue.get("labels")
    if not isinstance(raw, list):
        return set()
    out: set[str] = set()
    for item in raw:
        if isinstance(item, dict):
            name = item.get("name")
        elif isinstance(item, str):
            name = item
        else:
            continue
        if isinstance(name, str):
            name = name.strip()
            if name:
                out.add(name)
    return out


def _number_of(issue: dict) -> int | None:
    raw = issue.get("number")
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        number = raw
    elif isinstance(raw, str) and _DIGITS_RE.match(raw.strip()):
        number = int(raw.strip())
    else:
        return None
    return number if number > 0 else None


def _url_of(issue: dict) -> str:
    for key in ("url", "html_url"):
        value = issue.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _is_pull_request(issue: dict) -> bool:
    if issue.get("pull_request") not in (None, False, {}):
        return True
    if issue.get("isPullRequest") is True or issue.get("is_pull_request") is True:
        return True
    return False


def _parse_json_or_jsonl(text: str):
    """Parse a whole JSON document, or newline-delimited JSON objects."""
    stripped = text.strip()
    if not stripped:
        raise ValueError("empty JSON input")
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        rows = []
        for lineno, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON on line {lineno}: {exc.msg}") from exc
        return rows


def load_issue_rows(path: str | None) -> tuple[list, bool]:
    """Return raw issue rows and whether they came from an offline snapshot."""
    if path is not None:
        p = Path(path)
        text = p.read_text(encoding="utf-8")
        data = _parse_json_or_jsonl(text)
        if isinstance(data, dict) and isinstance(data.get("issues"), list):
            data = data["issues"]
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise ValueError("issues input must be a JSON list, JSONL, or an object with an 'issues' list")
        return data, True

    proc = subprocess.run(
        [
            "gh", "issue", "list",
            "--repo", REPO_SLUG,
            "--state", "open",
            "--limit", "1000",
            "--json", "number,title,labels,state,body,url",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[:300] or "gh issue list failed")
    if not proc.stdout.strip():
        raise RuntimeError("gh issue list returned empty output")
    data = json.loads(proc.stdout)
    if not isinstance(data, list):
        raise ValueError("gh issue list did not return a JSON list")
    return data, False


def normalize_issues(rows: list) -> tuple[list[dict], dict]:
    """Normalize raw rows, skipping PRs, non-dicts, invalid numbers, closed, non-bounty."""
    skipped = {
        "non_dict": 0,
        "pull_request": 0,
        "invalid_number": 0,
        "closed": 0,
        "non_bounty": 0,
    }
    issues: list[dict] = []
    for raw in rows:
        if not isinstance(raw, dict):
            skipped["non_dict"] += 1
            continue
        if _is_pull_request(raw):
            skipped["pull_request"] += 1
            continue
        number = _number_of(raw)
        if number is None:
            skipped["invalid_number"] += 1
            continue
        state = raw.get("state")
        if isinstance(state, str) and state.strip().lower() == "closed":
            skipped["closed"] += 1
            continue
        if isinstance(state, str) and state.strip() and state.strip().lower() != "open":
            skipped["closed"] += 1
            continue
        labels = labels_of(raw)
        if BOUNTY_LABEL not in labels:
            skipped["non_bounty"] += 1
            continue
        title = raw.get("title")
        body = raw.get("body")
        issues.append({
            "number": number,
            "title": title.strip() if isinstance(title, str) else "",
            "body": body if isinstance(body, str) else "",
            "labels": sorted(labels),
            "url": _url_of(raw),
        })
    issues.sort(key=lambda item: item["number"])
    return issues, skipped


def load_lessons(path: Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("lessons"), list):
        data = data["lessons"]
    if not isinstance(data, list):
        raise ValueError("lessons index must be a JSON list or an object with a 'lessons' list")
    lessons = []
    for raw in data:
        if isinstance(raw, dict):
            lessons.append(raw)
    return lessons


# ── tokenization / similarity ────────────────────────────────────────────────────────────────────

def tokenize(text: str, *, drop_stopwords: bool = False) -> set[str]:
    """Normalized tokens: ASCII words plus CJK bigrams (single CJK run = one token)."""
    if not text:
        return set()
    expanded = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    lowered = expanded.lower()
    tokens: set[str] = set()
    for word in _WORD_RE.findall(lowered):
        if drop_stopwords and word in _STOPWORDS:
            continue
        tokens.add(word)
    for run in _CJK_RUN_RE.findall(lowered):
        if len(run) == 1:
            tokens.add(run)
        else:
            for i in range(len(run) - 1):
                tokens.add(run[i:i + 2])
    return tokens


def jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    union = left | right
    if not union:
        return 0.0
    return len(left & right) / len(union)


def _issue_label_tokens(labels: list[str]) -> set[str]:
    tokens: set[str] = set()
    for label in labels:
        tokens |= tokenize(label, drop_stopwords=True)
    return tokens


def _lesson_title_tokens(lesson: dict) -> set[str]:
    title = lesson.get("title")
    parts = [title if isinstance(title, str) else ""]
    tags = lesson.get("tags")
    if isinstance(tags, list):
        parts.extend(tag for tag in tags if isinstance(tag, str))
    elif isinstance(tags, str):
        parts.append(tags)
    return tokenize(" ".join(parts), drop_stopwords=True)


def strip_bounty_boilerplate(title: str, body: str) -> str:
    """Strip question-autopilot bounty boilerplate while keeping semantic content.

    Removes HTML comments, Opire ``<details>`` blocks, the ``[Bounty]`` prefix and
    ``answer N linked question(s)`` template phrase, template section headings and the
    shared ``These intakes ... saw the failure.`` paragraph. The topic words and linked
    question list lines remain, so clustering compares what a bounty actually asks.
    """
    parts = []
    for raw in (title or "", body or ""):
        text = raw if isinstance(raw, str) else ""
        text = _HTML_COMMENT_RE.sub(" ", text)
        text = _DETAILS_RE.sub(" ", text)
        text = _SUB_TAG_RE.sub(" ", text)
        text = _TEMPLATE_SECTION_RE.sub(" ", text)
        text = _CONTEXT_HEADING_RE.sub(" ", text)
        text = _BOUNTY_CONTEXT_PARAGRAPH_RE.sub(" ", text)
        text = _BOUNTY_TEMPLATE_PHRASE_RE.sub(" ", text)
        text = _BOUNTY_PREFIX_RE.sub(" ", text)
        parts.append(text)
    return re.sub(r"[ \t]+", " ", "\n".join(parts)).strip()


def _cluster_text_tokens(issue: dict) -> set[str]:
    title = issue.get("title") if isinstance(issue.get("title"), str) else ""
    body = issue.get("body") if isinstance(issue.get("body"), str) else ""
    cleaned = strip_bounty_boilerplate(title, body)
    return tokenize(cleaned[:BODY_PREFIX_CHARS], drop_stopwords=True)


# ── explicit citation evidence ───────────────────────────────────────────────────────────────────

def _hash_refs(text: str) -> set[int]:
    refs: set[int] = set()
    for match in _HASH_REF_RE.finditer(text):
        prefix = text[:match.start()]
        path_match = _PATH_PREFIX_RE.search(prefix)
        if path_match:
            repo = path_match.group(1).lower()
            if "/" in repo and repo != REPO_SLUG.lower():
                continue
        refs.add(int(match.group(1)))
    return refs


def _text_refs(text: str) -> set[int]:
    if not text:
        return set()
    refs = _hash_refs(text)
    refs |= {int(m.group(1)) for m in _INTAKE_REF_RE.finditer(text)}
    for match in _URL_REF_RE.finditer(text):
        repo = match.group(1).lower()
        if repo == REPO_SLUG.lower():
            refs.add(int(match.group(2)))
    return refs


def _metadata_refs(value) -> set[int]:
    refs: set[int] = set()
    if value is None or isinstance(value, bool):
        return refs
    if isinstance(value, int):
        if value > 0:
            refs.add(value)
        return refs
    if isinstance(value, (list, tuple, set)):
        for item in value:
            refs |= _metadata_refs(item)
        return refs
    if isinstance(value, dict):
        for item in value.values():
            refs |= _metadata_refs(item)
        return refs
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return refs
        if _DIGITS_RE.match(text):
            number = int(text)
            if number > 0:
                refs.add(number)
            return refs
        return _text_refs(text)
    return refs


def explicit_citation_numbers(lesson: dict) -> set[int]:
    """Issue numbers explicitly cited by a lesson's metadata, title, or summary."""
    refs: set[int] = set()
    provenance = lesson.get("provenance")
    if isinstance(provenance, dict):
        for key in ("issue", "issues", "source_issue", "intake", "intakes"):
            if key in provenance:
                refs |= _metadata_refs(provenance[key])
    elif provenance is not None:
        refs |= _metadata_refs(provenance)
    for key in ("source_issue", "issue", "issues", "intake", "intakes"):
        if key in lesson:
            refs |= _metadata_refs(lesson[key])
    for key in ("title", "summary", "summary_plain"):
        value = lesson.get(key)
        if isinstance(value, str):
            refs |= _text_refs(value)
    return refs


def _lesson_id(lesson: dict, index: int) -> str:
    for key in ("id", "path", "url", "title"):
        value = lesson.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return f"lesson-{index}"


# ── duplicate clustering ─────────────────────────────────────────────────────────────────────────

class UnionFind:
    """Deterministic disjoint-set over integer issue numbers."""

    def __init__(self, items: list[int]):
        self.parent = {item: item for item in items}

    def find(self, item: int) -> int:
        root = item
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[item] != item:
            nxt = self.parent[item]
            self.parent[item] = root
            item = nxt
        return root

    def union(self, left: int, right: int) -> None:
        root_l, root_r = self.find(left), self.find(right)
        if root_l == root_r:
            return
        if root_l <= root_r:
            self.parent[root_r] = root_l
        else:
            self.parent[root_l] = root_r


def duplicate_clusters(issues: list[dict], threshold: float) -> list[dict]:
    """Deterministic complete-linkage duplicate clusters over boilerplate-stripped text.

    Every pair inside a cluster must be at least ``threshold`` similar; a chain of
    pairwise-similar unrelated issues can no longer collapse into one giant cluster.
    Merges are chosen deterministically by smallest issue numbers.
    """
    ordered = sorted(issues, key=lambda item: item["number"])
    tokens = {item["number"]: _cluster_text_tokens(item) for item in ordered}
    titles = {item["number"]: item["title"] for item in ordered}
    eligible = [
        item["number"] for item in ordered
        if len(tokens[item["number"]]) >= MIN_CLUSTER_TOKENS
    ]
    similarities: dict[tuple[int, int], float] = {}
    for i, left in enumerate(eligible):
        for right in eligible[i + 1:]:
            similarities[(left, right)] = jaccard(tokens[left], tokens[right])

    def _pair_score(left: int, right: int) -> float:
        return similarities[(left, right)] if left < right else similarities[(right, left)]

    groups: list[list[int]] = [[number] for number in eligible]
    while True:
        best = None
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                left, right = groups[i], groups[j]
                cross = min(_pair_score(a, b) for a in left for b in right)
                if cross < threshold:
                    continue
                key = (min(left), min(right))
                if best is None or key < best[0]:
                    best = (key, i, j)
        if best is None:
            break
        _, i, j = best
        groups[i] = sorted(groups[i] + groups[j])
        del groups[j]

    clusters = []
    for members in groups:
        if len(members) < 2:
            continue
        members = sorted(members)
        sims = [
            _pair_score(members[i], members[j])
            for i in range(len(members))
            for j in range(i + 1, len(members))
        ]
        clusters.append({
            "canonical_number": members[0],
            "numbers": members,
            "size": len(members),
            "min_similarity": round(min(sims), 4),
            "max_similarity": round(max(sims), 4),
            "titles": [titles[n] for n in members],
        })
    clusters.sort(key=lambda cluster: cluster["canonical_number"])
    return clusters


# ── analysis ─────────────────────────────────────────────────────────────────────────────────────

def analyze(
    raw_rows: list,
    lessons: list[dict],
    *,
    cluster_threshold: float = DEFAULT_CLUSTER_THRESHOLD,
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    dry_run: bool = False,
    offline_issues: bool = True,
) -> dict:
    issues, skipped = normalize_issues(raw_rows)

    lesson_prepared = []
    for index, lesson in enumerate(lessons):
        lesson_prepared.append({
            "id": _lesson_id(lesson, index),
            "refs": explicit_citation_numbers(lesson),
            "tokens": _lesson_title_tokens(lesson),
        })

    report_issues = []
    coverage_counts = {"explicit_citation": 0, "similarity_candidate": 0, "uncovered": 0}
    for issue in issues:
        number = issue["number"]
        label_set = set(issue["labels"])
        guarded = bool(label_set & (GUARD_LABELS | QUESTION_FAMILY_LABELS))
        also_ready = READY_LABEL in label_set

        explicit_ids = sorted(
            (entry["id"] for entry in lesson_prepared if number in entry["refs"])
        )
        issue_tokens = tokenize(issue["title"], drop_stopwords=True) | _issue_label_tokens(issue["labels"])
        similarity_matches = []
        for entry in lesson_prepared:
            score = jaccard(issue_tokens, entry["tokens"])
            if score >= similarity_threshold:
                similarity_matches.append({
                    "lesson": entry["id"],
                    "similarity": round(score, 4),
                })
        similarity_matches.sort(key=lambda item: (-item["similarity"], item["lesson"]))
        similarity_matches = similarity_matches[:MAX_SIMILARITY_CANDIDATES]

        if explicit_ids:
            coverage = "explicit_citation"
        elif similarity_matches:
            coverage = "similarity_candidate"
        else:
            coverage = "uncovered"
        coverage_counts[coverage] += 1

        if guarded:
            suggested_action = GUARDED_ACTION
        elif coverage == "explicit_citation":
            suggested_action = "review explicit citation and close manually if satisfied"
        elif coverage == "similarity_candidate":
            suggested_action = "manual review only: similarity candidate is not coverage evidence"
        else:
            suggested_action = "uncovered: keep open for bounty work"

        report_issues.append({
            "number": number,
            "title": issue["title"],
            "url": issue["url"],
            "labels": issue["labels"],
            "also_ready": also_ready,
            "guarded": guarded,
            "coverage": coverage,
            "explicit_citations": explicit_ids,
            "similarity_candidates": similarity_matches,
            "suggested_action": suggested_action,
        })

    clusters = duplicate_clusters(issues, cluster_threshold)
    return {
        "summary": {
            "open_bounty": len(report_issues),
            "also_ready": sum(1 for item in report_issues if item["also_ready"]),
            "guarded": sum(1 for item in report_issues if item["guarded"]),
            "coverage": coverage_counts,
            "duplicate_clusters": len(clusters),
            "skipped": skipped,
        },
        "thresholds": {
            "cluster": cluster_threshold,
            "similarity": similarity_threshold,
        },
        "mode": {
            "dry_run": bool(dry_run),
            "issues_source": "snapshot" if offline_issues else "gh_readonly",
        },
        "issues": report_issues,
        "duplicate_clusters": clusters,
    }


def render_text(report: dict) -> str:
    summary = report["summary"]
    cov = summary["coverage"]
    lines = [
        "Bounty backlog reconciliation (read-only, offline-friendly)",
        f"Open bounty issues: {summary['open_bounty']} "
        f"(also_ready={summary['also_ready']}, guarded={summary['guarded']})",
        f"Coverage: explicit_citation={cov['explicit_citation']}, "
        f"similarity_candidate={cov['similarity_candidate']}, uncovered={cov['uncovered']}",
        f"Duplicate clusters: {summary['duplicate_clusters']}",
        f"Thresholds: cluster={report['thresholds']['cluster']}, "
        f"similarity={report['thresholds']['similarity']}",
        "",
    ]
    if not report["issues"]:
        lines.append("No open bounty issues matched.")
        return "\n".join(lines) + "\n"

    lines.append("Issues:")
    for item in report["issues"]:
        flags = []
        if item["also_ready"]:
            flags.append("ready")
        if item["guarded"]:
            flags.append("guarded")
        flag_text = f" [{', '.join(flags)}]" if flags else ""
        lines.append(
            f"- #{item['number']} {item['coverage']}{flag_text} {item['title']}"
        )
        if item["explicit_citations"]:
            lines.append(f"    explicit citations: {', '.join(item['explicit_citations'])}")
        if item["similarity_candidates"]:
            leads = ", ".join(
                f"{m['lesson']}({m['similarity']:.2f})" for m in item["similarity_candidates"]
            )
            lines.append(f"    similarity leads: {leads}")
        lines.append(f"    action: {item['suggested_action']}")
    if report["duplicate_clusters"]:
        lines.append("")
        lines.append("Duplicate clusters:")
        for cluster in report["duplicate_clusters"]:
            numbers = ", ".join(f"#{n}" for n in cluster["numbers"])
            lines.append(
                f"- canonical #{cluster['canonical_number']}: {numbers} "
                f"(min_similarity={cluster['min_similarity']:.4f}, "
                f"max_similarity={cluster['max_similarity']:.4f})"
            )
    return "\n".join(lines) + "\n"


# ── CLI ──────────────────────────────────────────────────────────────────────────────────────────

def _validate_threshold(name: str, raw: str) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number in (0, 1], got {raw!r}") from exc
    if not math.isfinite(value) or value <= 0.0 or value > 1.0:
        raise ValueError(f"{name} must be in (0, 1], got {raw!r}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline, read-only reconciliation of open bounty issues: coverage evidence "
            "(explicit citations vs weak similarity leads) and duplicate candidate clusters."
        )
    )
    parser.add_argument("--issues", metavar="PATH",
                        help="Offline issue snapshot (JSON or JSONL). When omitted, uses one read-only gh list call.")
    parser.add_argument("--lessons-index", metavar="PATH", default=str(DEFAULT_LESSONS_INDEX),
                        help="Offline lessons index JSON (default: data/lessons.json).")
    parser.add_argument("--cluster-threshold", default=str(DEFAULT_CLUSTER_THRESHOLD),
                        help="Jaccard threshold in (0, 1] for duplicate clustering (default 0.55).")
    parser.add_argument("--similarity-threshold", default=str(DEFAULT_SIMILARITY_THRESHOLD),
                        help="Jaccard threshold in (0, 1] for similarity leads (default 0.45).")
    parser.add_argument("--dry-run", action="store_true",
                        help="Explicit no-op; this script never mutates remote state.")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    parser.add_argument("--out", metavar="PATH", default=None,
                        help="Write report to PATH instead of stdout.")
    return parser


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        cluster_threshold = _validate_threshold("--cluster-threshold", args.cluster_threshold)
        similarity_threshold = _validate_threshold("--similarity-threshold", args.similarity_threshold)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        rows, offline_issues = load_issue_rows(args.issues)
        lessons = load_lessons(Path(args.lessons_index))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = analyze(
        rows,
        lessons,
        cluster_threshold=cluster_threshold,
        similarity_threshold=similarity_threshold,
        dry_run=args.dry_run,
        offline_issues=offline_issues,
    )

    output = (
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.json
        else render_text(report)
    )
    if args.out:
        try:
            Path(args.out).write_text(output, encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot write --out file: {exc}", file=sys.stderr)
            return 2
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
