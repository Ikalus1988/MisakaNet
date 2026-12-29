#!/usr/bin/env python3
"""Server-side lesson gate parity — stage 2 prerequisite 5, isolated first step.

Decision: ``docs/maintainer/decision-2026-12-27-d1-sole-source.md`` ("阶段 2 进门前置" item 5:
"门禁服务端化 parity"). This module is the server-callable verdict function for one candidate
lesson (path + bytes), built by **reusing** the existing CI rules rather than copying them:

* ``structure``         — ``lesson_gate.validate_lesson_text`` (same rules/messages as CI; ``[warn]``
                          lines map to status ``warn`` and never block, everything else is blocking);
* ``injection``         — ``injection_scan.scan_text``; high severity blocks, medium is advisory;
* ``secrets``           — ``check_published_secrets.scan_text``; any finding blocks, metadata only;
* ``redaction``         — ``intake_redact.redact_text`` is advisory only (never blocks, matching the
                          intake-side contract — it is an ingress transform, not a rejection rule);
* ``provenance_offline`` — offline subset of ``check_provenance`` (placeholder URL shape, exempt URL
                          shape, tier 2a "E2/E3 claims no citation at all"). It never calls
                          ``resolve``/``_http``/urllib and never touches the network;
* ``provenance_network`` — fixed status ``requires_review_job``: URL resolution is a network
                          operation and belongs to an asynchronous review job, never to the
                          synchronous blocking verdict;
* ``ci_only_unported``  — the shell regex in ``.github/workflows/lesson-security.yml`` (dangling
                          shell commands outside code blocks) is intentionally not ported here.

This isolated module is **not wired** to ``scripts/d1_revisions.py`` or any production endpoint yet;
it makes no network calls and spawns no ``git`` subprocess. Caller supplies ``context`` explicitly:

    {
        "repo": Path,              # checkout/data root (default: REPO)
        "existing": bool,          # file already exists on base branch (default: False)
        "corpus_root": Path|None,  # root containing `lessons/` (or the lessons tree itself)
        "offline": True,           # always evaluated offline; kept for forward-compatible context
        "vocabulary": optional,    # explicit public-vocabulary set or {"corpus": [...],
                                   #   "allowlist": [...]}; default reads repo/data/public-vocabulary.json
    }

Fail-closed: when a required input is unavailable (no ``corpus_root``, unreadable
``data/domains.json`` / ``data/public-vocabulary.json`` / ``data/provenance-baseline.json``), the
affected gate returns ``fail`` with a blocking reason instead of silently passing.
"""
from __future__ import annotations

import json
from pathlib import Path

try:  # `python3 scripts/lesson_gate_server.py` puts scripts/ first on sys.path …
    from scripts import check_provenance, check_published_secrets, injection_scan, intake_redact, lesson_gate
except ImportError:  # … `import scripts.lesson_gate_server` puts the repo root there instead.
    import check_provenance  # type: ignore[no-redef]
    import check_published_secrets  # type: ignore[no-redef]
    import injection_scan  # type: ignore[no-redef]
    import intake_redact  # type: ignore[no-redef]
    import lesson_gate  # type: ignore[no-redef]

REPO = Path(__file__).resolve().parent.parent

GATE_NAMES = (
    "structure",
    "injection",
    "secrets",
    "redaction",
    "provenance_offline",
    "provenance_network",
    "ci_only_unported",
)

# Planner-on-owner ruling C (2026-12-29): callers need to tell hard failures from quality failures
# the owner may override with a recorded reason. Every gate result carries one of these categories,
# and the reason list is split so an approval path can never accidentally override a hard failure.
NON_OVERRIDABLE = "non_overridable"
OVERRIDEABLE = "overrideable"
NON_BLOCKING = "non_blocking"
REQUIRES_REVIEW_JOB = "requires_review_job"
CI_ONLY_UNPORTED = "ci_only_unported"


def _gate(status: str, blocking: bool, reasons: list[str], *,
          non_overridable: list[str] | None = None,
          overrideable: list[str] | None = None,
          category: str | None = None) -> dict:
    hard = list(non_overridable or [])
    soft = list(overrideable or [])
    if category is None:
        if hard:
            category = NON_OVERRIDABLE
        elif soft:
            category = OVERRIDEABLE
        elif status == "requires_review_job":
            category = REQUIRES_REVIEW_JOB
        else:
            category = NON_BLOCKING
    return {
        "status": status,
        "blocking": blocking,
        "category": category,
        "reasons": reasons,
        "non_overridable": hard,
        "overrideable": soft,
    }


# These structure findings are admission/safety/integrity failures: the candidate cannot be
# published unchanged. Other non-[warn] structure findings are quality rules the owner may
# override with an audit-logged reason (Planner ruling C). Fail-closed config and gate crashes
# always stay in the non-overridable bucket.
_STRUCTURE_NON_OVERRIDABLE_MARKERS = (
    "fail-closed:",
    "gate error:",
    "a lesson must live in",
    "is not a lesson directory",
    "frontmatter is not valid",
    "frontmatter did not parse",
    "missing required field:",
    "title must be a string",
    "tags must be a list",
    "status must be one of",
    "evidence_level must be one of",
    "is not in the canonical vocabulary",
    "duplicate title:",
    "is already claimed by",
    "command name(s) the public corpus has never used",
    "evidence_ref",
    "supersedes",
)


def _structure_error_is_non_overridable(message: str) -> bool:
    return any(marker in message for marker in _STRUCTURE_NON_OVERRIDABLE_MARKERS)


def _normalize_context(context: dict | None) -> dict:
    ctx = {
        "repo": REPO,
        "existing": False,
        "corpus_root": None,
        "offline": True,
        "vocabulary": None,
    }
    if context:
        ctx.update(context)
    repo = Path(ctx["repo"]) if ctx.get("repo") is not None else REPO
    corpus_root = ctx.get("corpus_root")
    return {
        "repo": repo,
        "existing": bool(ctx.get("existing", False)),
        "corpus_root": Path(corpus_root) if corpus_root is not None else None,
        "offline": ctx.get("offline", True),
        "vocabulary": ctx.get("vocabulary"),
    }


def _load_vocabulary(repo: Path, explicit) -> set[str] | None:
    """Explicit context vocabulary or ``repo/data/public-vocabulary.json`` — no fallback, no git."""
    if explicit is not None:
        if isinstance(explicit, dict):
            vocab = set(explicit.get("corpus") or []) | set(explicit.get("allowlist") or [])
        elif isinstance(explicit, (set, frozenset, list, tuple)):
            vocab = set(explicit)
        else:
            return None
        return vocab or None
    path = repo / "data" / "public-vocabulary.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    vocab = set(data.get("corpus") or []) | set(data.get("allowlist") or [])
    return vocab or None


def _domains_available(repo: Path) -> bool:
    path = repo / "data" / "domains.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    return isinstance(data, dict) and isinstance(data.get("canonical"), list) and bool(data["canonical"])


def _load_baseline(repo: Path) -> dict | None:
    path = repo / "data" / "provenance-baseline.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if not isinstance(data.get("known_dead"), list) or not isinstance(data.get("exempt_urls"), list):
        return None
    return data


def _resolve_corpus_lessons(corpus_root: Path | None) -> Path | None:
    """Return the ``lessons/`` directory to scan, or None when the corpus is unavailable."""
    if corpus_root is None or not corpus_root.is_dir():
        return None
    nested = corpus_root / "lessons"
    if nested.is_dir():
        return nested
    if any((corpus_root / sub).is_dir() for sub in lesson_gate.ACTIVE_LESSON_SUBDIRS):
        return corpus_root
    return None


def _evaluate_structure(path: str, text: str, repo: Path, existing: bool,
                        vocabulary: set[str] | None, corpus_lessons: Path | None) -> dict:
    config: list[str] = []
    if not _domains_available(repo):
        config.append(
            f"fail-closed: {repo / 'data' / 'domains.json'} is missing or unreadable — "
            "cannot validate the domain vocabulary")
    if vocabulary is None:
        config.append(
            f"fail-closed: {repo / 'data' / 'public-vocabulary.json'} is missing or unreadable — "
            "cannot check command names for the public surface")
    if corpus_lessons is None:
        config.append(
            "fail-closed: context.corpus_root was not provided (or has no lessons/ tree) — "
            "cannot check duplicate title/intake/similarity against the corpus")
    effective_corpus = corpus_lessons if corpus_lessons is not None else repo / "__missing_corpus__"
    try:
        errors = lesson_gate.validate_lesson_text(
            Path(path), text, repo=repo, existing=existing,
            vocabulary=vocabulary, use_git=False,
            allow_vocabulary_fallback=False, corpus_lessons=effective_corpus,
        )
    except Exception as exc:  # noqa: BLE001 — fail closed, never silently pass a gate crash
        config.append(f"gate error: {type(exc).__name__}: {exc}")
        errors = []
    hard = [e for e in errors if not e.startswith("[warn]")]
    warns = [e for e in errors if e.startswith("[warn]")]
    non_over = list(config)
    override = []
    for error in hard:
        if _structure_error_is_non_overridable(error):
            non_over.append(error)
        else:
            override.append(error)
    if non_over:
        return _gate(
            "fail", True, non_over + override + warns,
            non_overridable=non_over, overrideable=override,
        )
    if override:
        return _gate("fail", True, override + warns,
                     non_overridable=[], overrideable=override)
    if warns:
        return _gate("warn", False, warns)
    return _gate("pass", False, [])


def _evaluate_injection(path: str, text: str) -> dict:
    try:
        findings = injection_scan.scan_text(text, source=path)
    except Exception as exc:  # noqa: BLE001
        return _gate("fail", True, [f"gate error: {type(exc).__name__}: {exc}"],
                     non_overridable=[f"gate error: {type(exc).__name__}: {exc}"])
    reasons = [
        f"{finding['severity']} {finding['rule']} at line {finding['line']}"
        for finding in findings
    ]
    if injection_scan.has_high(findings):
        return _gate("fail", True, reasons, non_overridable=reasons)
    if findings:
        return _gate("warn", False, reasons)
    return _gate("pass", False, [])


def _evaluate_secrets(text: str) -> dict:
    try:
        findings = check_published_secrets.scan_text(text)
    except Exception as exc:  # noqa: BLE001
        return _gate("fail", True, [f"gate error: {type(exc).__name__}: {exc}"],
                     non_overridable=[f"gate error: {type(exc).__name__}: {exc}"])
    if findings:
        reasons = [f"line {number}: {kind}" for number, kind in findings]
        return _gate("fail", True, reasons, non_overridable=reasons)
    return _gate("pass", False, [])


def _evaluate_redaction(text: str) -> dict:
    try:
        # Keep the whole text so truncation itself is not mistaken for redaction.
        redacted = intake_redact.redact_text(text, max_length=max(len(text), 2000))
    except Exception as exc:  # noqa: BLE001 — advisory gate: report, never block
        return _gate("warn", False, [f"redaction check error: {type(exc).__name__}: {exc}"])
    if redacted != text:
        return _gate("warn", False, ["redaction would change the text (advisory only; not blocking)"])
    return _gate("pass", False, [])


def _offline_provenance_rows(path: Path, text: str) -> list[dict]:
    """Mirror ``check_provenance.scan(..., fetcher=None)`` without reading the candidate file."""
    fm = check_provenance.frontmatter(text)
    if not fm:
        return []
    level = check_provenance.evidence_level(fm)
    rel = check_provenance.rel_to_repo(path)
    cited = check_provenance.citations(fm)
    declared = check_provenance.declares_citation(fm)
    rows: list[dict] = []
    for url in cited:
        verdict = check_provenance.classify(url)
        if verdict in ("exempt", "placeholder"):
            status, detail = verdict, ""
        else:
            status, detail = "unknown", "offline"
        rows.append({
            "lesson": rel, "url": url, "status": status, "detail": detail,
            "evidence_level": level, "declared": declared,
        })
    if not cited:
        rows.append({
            "lesson": rel, "url": "", "status": "none", "detail": "",
            "evidence_level": level, "declared": declared,
        })
    return rows


def _evaluate_provenance_offline(path: str, text: str, repo: Path, existing: bool) -> dict:
    config: list[str] = []
    baseline = _load_baseline(repo)
    if baseline is None:
        config.append(
            f"fail-closed: {repo / 'data' / 'provenance-baseline.json'} is missing, unreadable, "
            "or not a valid baseline")
        baseline = {"known_dead": [], "exempt_urls": []}
    try:
        path_obj = Path(path)
        rows = _offline_provenance_rows(path_obj, text)
        strict_new = set() if existing else {check_provenance.rel_to_repo(path_obj)}
        failures, advisories = check_provenance.evaluate(rows, baseline, strict_new)
    except Exception as exc:  # noqa: BLE001
        reason = f"gate error: {type(exc).__name__}: {exc}"
        return _gate("fail", True, config + [reason], non_overridable=config + [reason])
    non_over = list(config)
    override = []
    for failure in failures:
        if ("source is a placeholder, not a citation" in failure
                or "claims evidence_level" in failure):
            override.append(failure)
        else:
            non_over.append(failure)
    if non_over or override:
        return _gate("fail", True, non_over + override + advisories,
                     non_overridable=non_over, overrideable=override)
    if advisories:
        return _gate("warn", False, advisories)
    return _gate("pass", False, [])


def evaluate_candidate(path: str, text: str, *, context: dict | None = None) -> dict:
    """Evaluate one candidate lesson and return a deterministic verdict structure.

    See the module docstring for the ``context`` contract and the fail-closed semantics. ``path``
    is used for layout/duplicate checks and attribution; the candidate's bytes are always the
    supplied ``text`` (the file need not exist on disk).
    """
    ctx = _normalize_context(context)
    repo = ctx["repo"]
    existing = ctx["existing"]
    path_str = str(path)
    vocabulary = _load_vocabulary(repo, ctx["vocabulary"])
    corpus_lessons = _resolve_corpus_lessons(ctx["corpus_root"])

    gates = {
        "structure": _evaluate_structure(path_str, text, repo, existing, vocabulary, corpus_lessons),
        "injection": _evaluate_injection(path_str, text),
        "secrets": _evaluate_secrets(text),
        "redaction": _evaluate_redaction(text),
        "provenance_offline": _evaluate_provenance_offline(path_str, text, repo, existing),
        "provenance_network": _gate(
            "requires_review_job", False,
            ["network resolution of cited sources is deferred to the review job (requires_review_job)"],
            category=REQUIRES_REVIEW_JOB,
        ),
        # Documented deliberately: the CI-only dangling-shell-command regex is not a server gate.
        "ci_only_unported": _gate(
            "not_applicable", False,
            ["shell regex from lesson-security.yml is ci_only_unported; retired when lessons/ PRs close"],
            category=CI_ONLY_UNPORTED,
        ),
    }
    blocking = any(gate["blocking"] for gate in gates.values())
    non_overridable_gates = [
        name for name, gate in gates.items() if gate["non_overridable"]
    ]
    overrideable_gates = [
        name for name, gate in gates.items() if gate["overrideable"]
    ]
    return {
        "path": path_str,
        "verdict": "fail" if blocking else "pass",
        "blocking": blocking,
        "non_overridable": bool(non_overridable_gates),
        "overrideable": bool(overrideable_gates),
        "non_overridable_gates": non_overridable_gates,
        "overrideable_gates": overrideable_gates,
        "gate_categories": {name: gate["category"] for name, gate in gates.items()},
        "gates": gates,
    }


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("usage: lesson_gate_server.py <lesson-path>", file=sys.stderr)
        sys.exit(2)
    target = Path(sys.argv[1])
    result = evaluate_candidate(
        str(target), target.read_text(encoding="utf-8", errors="replace"))
    # CLI output deliberately carries no candidate-derived values (gate reasons, statuses and
    # paths can reflect candidate text); only a constant verdict word and the exit code are
    # emitted, so nothing sensitive from the candidate can reach stdout (CodeQL clear-text logging).
    if result["blocking"]:
        print("lesson_gate_server: fail")
        sys.exit(1)
    print("lesson_gate_server: pass")
