#!/usr/bin/env python3
"""Lesson Quality Gate — structural validation for new lesson contributions (issue #889).

Validates lesson Markdown files against the quality gate checklist:
  - Required frontmatter fields: title, domain, tags, status, evidence_level
  - Minimum content length: 100 chars (excluding frontmatter)
  - No duplicate titles (against all existing lessons)
  - One intake, one lesson: no two lessons may claim the same `provenance.issue`
  - Domain must be in the canonical vocabulary (data/domains.json)
  - Tags validated for format (1-10 unique strings, min 2 chars)
  - status ∈ {active, archived, draft, published, stale, superseded} — this list is
    restated from VALID_STATUS below; tests/test_lesson_status_vocabulary.py fails if
    the two disagree. Do not add a status here without adding it there.
  - evidence_level ∈ {E0..E4}
  - Structured fields for NEW lessons (issue #1783): summary_plain, trigger, verify

Usage:
    python3 scripts/lesson_gate.py lessons/contrib/foo.md          # validate one (new lesson: strict)
    python3 scripts/lesson_gate.py lessons/a.md lessons/b.md       # validate many
    python3 scripts/lesson_gate.py --existing lessons/x.md         # existing file touched by PR (advisory)
    python3 scripts/lesson_gate.py --all                           # validate all lessons
    python3 scripts/lesson_gate.py --json <file>                   # JSON report

Exit code: 0 = all pass, 1 = any file failed.
Existing files (--existing) are advisory: legacy gaps surface as warnings,
only NEW files are hard-gated against the current schema (#1506).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LESSONS_DIR = REPO / "lessons"
DOCS_DOMAINS = REPO / "docs" / "domains"

VALID_STATUS = {"published", "draft", "archived", "active", "stale", "superseded"}
VALID_EVIDENCE = {"E0", "E1", "E2", "E3", "E4"}
MIN_CONTENT_CHARS = 100
MIN_TITLE_CHARS = 4
MAX_TITLE_CHARS = 120
MIN_TAG_CHARS = 2
MAX_TAGS = 10

# Lesson directories that count as real contributions (not templates/archive).
ACTIVE_LESSON_SUBDIRS = {"core", "contrib", "en"}

FM_RE = re.compile(r"^---\s*\n(.*?)\n---", re.DOTALL)


# ── Parsing ─────────────────────────────────────────────────────────
def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Return (frontmatter_dict, content_without_frontmatter).

    Supports JSON (legacy) and YAML (2026-08+ convention) frontmatter, plus
    the JSON+provenance legacy quirk via raw_decode.
    """
    m = FM_RE.match(text)
    if not m:
        return {}, text
    raw = m.group(1).strip()
    try:
        fm = json.JSONDecoder().raw_decode(raw)[0]
        if isinstance(fm, dict):
            return fm, text[m.end():]
    except json.JSONDecodeError:
        pass
    try:
        import yaml
        fm = yaml.safe_load(raw)
        if isinstance(fm, dict):
            return fm, text[m.end():]
    except Exception:
        pass
    return {}, text[m.end():]


# ── Field validators ────────────────────────────────────────────────
def frontmatter_diagnostic(text: str) -> str | None:
    """Why the block that *is* there failed to parse, or None if it parsed (or is absent).

    `parse_frontmatter` swallows the loader's error and returns `{}`, which makes "this YAML is
    broken" indistinguishable from "there is no frontmatter" — and the gate then reports
    `missing required field: title` for a file whose third line is `title: ...`.

    Measured on PR #2293 (2026-09-26), a bounty submission whose frontmatter reads

        fixes: [#2255, #2259, #2283]

    `#` starts a YAML comment, so the block fails to load and every field is reported missing. The
    contributor's only signal pointed at fields that were already correct: a gate whose error text
    sends you to fix the wrong thing is a gate that costs a round trip per contributor.
    """
    m = FM_RE.match(text)
    if not m:
        return None
    raw = m.group(1).strip()
    # The block parses if either loader accepts it — mirror parse_frontmatter exactly, so this can
    # only fire on the case it is about.
    try:
        if isinstance(json.JSONDecoder().raw_decode(raw)[0], dict):
            return None
    except json.JSONDecodeError:
        pass
    try:
        import yaml
        parsed = yaml.safe_load(raw)
    except Exception as exc:  # noqa: BLE001 — the message *is* the product here
        return (f"frontmatter is not valid YAML: {type(exc).__name__}: {exc} "
                f"— the block is there but nothing can read it, which is why the fields below are "
                f"reported missing. Check values that need quoting (a bare `#`, `:`, `[`, `{{`, or a "
                f"leading `*`), then re-run")
    if parsed is None or not isinstance(parsed, dict):
        return (f"frontmatter did not parse as a mapping: got {type(parsed).__name__} "
                f"({str(parsed)[:60]!r}) — a lesson's block must be `key: value` pairs")
    return None


def validate_required(fm: dict) -> list[str]:
    errors = []
    for field in ("title", "domain", "tags", "status"):
        if field not in fm or fm[field] in (None, ""):
            errors.append(f"missing required field: {field}")
    # Accept either top-level evidence_level or provenance.evidence
    has_evidence = (
        fm.get("evidence_level") not in (None, "")
        or (isinstance(fm.get("provenance"), dict) and fm["provenance"].get("evidence") not in (None, ""))
    )
    if not has_evidence:
        errors.append("missing required field: evidence_level (or provenance.evidence)")
    return errors


def validate_title(title) -> list[str]:
    if not isinstance(title, str):
        return ["title must be a string"]
    errors = []
    if len(title) < MIN_TITLE_CHARS:
        errors.append(f"title too short ({len(title)} < {MIN_TITLE_CHARS} chars)")
    if len(title) > MAX_TITLE_CHARS:
        errors.append(f"title too long ({len(title)} > {MAX_TITLE_CHARS} chars)")
    return errors


def validate_tags(tags) -> list[str]:
    if not isinstance(tags, list):
        return ["tags must be a list"]
    if len(tags) < 1:
        return ["tags must have at least 1 tag"]
    if len(tags) > MAX_TAGS:
        return [f"tags exceed {MAX_TAGS} tags"]
    if len(set(tags)) != len(tags):
        return ["tags must be unique"]
    short = [t for t in tags if not (isinstance(t, str) and len(t) >= MIN_TAG_CHARS)]
    if short:
        return [f"tags must be strings of >= {MIN_TAG_CHARS} chars: {short[:3]}"]
    return []


def validate_status(status) -> list[str]:
    if status not in VALID_STATUS:
        return [f"status must be one of {sorted(VALID_STATUS)}, got {status!r}"]
    return []


def validate_evidence(evidence_level) -> list[str]:
    if evidence_level not in VALID_EVIDENCE:
        return [f"evidence_level must be one of {sorted(VALID_EVIDENCE)}, got {evidence_level!r}"]
    return []


# Evidence refs format: repro:URL, ci:URL, issue:#NNNN, commit:SHA
_EVIDENCE_REF_RE = re.compile(
    r"^(repro|ci|issue|commit):(.+)$",
    re.IGNORECASE,
)


def validate_evidence_refs(refs) -> list[str]:
    """Validate evidence_refs format.

    Supported formats:
    - repro:https://... (reproduction log)
    - ci:https://.../actions/runs/... (CI run)
    - issue:#1234 (GitHub issue)
    - commit:<sha> (git commit)
    """
    if not isinstance(refs, list):
        return ["evidence_refs must be a list"]
    errors = []
    for ref in refs:
        if not isinstance(ref, str):
            errors.append(f"evidence_ref must be a string, got {type(ref).__name__}")
            continue
        ref = ref.strip()
        if not ref:
            continue
        m = _EVIDENCE_REF_RE.match(ref)
        if not m:
            errors.append(
                f"evidence_ref format invalid: {ref!r}"
                f" (expected repro:URL, ci:URL, issue:#NNNN, or commit:SHA)"
            )
            continue
        kind, value = m.group(1).lower(), m.group(2).strip()
        if kind == "issue" and not re.match(r"^#\d+$", value):
            errors.append(f"issue ref must be #NNNN, got {value!r}")
        elif kind == "commit" and not re.match(r"^[0-9a-f]{7,40}$", value, re.IGNORECASE):
            errors.append(f"commit ref must be 7-40 hex chars, got {value!r}")
        elif kind in ("repro", "ci") and not value.startswith(("http://", "https://")):
            errors.append(f"{kind} ref must be a URL, got {value!r}")
    return errors


# ── Required sections for *new* lessons (2026-09-13) ────────────────
# A file that stopped after "## Problem" (23 lines, ending mid-sentence) passed this
# gate into review (PR #1656, from one of the zero-bounty tasks), because the only
# structural rule was a 100-character floor. New lessons must now carry the four
# sections the corpus is built on; files that already exist on the base branch keep the
# advisory path, since legacy gaps are not this PR's debt (see validate_file's docstring).
# ── Public surface (2026-10-28) ─────────────────────────────────────────────
# A lesson is public forever, and the agent that writes one cannot know what is internal about its
# own environment: measured on intake #3983, an agent described its employer's internal platform and
# its private CLI in plain prose, with no credential anywhere for the redaction rules to catch, and
# no reference for what "internal" meant. So the gate does not ask. It checks the one mechanical
# question available — **has the public corpus ever used this command name?** — against
# `data/public-vocabulary.json`, which `scripts/export_public_vocabulary.py` derives from the corpus
# and whose `allowlist` is the human-asserted escape hatch ("this new tool is public") in one line.
#
# Two accepted answers when a name is unknown:
#   * add it to the allowlist — a reviewable diff that says "public";
#   * declare `public_analogue:` in the frontmatter — "this thing is internal, here is the public
#     equivalent a reader can actually use", which is what the lesson should teach instead.
# An internal name belongs in neither: it belongs rewritten.
COMMAND_TOKEN_RE = re.compile(r"[a-z][a-z0-9._+-]{1,39}")
# A token ending in a file extension is a path, not a command. Without this the gate flagged
# `dco-check.yml`, `conftest.py` and `test_push_preflight.py` — every lesson that writes a filename
# in prose. Measured on the corpus after the flag rule was removed: this was the class that came
# back, and it is separable by shape rather than by vocabulary.
FILE_EXTENSION_RE = re.compile(
    r"\.(?:ya?ml|py|md|js|mjs|cjs|ts|tsx|jsx|json|sh|bash|toml|ini|cfg|txt|log|lock|env|sql|html|css)$",
    re.I,
)
SURFACE_TOKEN_RE = re.compile(r"^[a-z][a-z0-9._+-]{1,39}$")
# Lookahead, not `\s+word`: a consuming match eats the token after the command, which is exactly how
# the worker's first version counted `zetaqx` once in a text that used it three times.
SURFACE_FOLLOW_RE = re.compile(r"\b([a-z][a-z0-9._+-]{1,39})(?=\s+(?:[a-z]{2,}|-{1,2}[a-z]))", re.I)
#: Word-forming prefixes that make a hyphenated token an adjective rather than a program name.
#: Closed on purpose: every entry here is a prefix no CLI is named after, and a token this list
#: does not cover still reaches the vocabulary check like any other name.
_PROSE_PREFIX_RE = re.compile(r"^(?:pre|non|un|semi|anti|post|multi|sub|inter|intra|auto|micro|macro|co|de|re|mis|over|under)-")
SHELL_FENCE_RE = re.compile(r"```(?:bash|sh|shell|zsh|console|shell-session|powershell|ps1)\n([\s\S]*?)```", re.I)
INLINE_RE = re.compile(r"`([^`\n]{1,160})`")
PROMPT_RE = re.compile(r"^\s*\$\s+(\S+)", re.M)
#: Sentence boundary for the bare-mention repetition count. Newlines included: these reports write one
#: sentence per line often enough that a line is a reasonable unit, and the derived fields are not in
#: the counted text at all (see `command_surface_identifiers`).
_SENTENCE_RE = re.compile(r"(?<=[.!?。！？;；])\s+|\n+")

# **Measured, not guessed.** The first version of this check read every fenced block and every
# inline span as a command; run over the 651-lesson corpus it flagged **182 lessons (28%)**, and the
# hits were overwhelmingly *code*, not commands: `case1`, `normalizerow`, `sqlite_constraint_unique`,
# `readstoredindex` (variables in a JS snippet), `conftest.py`, `dco-check.yml` (filenames), `e1`,
# `e3`. A gate that red-lights a quarter of the corpus for writing code is a gate people learn to
# route around, so the extractor now demands evidence that a span is a command:
#
#   * a fenced block counts only when it declares a shell dialect — ```bash / ```sh / ```console;
#   * an inline span counts only when it has arguments (two words) or is a `$` invocation, because
#     `\`e1\`` is an identifier and `\`pytest -q\`` is a command;
#   * a bare mention counts only when the token is followed by a **flag** somewhere, which is the
#     one shape prose does not accidentally produce.
def _surface_head(raw: str) -> str | None:
    head = str(raw or "").strip().removeprefix("$").strip().split(" ")[0].lower()
    return head if SURFACE_TOKEN_RE.match(head) else None


#: A span that is a units row or a SQL predicate is data, not an invocation. Both shapes reach
#: `_is_command_span` because they contain spaces, and both were being read as a command name:
#:
#: * `Tm [Nm],Nm [rpm],T0 [Nm],L10 [h],L10 [year]` → the "command" `tm` (intake #5844, a torque/life
#:   table in a FANUC report);
#: * `ship_weight IS NOT NULL AND ship_time IS NULL` → `ship_weight` (intake #5158, a SQL predicate).
#:
#: Deliberately narrower than "contains an operator". A first attempt rejected any span containing
#: `=`, `<`, `>`, `≈` or a bracketed run, which also threw out `curl -H "a=b"`, `python - <<'EOF'`,
#: `UPDATE … SET col=?` and `RUN <prog>` — 70 of 1,207 lessons changed what they were checked for,
#: and 87 names stopped being checked at all, most of them real private identifiers
#: (`apisessionagenterror`, `authorizenaviappkey`). Widening the gate to unblock six intakes is the
#: wrong trade; these two shapes are unambiguous and were measured at **zero** impact on the corpus.
_UNITS_ROW = re.compile(r"^\$?\s*[A-Za-z_][\w.]*\s*\[[^\]]*\]\s*,")
_SQL_NULL_PREDICATE = re.compile(r"\bIS\s+(?:NOT\s+)?NULL\b", re.IGNORECASE)

#: Four more shapes that are data, each measured separately over the 1,226-lesson corpus before being
#: added (2026-11-28). The tests pin the *shape* of each; the numbers below are what the corpus said.
#:
#:   units_cell  `Tm [Nm]` (a single table cell, no comma — #5844's inline form)
#:               corpus: **0** lessons changed, 0 names lost → unblocks intake #5844
#:   cmp         `total == 0`, `role === 'assistant'`, `sys.platform == "win32"`
#:               corpus: 14 lessons, 16 names — every one a predicate head, none a CLI → #4737
#:   approx      `vy ≈ -190`
#:               corpus: 0 lessons changed → #5893
#:   alarm_code  `MEMO-128 parameters are different`, `OPTN-007 Unauthorized: …`
#:               corpus: 6 lessons, 6 names — all FANUC/robot alarm codes → #3943, #5036
#:
#: **A bare `KEY = value` rule is still deliberately not here.** Rejecting *any* assignment
#: (`process_mode = Node.PROCESS_MODE_DISABLED`, #5895) costs 48 lessons changed / 51 names dropped
#: that the allowlist does not cover (`apisessionagenterror`, `authorizenaviappkey`, `avail_frames`, …)
#: — exactly the private identifiers this check exists to catch — so that wider trade stays rejected.
#: What *is* here (2026-12-24, #5860) are the two shapes whose right-hand side is unambiguously a value
#: rather than a command: a quoted string literal and a single function call. Measured over 1,382
#: lessons: string 5 lessons / 4 names (`cache`, `model_provider`, `output`, `rename_all`), call 4
#: lessons / 6 names (`bs`, `expected_total`, `slot_frames`, …) — every one a config key or code
#: variable, none a private CLI. `process_mode = Node.PROCESS_MODE_DISABLED` (an enum member, not a
#: call) therefore still counts as a command until its span is rewritten.
_UNITS_CELL = re.compile(r"^\$?\s*[A-Za-z_][\w.]*\s*\[[^\]]*\]\s*$")
_COMPARISON = re.compile(
    r"^\$?\s*[A-Za-z_][\w.\[\]]*\s*(?:===|!==|==|!=)\s*"
    r"(?:\"[^\"]*\"|'[^']*'|-?\d+(?:\.\d+)?|true|false|null|undefined|nil)\s*$")
_APPROXIMATION = re.compile(r"^\$?\s*[A-Za-z_][\w.\[\]]*\s*[≈⇒]\s*-?\S")
#: An alarm/error code at line start followed by prose. Deliberately requires the numeric part and a
#: space: `MEMO-128 parameters…` is a code, while `mico issue rerun` is a command and `rustup toolchain`
#: has no digits.
_ALARM_CODE = re.compile(
    r"^\$?\s*(?:[A-Z][A-Z0-9]{1,9}-\d{2,4}|[A-Z]{2,6}\d{2,4})\s+[A-Za-z]")

#: Two *narrow* assignment shapes and two status-line shapes (2026-12-24, #5860). The bare
#: `KEY = value` rule stays rejected (see the measured trade above); these match only a right-hand side
#: that cannot be a command invocation, plus log/status lines that carry no shell shape at all.
#: Measured over 1,382 lessons before landing: 12 lessons changed / 13 names, every one a config key,
#: a code variable or a common word (`cache`, `bs`, `output`, `rename_all`, `web`, `access`, …).
_STRING_ASSIGNMENT = re.compile(
    r'^\$?\s*[A-Za-z_][\w.\[\]]*\s*=\s*(?:"[^"]*"|\'[^\']*\')\s*$')
_FUNCTION_CALL_ASSIGNMENT = re.compile(
    r"^\$?\s*[A-Za-z_][\w.\[\]]*\s*=\s*[A-Za-z_][\w.]*\([^()]*\)\s*$")

#: A log/status line, not an invocation: `scheduled task auto-resume failed`, `Access is denied`,
#: `GnuTLS recv error`. Plain words only — no flag (`-x`), no shell metacharacter — ending in a status
#: word. `auto-resume failed` (a hyphenated head) is the two-word form.
_STATUS_WORDS = (
    r"(?:failed|failure|error|errors|success|succeeded|ok|timeout|refused|denied|aborted|unavailable)")
_STATUS_LINE = re.compile(
    r"^\$?\s*[A-Za-z][A-Za-z0-9_-]*(?:\s+[A-Za-z][A-Za-z0-9_-]*)+\s+" + _STATUS_WORDS + r"\s*$",
    re.IGNORECASE)
_COMPOUND_STATUS = re.compile(
    r"^\$?\s*[a-z][a-z0-9]*(?:-[a-z0-9]+)+\s+" + _STATUS_WORDS + r"\s*$", re.IGNORECASE)

#: The data shapes, in one place so a reader can see the whole set and a test can assert it.
_DATA_SPAN_PATTERNS = (
    _UNITS_ROW,
    _UNITS_CELL,
    _SQL_NULL_PREDICATE,
    _COMPARISON,
    _APPROXIMATION,
    _ALARM_CODE,
    _STRING_ASSIGNMENT,
    _FUNCTION_CALL_ASSIGNMENT,
    _STATUS_LINE,
    _COMPOUND_STATUS,
)


def _is_command_span(span: str) -> bool:
    text = span.strip()
    if text.startswith("$ "):
        return True
    if any(pattern.search(text) for pattern in _DATA_SPAN_PATTERNS):
        return False
    return len(text.split()) >= 2


def command_surface_identifiers(text: str, *, prose_source: str | None = None) -> list[str]:
    """The command names a text uses, with the evidence each one carries.

    `prose_source` is where the *bare-mention repetition* is counted, when that is not the whole
    `text`. `validate_public_surface` passes the lesson's body: the frontmatter's `title`,
    `summary_plain` and `trigger` are the conversion pipeline's copies of the body's first sentence,
    so counting them as repetitions measured the pipeline, not the author. Measured 2026-11-23: 18 of
    the 29 intake candidates the gate refused were refused **only** by this path — `checked-in`,
    `task-list`, `exhaust`, `arrival`, `vacancy`, `trials` — because one sentence became three
    occurrences once the converter wrote it into three fields. Every name carrying real evidence (code
    span, shell fence, prompt) stayed caught, including the four private keys in #5525
    (`requires_openai_auth`, `model_provider`, `remote_control`, `select_source`).
    """
    found: set[str] = set()
    body = str(text or "")
    prose = body if prose_source is None else str(prose_source or "")
    for match in INLINE_RE.finditer(body):
        if _is_command_span(match.group(1)):
            head = _surface_head(match.group(1))
            if head:
                found.add(head)
    for block in SHELL_FENCE_RE.finditer(body):
        for line in block.group(1).split("\n"):
            if line.strip():
                head = _surface_head(line)
                if head:
                    found.add(head)
    for match in PROMPT_RE.finditer(body):
        head = _surface_head(match.group(1))
        if head:
            found.add(head)

    # A bare mention needs repetition before it counts. **Not a flag**: the motivating case,
    # `mico issue rerun`, has no flag anywhere — requiring one would have been a rule that passes
    # exactly the submission it was written for. Prose is filtered by the vocabulary instead, which
    # is the right division of labour: `the` and `agent` repeat too, and both are corpus words.
    # The count is over sentences in `prose` (the author's text), not over `text` (which also holds the
    # derived fields); see the docstring.
    # The 2026-12-28 robot-forum burst showed the heuristic flagging ordinary prose: `Yaskawa
    # YRC1000` / `PVAR value` / `synchronised motion` repeated in three sentences were treated as a
    # command named `yaskawa` / `pvar` / `synchronised` — 45 otherwise complete intakes were refused
    # by the batch precheck alone. Command names are written lowercase, and a prose command mention
    # starts a sentence (`mico login …`); a Capitalised model/vendor or a lowercase adjective in the
    # middle of a sentence is not command-position evidence. Code evidence (inline span, shell fence,
    # prompt) is unaffected above. Measured across the corpus: 921 lessons change only by no longer
    # emitting words already in the vocabulary; exactly one unknown name stops being flagged
    # (`uygulamasında`, a Turkish word in a lesson).
    occurrences: dict[str, int] = {}
    sentence_initial: set[str] = set()
    for sentence in _SENTENCE_RE.split(prose):
        words = sentence.strip().split()
        first = words[0].strip('"\'`.,;:!?()[]{}*，。！？；：、').lower() if words else ""
        here: set[str] = set()
        for match in SURFACE_FOLLOW_RE.finditer(sentence):
            raw = match.group(1)
            token = raw.lower()
            if FILE_EXTENSION_RE.search(token):
                continue
            # "a pre-converted frame cache" is prose, not a CLI. A command with a hyphen in it is
            # almost always written as a code span or in a fence — those paths are checked above and
            # keep their evidence. Measured 2026-11-02: the bare-mention path flagged `pre-converted`
            # in a lesson whose only real name was `webm`.
            if _PROSE_PREFIX_RE.match(token):
                continue
            # A bare mention must be lowercase as written: `Yaskawa` / `PVAR` / `KRC4` are names and
            # codes, not command invocations.
            if raw != token:
                continue
            if token == first:
                sentence_initial.add(token)
            here.add(token)
        for token in here:
            occurrences[token] = occurrences.get(token, 0) + 1
    for token, count in occurrences.items():
        if count >= 3 and token in sentence_initial:
            found.add(token)
    return sorted(found)


_PUBLIC_VOCAB_CACHE: dict[tuple[str, bool], set[str] | None] = {}


def load_public_vocabulary(repo: Path = REPO, base: bool = False) -> set[str] | None:
    """The corpus vocabulary plus the allowlist. `None` means unavailable (cannot judge).

    **Read from the base ref, not from the working tree**, whenever a base exists. The vocabulary is
    derived from the corpus, so a PR that adds a lesson and regenerates the export would otherwise
    have written its own words into the answer key: `mico` would be "known" because the lesson that
    needed checking said it. Reading the base copy means the gate asks "did the corpus *already*
    know this word", which is the only form of the question with teeth.
    """
    # Memoised: `--all` walks 651 lessons, and the base copy is read with `git show` — without this
    # the gate spawned 651 subprocesses and took over ten minutes.
    cache_key = (str(repo), base)
    if cache_key in _PUBLIC_VOCAB_CACHE:
        return _PUBLIC_VOCAB_CACHE[cache_key]
    # The two halves are read from **different** places, and the asymmetry is the point:
    #
    #   `corpus`    — generated from the lessons, so it must come from the base ref. Reading it from
    #                 the working tree would let a PR write its own words into the answer key.
    #   `allowlist` — hand-edited by the author of *this* change ("this word is public"). Reading it
    #                 from the base ref makes the escape hatch unusable: the assertion lands in the
    #                 same diff that needs it, and the gate would refuse that diff forever. Measured
    #                 2026-10-29 on the first lesson converted from an intake, where six public terms
    #                 had to be allowlisted and the gate kept reading the old list.
    working_allowlist: set[str] = set()
    try:
        working = json.loads((repo / "data" / "public-vocabulary.json").read_text(encoding="utf-8"))
        working_allowlist = set(working.get("allowlist") or [])
    except Exception:                                    # noqa: BLE001 — absent is an empty allowlist
        working_allowlist = set()

    data = None
    if base:
        # `sys.modules.get`, not `sys.modules[__name__]`: a caller that loads this file by path
        # (importlib, a test sandbox) may never register the module, and the bare lookup raised
        # KeyError before any vocabulary check ran — the gate crashed on the input it was there
        # to judge (2026-10-31, `test_lesson_source_contract.py`).
        ref = _base_ref(repo) if hasattr(sys.modules.get(__name__), "_base_ref") else None
        if ref:
            try:
                import subprocess
                blob = subprocess.run(
                    ["git", "show", f"{ref}:data/public-vocabulary.json"],
                    cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                )
                if blob.returncode == 0:
                    data = json.loads(blob.stdout)
            except Exception:                            # noqa: BLE001 — fall back to the file
                data = None
    if data is None:
        # The vocabulary is a property of the corpus, not of the directory a test built: fall back to
        # this checkout's copy when `repo` is a fixture tree. Without the fallback, every test that
        # assembles a lesson in `tmp_path` would get "cannot check" instead of a real verdict.
        for candidate in (repo / "data" / "public-vocabulary.json",
                          REPO / "data" / "public-vocabulary.json"):
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
                break
            except Exception:                            # noqa: BLE001 — try the next location
                continue
        if data is None:
            return None
    vocab = set(data.get("corpus") or []) | set(data.get("allowlist") or []) | working_allowlist
    resolved = vocab or None
    _PUBLIC_VOCAB_CACHE[cache_key] = resolved
    return resolved


def unknown_surface_names(text: str, vocabulary: set[str] | None,
                        *, prose_source: str | None = None) -> list[str]:
    if not vocabulary:
        return []
    unknown = []
    for token in command_surface_identifiers(text, prose_source=prose_source):
        if token in vocabulary or token.split(".")[0] in vocabulary:
            continue
        unknown.append(token)
    return unknown


def _lesson_body(text: str) -> str:
    """Everything after the closing frontmatter fence; the whole text when there is no frontmatter."""
    if not text.startswith("---"):
        return text
    end = text.find("\n---", 3)
    return text[end + 4:] if end != -1 else text


def validate_public_surface(fm: dict, text: str, repo: Path = REPO, *,
                            vocabulary: set[str] | None = None,
                            use_git: bool = True,
                            allow_fallback: bool = True) -> list[str]:
    """Fail when a lesson teaches a command name the public corpus has never seen.

    Silence is the failure mode: an unlisted internal CLI reads as ordinary documentation to every
    later reader, and nothing in this repository would ever notice it again.

    `vocabulary` lets a server caller pass the already-loaded corpus vocabulary explicitly (the
    default path reads it from git/base refs); `allow_fallback=False` makes an absent vocabulary a
    caller-visible warning instead of falling back to a checkout's copy.
    """
    if str(fm.get("public_analogue") or "").strip():
        return []
    if vocabulary is None:
        if not allow_fallback:
            return ["[warn] public-vocabulary.json missing — cannot check command names for public surface"]
        vocabulary = load_public_vocabulary(repo, base=use_git)
    if vocabulary is None:
        return ["[warn] public-vocabulary.json missing — cannot check command names for public surface"]
    unknown = unknown_surface_names(text, vocabulary, prose_source=_lesson_body(text))
    if not unknown:
        return []
    listed = ", ".join(f"`{token}`" for token in unknown[:6])
    more = f" (+{len(unknown) - 6} more)" if len(unknown) > 6 else ""
    return [
        f"command name(s) the public corpus has never used: {listed}{more}. "
        "If they are public tools, add them to the `allowlist` in data/public-vocabulary.json; "
        "if any is a private or company-internal name, rewrite the lesson generically and declare "
        "`public_analogue:` in the frontmatter naming the public equivalent a reader can use."
    ]


REQUIRED_SECTIONS = (
    ("Problem", ("problem", "问题", "描述")),
    ("Root Cause", ("root cause", "根因", "原因", "why")),
    ("Solution", ("solution", "fix", "修复", "解法", "方案", "resolution", "workaround")),
    ("Verification", ("verification", "verify", "验证")),
)
MIN_NEW_LESSON_CHARS = 400


def section_is_empty(body: str) -> bool:
    """True when a section heading has nothing a reader can use under it.

    Deliberately not a length rule: "something breaks" is short and complete, and a threshold would
    have rejected it (it did, at 20 characters, and an existing test caught that within minutes).
    The two shapes that are actually empty are a section with nothing under it, and one whose only
    content is a fence opener — which is exactly what a truncated conversion produces (`## Fix`
    followed by "```bash" and then the next heading).
    """
    stripped = body.strip()
    if not stripped:
        return True
    # Drop fence markers; a section that was only a fence opener has nothing left.
    remainder = [line for line in stripped.splitlines()
                 if line.strip() and not re.match(r"^\s*(?:```|~~~)\S*\s*$", line)]
    return not remainder


def _sections_outside_fences(content: str) -> list[tuple[int, str, str]]:
    """(level, heading, body) for every heading **outside** a code fence.

    A section's body runs to the next heading of the same or a shallower level, so `## Fix`
    followed by `### Steps` keeps the steps: a sub-heading is content, not the end of the section.
    Level matters for the emptiness check; `validate_sections` ignores it and only asks whether a
    heading of each kind exists.

    Fences are tracked because a shell comment is a line that starts with `#`: reading one as a
    heading truncates the section above it. That is not hypothetical — it is how the intake
    converter lost a complete `Fix` on 2026-11-02, and the same mistake in this file's first
    version of `validate_section_content` then reported the section it had just cut as empty.
    """
    lines = content.split("\n")
    headings: list[tuple[int, int, str]] = []  # (line index, level, heading)
    in_fence = False
    for index, line in enumerate(lines):
        if re.match(r"^\s*(?:```|~~~)", line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^(#{1,6})\s*([^\n]+)$", line)
        if match:
            headings.append((index, len(match.group(1)), match.group(2).strip()))
    sections: list[tuple[int, str, str]] = []
    for position, (index, level, heading) in enumerate(headings):
        if level not in (2, 3):
            continue
        end = len(lines)
        for later_index, later_level, _ in headings[position + 1:]:
            if later_level <= level:
                end = later_index
                break
        sections.append((level, heading, "\n".join(lines[index + 1:end]).strip()))
    return sections


def validate_section_content(content: str) -> list[str]:
    """Names of the standard sections that exist but are effectively empty.

    A heading is not a section. Measured 2026-11-02: the intake converter cut a `Fix` section at
    the first `#` line inside a bash fence, so a complete lesson was written with `## Fix` followed
    immediately by `## Verification`, and the gate passed it — the section was present, so
    `validate_sections` had nothing to say. The lesson could not be acted on, which is the one thing
    the section list exists to prevent.
    """
    empty = []
    for label, aliases in REQUIRED_SECTIONS:
        for _level, heading, body in _sections_outside_fences(content):
            lowered = heading.lower()
            if not any(lowered.startswith(alias) for alias in aliases):
                continue
            if section_is_empty(body):
                empty.append(label)
            break
    return empty


def validate_sections(content: str) -> list[str]:
    """Names of the standard lesson sections missing from `content`."""
    headings = [heading.lower() for _level, heading, _body in _sections_outside_fences(content)]
    missing = []
    for label, aliases in REQUIRED_SECTIONS:
        if not any(alias in heading for heading in headings for alias in aliases):
            missing.append(label)
    return missing


#: Han, kana and hangul. One of these carries roughly what two or three Latin characters carry, so
#: a character count that treats them as equal measures alphabet, not information.
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def content_weight(content: str) -> int:
    """Length in "Latin-character equivalents": CJK counts double.

    The 400-character floor on new lessons exists so a lesson has enough substance to act on.
    Counted in raw characters it also rejected complete Chinese lessons: measured 2026-11-02, eight
    of ten submissions in one batch failed at 350-390 characters while carrying Problem / Root
    Cause / Fix / Verification in full — and the playbook forbids padding to fit a number. Weighting
    CJK at 2 keeps the floor where it bites (a 200-character Chinese stub is still refused at ~370)
    and stops punishing a script for being compact.
    """
    text = content.strip()
    return len(text) + len(_CJK_RE.findall(text))


def validate_content_len(content: str, minimum: int = MIN_CONTENT_CHARS) -> bool:
    return content_weight(content) >= minimum


# ── Structured fields for *new* lessons (issue #1783) ───────────────
# Three optional frontmatter fields with three different jobs:
#
#   summary_plain  one plain-language sentence for a non-technical reader (≤120 chars)
#   trigger        the short, matchable condition that should make an agent search
#                  ("pip install timeout behind proxy", not a whole-sentence question)
#   verify         a checkable pass/fail criterion
#
# Optional in the schema, required of a lesson that *enters* the corpus: the corpus is
# indexed by error text and keywords, so a whole-sentence Chinese question retrieves
# nothing, and a field that is optional for everybody is a field nobody fills in.
#
# Which tier a file gets is #1506's split — strict for added files, advisory for files
# that already exist — with one addition: a maintainer running the CLI by hand has
# nobody to tell it which files are new, so `structured_field_tier` asks git whether
# the path is already on the base branch (the same question CI answers with
# `git diff --diff-filter=A`, see .github/workflows/lesson-gate.yml). Every other rule
# keeps the caller's `existing` verdict exactly as before: only this rule is tiered
# here, so a lesson that passes today and is modified still passes.
STRUCTURED_FIELDS = ("summary_plain", "trigger", "verify")
STRUCTURED_FIELD_LIMITS = {"summary_plain": 120, "trigger": 160, "verify": 200}
STRUCTURED_HINT = "see lessons/TEMPLATE.md (可选结构化字段)"

# Base branches a standalone CLI run is classified against, most likely first. CI
# checks out the full history (`fetch-depth: 0`), so origin/main resolves there too.
BASE_BRANCH_REFS = ("origin/main", "origin/master", "main", "master", "origin/HEAD")


def missing_structured_fields(fm: dict) -> list[str]:
    """Names of the structured fields the frontmatter does not carry.

    Only genuinely absent fields. A field that is present but holds a mapping is *not* missing,
    and saying so sent a contributor looking for a field they had already written: PR #2662 has
    `verify:` with `command:`/`expected:` under it, and the gate reported "missing structured
    field: verify" while `malformed_structured_fields` — which could have named the real problem —
    skipped it. Wrong-typed fields are now reported there, where the message can be specific.
    """
    return [
        field for field in STRUCTURED_FIELDS
        if field not in fm or (isinstance(fm[field], str) and not fm[field].strip())
    ]


def malformed_structured_fields(fm: dict) -> list[str]:
    """Findings for fields that *are* set but unusable (wrong type, too long, multi-line)."""
    findings = []
    for field in STRUCTURED_FIELDS:
        if field not in fm:
            continue  # absent — reported by missing_structured_fields instead
        value = fm[field]
        if isinstance(value, str) and not value.strip():
            continue  # present but blank — still missing, in the reader's terms
        if not isinstance(value, str):
            limit = STRUCTURED_FIELD_LIMITS[field]
            keys = ", ".join(map(str, value)) if isinstance(value, dict) else ""
            findings.append(
                f"structured field {field} is a {type(value).__name__}, not a string — "
                f"{STRUCTURED_HINT}. Each structured field is a single line of at most {limit} "
                f"chars"
                + (f"; fold {keys} into that line rather than nesting them under the field."
                   if keys else "; write it as a quoted single line."))
            continue
        value = value.strip()
        limit = STRUCTURED_FIELD_LIMITS[field]
        if len(value) > limit:
            findings.append(
                f"structured field {field} too long ({len(value)} > {limit} chars) — {STRUCTURED_HINT}")
        if "\n" in value:
            findings.append(f"structured field {field} must be a single line — {STRUCTURED_HINT}")
    return findings


def validate_structured_fields(fm: dict) -> list[str]:
    """Strict findings: every unset field is named, so the message is actionable."""
    return (
        [f"missing structured field: {field} — {STRUCTURED_HINT}" for field in missing_structured_fields(fm)]
        + malformed_structured_fields(fm)
    )


def _git_relative(path: Path, repo: Path = REPO) -> str | None:
    """`path` relative to `repo` in git's POSIX form, or None when it is outside."""
    try:
        return Path(path).resolve().relative_to(Path(repo).resolve()).as_posix()
    except ValueError:
        return None


_BASE_REF_CACHE: dict[Path, str | None] = {}


def _base_ref(repo: Path = REPO) -> str | None:
    """First base-branch ref that resolves in `repo` (cached), or None."""
    key = Path(repo).resolve()
    if key not in _BASE_REF_CACHE:
        found = None
        for ref in BASE_BRANCH_REFS:
            try:
                proc = subprocess.run(
                    ["git", "-C", str(key), "rev-parse", "--verify", "--quiet", ref],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
                )
            except (OSError, subprocess.SubprocessError):
                break  # no git binary / unusable repo: "cannot tell", cached as such
            if proc.returncode == 0:
                found = ref
                break
        _BASE_REF_CACHE[key] = found
    return _BASE_REF_CACHE[key]


def exists_on_base_branch(path: Path, repo: Path = REPO) -> bool | None:
    """Is `path` already on the base branch?

    True / False when git answers, None when it cannot (no git, no base ref, or a path
    outside the checkout — which is what a test fixture under /tmp is).
    """
    rel = _git_relative(path, repo)
    if rel is None:
        return None
    ref = _base_ref(repo)
    if not ref:
        return None
    try:
        proc = subprocess.run(
            ["git", "-C", str(Path(repo).resolve()), "cat-file", "-e", f"{ref}:{rel}"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.returncode == 0


def is_corpus_path(path: Path) -> bool:
    """Is `path` inside a lesson tree (`…/lessons/<sub>/…`)?

    Lesson files live under a `lessons/` directory by definition (see
    ACTIVE_LESSON_SUBDIRS). A markdown file somewhere else is not a lesson entering
    the corpus, and the *new-lesson* structured-field rule is about corpus entries.
    """
    return "lessons" in Path(path).resolve().parts[:-1]


def structured_field_tier(path: Path, repo: Path = REPO, existing: bool = False, *,
                          use_git: bool = True) -> str:
    """Which tier the #1783 fields get for `path`: 'strict' | 'advisory' | 'skip'.

    * `existing=True` (--existing, or CI's modified list) → advisory, like every other
      legacy gap: backfilling the corpus is optional and must never block a PR.
    * a path that is not in a lesson tree → skip: not a lesson entering the corpus, so
      nothing to tier (and no git call to make).
    * a lesson git can place on the base branch → advisory (it existed before).
    * a lesson git can see is not there yet, or cannot classify at all → strict (never
      fail open on a real lesson).
    """
    if existing:
        return "advisory"
    if not is_corpus_path(path):
        return "skip"
    if not use_git:
        return "strict"
    return "advisory" if exists_on_base_branch(path, repo) is True else "strict"


# ── Repo-level checks ───────────────────────────────────────────────
# The reviewed vocabulary (issue #1687). `normalize_domains.py --check` holds the
# corpus to the same list, so the two cannot disagree.
DOMAIN_VOCAB = REPO / "data" / "domains.json"


def allowed_domains(repo: Path = REPO) -> set[str]:
    """Allowed domains = the vocabulary in ``data/domains.json``.

    This used to be "docs/domains/* plus every domain any lesson already used", which
    made the vocabulary self-perpetuating: the first lesson to spell a domain a new way
    legalized that spelling for every later lesson, and no value could ever be
    reviewed or retired (the corpus had accumulated 56 of them, including ``contrib`` —
    the directory a lesson lives in, used as if it were a topic). The file is the
    review surface now; ``docs/domains/*.md`` stays as long-form documentation.
    """
    path = repo / DOMAIN_VOCAB.relative_to(REPO)
    if not path.exists():
        # Throwaway fixture trees (tests build them) have no vocabulary of their own;
        # the checked-in file is repo-global data, not per-tree state.
        path = DOMAIN_VOCAB
    vocab = json.loads(path.read_text(encoding="utf-8"))
    return {str(d).lower() for d in vocab["canonical"]}


def _iter_active_lessons(repo: Path = REPO, lessons_dir: Path | None = None):
    base = Path(lessons_dir) if lessons_dir is not None else Path(repo) / "lessons"
    for sub in ACTIVE_LESSON_SUBDIRS:
        d = base / sub
        if d.is_dir():
            yield from d.rglob("*.md")


def _iter_lessons_from(repo: Path, dirs: tuple[str, ...] | None = None,
                       lessons_dir: Path | None = None):
    """Yield lesson files. `dirs` overrides ACTIVE_LESSON_SUBDIRS; repo is
    always the root that contains a lessons/ directory (tests build a
    tmp_path/lessons tree and pass tmp_path as repo). `lessons_dir` points at
    the lessons tree directly for callers whose corpus lives elsewhere."""
    subs = dirs if dirs is not None else ACTIVE_LESSON_SUBDIRS
    base = Path(lessons_dir) if lessons_dir is not None else Path(repo) / "lessons"
    for sub in subs:
        d = base / sub
        if d.is_dir():
            yield from d.rglob("*.md")


#: Parsed frontmatter cache keyed by resolved path + mtime_ns + size. A batch gate evaluates many
#: candidates against one immutable snapshot; re-reading/re-parsing every corpus file twice per
#: candidate made 1,000 auto-publishes spend minutes in Python. The stat tuple keeps a test (or a
#: live edit) that rewrites a fixture at the same path from reading stale data.
_FRONTMATTER_CACHE: dict[tuple[str, int, int], dict] = {}


def _cached_frontmatter(path: Path) -> dict:
    try:
        st = path.stat()
        key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    except Exception:
        key = None
    if key is not None:
        hit = _FRONTMATTER_CACHE.get(key)
        if hit is not None:
            return hit
    fm, _ = parse_frontmatter(path.read_text(encoding="utf-8", errors="ignore"))
    if key is not None:
        if len(_FRONTMATTER_CACHE) > 8192:
            _FRONTMATTER_CACHE.clear()
        _FRONTMATTER_CACHE[key] = fm
    return fm


def find_duplicate_title(title: str, repo: Path = REPO, exclude_file: Path | None = None,
                         lessons_dir: Path | None = None) -> bool:
    if not title:
        return False
    norm = title.strip().lower()
    # Mirror copies share the same stem across dirs (core/x.md ↔ en/x.md,
    # i18n mirrors). lesson_index canonicalization treats stem as the lesson
    # identity, so mirrors are not duplicates — skip same-stem files. Any
    # other same-title file (different stem, any dir) is a real duplicate.
    exclude_stem = Path(exclude_file).stem if exclude_file is not None else None
    lessons = _iter_active_lessons(repo) if lessons_dir is None else _iter_active_lessons(repo, lessons_dir)
    for f in lessons:
        if exclude_file is not None and f.resolve() == Path(exclude_file).resolve():
            continue
        if exclude_stem and f.stem == exclude_stem:
            continue  # same-stem mirror (original/translation pair)
        try:
            fm = _cached_frontmatter(f)
        except Exception:
            continue
        if isinstance(fm.get("title"), str) and fm["title"].strip().lower() == norm:
            return True
    return False


# ── One intake, one lesson (2026-10-17) ─────────────────────────────────────
# Which intakes a `provenance.issue` value names. The field is written in several shapes in the
# corpus — `"#1553"`, `"1553"`, `"intake #1472 + #1473"`, `"#2465 + #2804"` — so the parser reads
# the shapes that exist rather than one canonical value. `#`-prefixed numbers and `intake-N`
# forms are explicit; a bare number counts only when it is the whole value (`issue: 1553`), so a
# date inside the field cannot masquerade as an intake. This mirrors, deliberately, what
# `scripts/intake_receipt.py::_cites` treats as a citation — the gate and the receipt must agree
# about what a claim is, or the gate permits exactly the ambiguity the receipt then suffers.
INTAKE_HASH_RE = re.compile(r"#\s*0*(\d{1,7})\b")
INTAKE_NAMED_RE = re.compile(r"\bintake[-_ ]\s*#?0*(\d{1,7})\b", re.IGNORECASE)
INTAKE_BARE_RE = re.compile(r"^0*(\d{1,7})$")


def intake_claim(fm: dict) -> set[str]:
    """The intakes this lesson claims to convert, from `provenance.issue`, as bare digits.

    **Only `provenance.issue` counts, and that is a deliberate narrowing.** `source:` is free
    text — `"intake #1553 — subprocess.CalledProcessError: …"` — and both
    `scripts/check_provenance.py` and `scripts/intake_receipt.py` accept it as a *tolerant*
    fallback because they are trying to find a link, not to judge one. A gate cannot be tolerant:
    reading `source:` here would turn a narrative sentence into a hard failure and block the very
    metadata batches (#1506's `--existing` mode exists for them) that touch those lines.
    `provenance.related` is the other accepted spelling of "something else this is about" — it is
    not a conversion claim, so it is not read either. `provenance.issue` is the field the receipt
    contract's own docstring names as authoritative, so it is the field this rule reads.

    Returns an empty set when there is no claim to check.
    """
    provenance = fm.get("provenance")
    if not isinstance(provenance, dict):
        return set()

    def _from(raw) -> set[str]:
        if isinstance(raw, bool):                 # bool is an int subclass; never a claim
            return set()
        if isinstance(raw, (int, float)):
            return {str(int(raw))}
        if not isinstance(raw, str):
            return set()
        text = raw.strip()
        found = set(INTAKE_HASH_RE.findall(text)) | set(INTAKE_NAMED_RE.findall(text))
        bare = INTAKE_BARE_RE.match(text)
        if bare:
            found.add(bare.group(1))
        return found

    # `issues:` is the plural spelling, and it exists because one lesson legitimately converts several
    # reports: a contributor's single run produces failures that share one root cause (measured
    # 2026-11-19 on a 28-item cluster — eight of them came down to three mechanisms). Until this was
    # read, a list was **silently ignored**: `intake_claim` returned an empty set, the gate accepted it,
    # and the receipts never fired, so the intakes stayed open looking unconverted.
    claims = _from(provenance.get("issue"))
    plural = provenance.get("issues")
    if plural is not None:
        items = plural if isinstance(plural, (list, tuple)) else [plural]
        for item in items:
            claims |= _from(item)
    return claims


def find_duplicate_intake_claim(issue: str, repo: Path = REPO,
                                exclude_file: Path | None = None,
                                lessons_dir: Path | None = None) -> list[str]:
    """Active lessons other than `exclude_file` that already claim intake `issue`.

    Mirrors are one conversion, not two: an original and its translation share a stem across
    directories, which is the same identity rule `find_duplicate_title` uses (`lessons/core/x.md`
    ↔ `lessons/en/x.md`). Without that exemption every translated lesson would be reported as a
    second claim on its own intake.

    Returns repo-relative paths, sorted, so the message a contributor reads is stable.
    """
    if not issue:
        return []
    exclude_resolved = Path(exclude_file).resolve() if exclude_file is not None else None
    exclude_stem = Path(exclude_file).stem if exclude_file is not None else None
    others: list[str] = []
    lessons = _iter_active_lessons(repo) if lessons_dir is None else _iter_active_lessons(repo, lessons_dir)
    for other in lessons:
        if exclude_resolved is not None and other.resolve() == exclude_resolved:
            continue
        if exclude_stem and other.stem == exclude_stem:
            continue
        try:
            other_fm = _cached_frontmatter(other)
        except Exception:
            continue
        if issue in intake_claim(other_fm):
            # `as_posix()`, not `str()`: these paths are read by a human in the gate message, and
            # on Windows `str(Path)` renders them `lessons\contrib\b.md` while every other path in
            # this repository — the `lessons/...` citations, the docs, git's own output, the fix
            # commands `validate_location` prints — is forward-slash. A path that reads two ways is
            # a path nobody trusts, and this message exists to let a contributor find that file in
            # one look. Normalised here, at the point the value is produced, so no caller can
            # forget it. (`validate_location` carries the same rule and the same reasoning.)
            try:
                others.append(other.relative_to(repo).as_posix())
            except ValueError:
                others.append(other.as_posix())
    return sorted(others)


# ── Content-similarity & fake-verification detection (2026-08-30) ──
# Near-duplicate lessons (same problem, copy-pasted sections) slip past the
# exact-title check. We tokenize the body (after frontmatter) and report
# Jaccard similarity against every other active lesson. Translations are
# excluded by comparing the `language` frontmatter field.
FAKE_VERIFICATION_RE = re.compile(
    r"grep\s+-[a-z]*i?[a-z]*\s+.*\|\s*wc\s+-l"      # grep ... | wc -l
    r"|echo\s+[^\n]*\|\s*wc\s+-l"                    # echo ... | wc -l
    r"|echo\s+[^\n]*verified"                        # echo ... verified
    r"|\bwc\s+-l\s+[^\n]*"                           # bare wc -l <file>
    r"|grep\s+-[a-z]*\s+[^\n]*\s*>\s*/dev/null",     # grep ... > /dev/null
    re.IGNORECASE,
)
# A Verification section that only runs shell-fragment grep/echo/counts and
# never references the fix itself is a placeholder (review finding P1/2026-08-28).
# NOTE: bare `grep -i "Signed-off-by"` IS a legitimate check — only grep piped
# to wc/count or echo-verified stubs are placeholders.
FAKE_VERIFICATION_HINTS = ("echo Lesson", "echo Feishu", "echo Verified",
                           "wc -l", "grep -c", "git status --short")


def _content_words(text: str) -> set[str]:
    """Tokenize lesson body (after frontmatter) into a word set."""
    _, content = parse_frontmatter(text)
    words = set(re.findall(r"[a-zA-Z]{3,}|[\u4e00-\u9fff]{2,}", content.lower()))
    return words


def _section_signature(text: str) -> list[str]:
    """Structural fingerprint: sequence of headings + code-block fence
    markers. Catches 'same skeleton, rewritten wording' duplicates that
    word-level Jaccard misses (e.g. git-push-without-shell-agent vs
    git-push-yolo-task-codewhale)."""
    _, content = parse_frontmatter(text)
    sig = []
    for line in content.splitlines():
        s = line.strip()
        if s.startswith("##") or s.startswith("###"):
            sig.append("h:" + re.sub(r"[^a-z\u4e00-\u9fff]", "", s.lower()))
        elif s.startswith("```"):
            sig.append("fence")
    return sig


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _sequence_sim(a: list[str], b: list[str]) -> float:
    """Longest-common-subsequence ratio over section signatures."""
    if not a or not b:
        return 0.0
    n, m = len(a), len(b)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            if a[i - 1] == b[j - 1]:
                dp[i][j] = dp[i - 1][j - 1] + 1
            else:
                dp[i][j] = max(dp[i - 1][j], dp[i][j - 1])
    lcs = dp[n][m]
    return lcs / max(n, m)


_LESSON_INDEX_CACHE: dict[Path, tuple[dict, set[str], list[str]]] = {}


def _index_lesson(path: Path) -> tuple[dict, set[str], list[str]]:
    """Cached (frontmatter, word-set, section-signature) for a lesson file."""
    key = path.resolve()
    if key not in _LESSON_INDEX_CACHE:
        text = path.read_text(encoding="utf-8", errors="ignore")
        fm, _ = parse_frontmatter(text)
        _LESSON_INDEX_CACHE[key] = (fm, _content_words(text), _section_signature(text))
    return _LESSON_INDEX_CACHE[key]


def similarity_to_existing(
    path: Path,
    repo: Path = REPO,
    threshold: float = 0.55,
    dirs: tuple[str, ...] | None = None,
    *,
    text: str | None = None,
    lessons_dir: Path | None = None,
) -> list[tuple[str, str, float]]:
    """Find active lessons whose body is near-duplicate of `path`.

    Returns [(other_path_str, other_language, similarity)] sorted by
    similarity desc. Similarity = max(word-Jaccard, section-sequence sim).
    Translations (both files explicitly declare different languages) and the
    file itself are excluded. `dirs` overrides the scanned subdirectories
    (used by tests with custom layouts).
    """
    try:
        if text is not None:
            fm, _ = parse_frontmatter(text)
            my_words = _content_words(text)
            my_sig = _section_signature(text)
        else:
            fm, my_words, my_sig = _index_lesson(path)
    except OSError:
        return []
    if len(my_words) < 20:  # too short to judge similarity reliably
        return []

    out = []
    for f in _iter_lessons_from(repo, dirs, lessons_dir=lessons_dir):
        if f.resolve() == Path(path).resolve():
            continue
        try:
            ofm, other_words, other_sig = _index_lesson(f)
        except Exception:
            continue
        # Only skip when BOTH files explicitly declare different languages.
        # An unset language defaults to the content itself (many legacy
        # lessons omit `language`), so it must still be compared.
        other_lang = (ofm.get("language") or "").lower()
        my_lang_decl = (fm.get("language") or "").lower()
        if my_lang_decl and other_lang and my_lang_decl != other_lang:
            continue  # genuine translation pair
        word_sim = _jaccard(my_words, other_words)
        # Fast path: structure LCS is O(n*m) — only compute it when word
        # similarity is already non-trivial (avoids O(n²) blowup on --all).
        sim = word_sim
        if word_sim >= 0.35:
            seq_sim = _sequence_sim(my_sig, other_sig)
            sim = max(word_sim, seq_sim)
        if sim >= threshold:
            out.append((str(f), other_lang or my_lang_decl or "en", sim))
    out.sort(key=lambda x: x[2], reverse=True)
    return out[:5]  # cap at 5 suggestions


def detect_fake_verification(text: str) -> str | None:
    """Return a short reason if the Verification section looks like a
    placeholder (does not actually verify the documented fix)."""
    _, content = parse_frontmatter(text)
    m = re.search(r"^##\s*(?:Verification|验证)", content, re.M | re.I)
    if not m:
        return None
    section = content[m.end():]
    section = section.split("\n## ")[0]  # up to next heading
    if not section.strip():
        return None
    if FAKE_VERIFICATION_RE.search(section):
        return "Verification uses grep/echo/wc placeholder, not a real fix check"
    for hint in FAKE_VERIFICATION_HINTS:
        if hint.lower() in section.lower():
            return f"Verification looks like a placeholder (contains {hint!r})"
    return None


# ── File validation ─────────────────────────────────────────────────
def _find_lesson_by_id(lesson_id: str, repo: Path = REPO,
                       lessons_dir: Path | None = None) -> Path | None:
    """Find a lesson file by its ID (filename without .md)."""
    lessons = _iter_active_lessons(repo) if lessons_dir is None else _iter_active_lessons(repo, lessons_dir)
    for f in lessons:
        if f.stem == lesson_id:
            return f
    return None


def _has_superseding_lesson(lesson_id: str, repo: Path = REPO, exclude_file: Path | None = None,
                            lessons_dir: Path | None = None) -> bool:
    """Check if any active lesson has supersedes=<lesson_id>."""
    lessons = _iter_active_lessons(repo) if lessons_dir is None else _iter_active_lessons(repo, lessons_dir)
    for f in lessons:
        if exclude_file is not None and f.resolve() == Path(exclude_file).resolve():
            continue
        try:
            fm, _ = parse_frontmatter(f.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        if fm.get("supersedes") == lesson_id:
            return True
    return False


def validate_location(path: Path, repo: Path = REPO) -> list[str]:
    """Is this lesson in a directory the corpus actually reads?

    `ACTIVE_LESSON_SUBDIRS` has been in this file since the corpus was split, and every discovery
    path filters on it — so a lesson outside those directories is **invisible**: it passes every
    content rule, and then `update_lessons_json.py` never reads it. Three pull requests in one
    afternoon put a lesson in `lessons/` root; all three looked finished, and the symptom would
    have shown up days later as "my lesson is not in the search results" with nothing in CI red.

    The corpus is 389 lessons in `contrib/`, 14 in `core/`, and 3 files directly in `lessons/`
    (`TEMPLATE.md`, `LESSON_QUALITY_SCORING.md`, `README.md`) — none of them lessons. So the rule
    costs a contributor one `git mv`, and the error text carries the command.

    Legacy files are not this PR's debt: a file already on the base branch keeps whatever
    directory it has, and only a *newly added* file is held to the convention.
    """
    try:
        relative = Path(path).resolve().relative_to(Path(repo).resolve())
    except ValueError:
        # Outside this repository, so there is no layout here to be wrong about. The gate only ever
        # runs on `lessons/**/*.md` inside the checkout; a synthetic path — which is how most of
        # this file's own tests build their fixtures — is not a misplaced lesson, and refusing it
        # would make a rule about *this* repository's directories into a rule about any file.
        return []
    parts = relative.parts
    if not parts or parts[0] != "lessons" or len(parts) < 3:
        # `as_posix()` rather than `str(relative)`: this string is a command a contributor copies,
        # and on Windows `str(Path)` renders it with backslashes, so the message came out with one
        # separator in "not at lessons\foo.md" and another in "git mv lessons\foo.md
        # lessons/contrib/foo.md". A path that reads two ways is a path nobody trusts. Every path in
        # this message is now forward-slash on every platform.
        as_written = relative.as_posix()
        return [
            f"a lesson must live in lessons/<{'/'.join(sorted(ACTIVE_LESSON_SUBDIRS))}/>, "
            f"not at {as_written}. Nothing reads a markdown file outside those directories, so this "
            f"lesson would never enter the corpus: move it with\n"
            f"    git mv {as_written} lessons/contrib/{parts[-1]}"
        ]
    if parts[1] in ACTIVE_LESSON_SUBDIRS:
        return []
    return [
        f"lessons/{parts[1]}/ is not a lesson directory — nothing reads it. The corpus is read from "
        f"{', '.join('lessons/' + s + '/' for s in sorted(ACTIVE_LESSON_SUBDIRS))}; move this file with\n"
        f"    git mv {relative.as_posix()} lessons/contrib/{'-'.join(parts[1:])}"
    ]


def validate_file(path: Path, repo: Path = REPO, dirs: tuple[str, ...] | None = None,
                  existing: bool = False) -> list[str]:
    """Return error strings. Warnings are prefixed with '[warn]' and do not
    fail the gate (they surface for maintainer review only). `dirs` overrides
    the scanned subdirectories (used by tests with custom layouts).

    `existing=True` marks a file that already exists on the base branch and is
    being touched by this PR (metadata/provenance batches, retags, ...). Such
    files must NOT be retro-fitted to the current new-lesson schema — legacy
    gaps (missing evidence_level, >10 tags, short bodies, title mirror pairs,
    stale supersedes targets) predate the PR. All structural findings are
    demoted to warnings so metadata batches aren't blocked by historical debt;
    NEW files (existing=False) keep the strict hard gate (#1506).

    A convenience wrapper around :func:`validate_lesson_text` for a file on disk.
    """
    try:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
    except OSError as e:
        return [f"[warn] cannot read {path}: {e}"] if existing else [f"cannot read {path}: {e}"]
    return validate_lesson_text(path, text, repo=repo, dirs=dirs, existing=existing)


def validate_lesson_text(path: Path, text: str, repo: Path = REPO,
                         dirs: tuple[str, ...] | None = None,
                         existing: bool = False, *,
                         vocabulary: set[str] | None = None,
                         use_git: bool = True,
                         allow_vocabulary_fallback: bool = True,
                         corpus_lessons: Path | None = None) -> list[str]:
    """Validate a lesson whose bytes are already in `text` — the server-callable core.

    Same rules, messages and `[warn]` semantics as :func:`validate_file`, but no file read for
    the candidate itself. `use_git=False` skips base-branch classification (the server passes
    `existing` explicitly and must not spawn git); `vocabulary` supplies the public-surface
    vocabulary explicitly; `corpus_lessons` optionally points existing-corpus checks at a
    different lessons tree (the candidate's own layout still follows `repo`).
    """
    errors = []
    if not existing:
        # Before content, before structure: a lesson in a directory nothing reads passes every
        # other rule and then never reaches the index. The order is the message — a contributor
        # should be told where the file is before they are told what is in it.
        errors += validate_location(path, repo)

    fm, content = parse_frontmatter(text)
    # Say *why* the block is unreadable before listing what it is missing: the two failures look
    # identical downstream, and only one of them is fixed by editing fields (see
    # frontmatter_diagnostic).
    diagnostic = None if fm else frontmatter_diagnostic(text)
    if diagnostic:
        errors.append(diagnostic)
    errors += validate_required(fm)
    if fm:
        errors += validate_title(fm.get("title"))
        errors += validate_tags(fm.get("tags")) if "tags" in fm else []
        errors += validate_status(fm.get("status")) if "status" in fm else []
        errors += validate_evidence(fm.get("evidence_level")) if "evidence_level" in fm else []

    if not validate_content_len(content):
        errors.append(f"content too short (< {MIN_CONTENT_CHARS} chars excluding frontmatter)")

    if not existing:
        # Strict rules apply to *new* lessons only.
        if not validate_content_len(content, MIN_NEW_LESSON_CHARS):
            errors.append(
                f"new lesson body too short (< {MIN_NEW_LESSON_CHARS} chars): a lesson that "
                "cannot be acted on is not a lesson")
        missing = validate_sections(content)
        if missing:
            errors.append(
                "missing required section(s): " + ", ".join(missing)
                + " — see lessons/TEMPLATE.md (Problem / Root Cause / Solution / Verification)")
        empty = validate_section_content(content)
        if empty:
            errors.append(
                "section(s) present but empty: " + ", ".join(empty)
                + " — a heading with nothing under it (or only a fence opener) is not something a "
                "reader can act on")
    else:
        missing = validate_sections(content)
        if missing:
            errors.append("[warn] missing section(s) (legacy): " + ", ".join(missing))

    # Structured fields (#1783) — tiered independently of the rules above, so no
    # existing rule changes behaviour: strict for a lesson entering the corpus,
    # advisory for one that already exists, not applicable outside a lesson tree.
    tier = structured_field_tier(path, repo, existing, use_git=use_git)
    if tier == "strict":
        errors += validate_structured_fields(fm)
    elif tier == "advisory":
        absent = missing_structured_fields(fm)
        if absent:
            # One line for the common case: the corpus has not been backfilled yet,
            # and backfilling is optional (docs/maintainer/lesson-fields.md).
            errors.append(
                "[warn] structured field(s) not set (existing lesson; backfill is optional): "
                + ", ".join(absent) + f" — {STRUCTURED_HINT}")
        errors += [f"[warn] {e}" for e in malformed_structured_fields(fm)]

    if fm and fm.get("title"):
        domain = fm.get("domain")
        if isinstance(domain, str) and domain:
            if domain.lower() not in allowed_domains(repo):
                errors.append(
                    f"domain {domain!r} is not in the canonical vocabulary — add it to "
                    f"{DOMAIN_VOCAB.relative_to(REPO)} only if it names a topic that is genuinely "
                    "new (docs/domains/*.md is long-form documentation, not the list the gate reads)"
                )
        if find_duplicate_title(fm["title"], repo, exclude_file=path,
                                lessons_dir=corpus_lessons):
            errors.append(f"duplicate title: {fm['title']!r}")

    # One intake, one lesson (2026-10-17).
    #
    # `scripts/intake_receipt.py` answers "was this intake converted into a lesson?" by reading
    # `provenance.issue` out of every lesson. Two lessons naming one intake make that receipt
    # ambiguous in the only way that matters: it may point the reporter at a lesson that does not
    # answer them, and — measured on #2760, which is a `question` — report a question as
    # `converted`, i.e. tell the asker their question was answered by a lesson about something else.
    #
    # The failure this prevents, stated as the artifact: two lesson PRs on unrelated topics, both
    # closing the same intake (`#3344` and `#3345`, both citing `#2760`). The receipt contract cannot
    # tell them apart, so the fix belongs in the gate that lets a lesson in, not in the receipt.
    # `find_duplicate_intake_claim` documents what counts as a claim (and what deliberately does not).
    #
    # Tiered like the structured fields above, and for the same reason: a pair that is *already* in
    # the corpus predates the rule, so it is reported and never blocks — not even under `--all`,
    # which treats every file as new (`existing_on_base_branch` is what tells the two apart; a
    # fixture outside the checkout answers None and stays strict).
    if fm:
        legacy = existing or (use_git and exists_on_base_branch(path, repo) is True)
        for claim in sorted(intake_claim(fm)):
            already = find_duplicate_intake_claim(claim, repo, exclude_file=path,
                                                  lessons_dir=corpus_lessons)
            if already:
                message = (
                    f"intake #{claim} is already claimed by {', '.join(already)} — one intake "
                    f"converts to one lesson; a second lesson makes the conversion receipt ambiguous "
                    f"(scripts/intake_receipt.py reads provenance.issue), and the intake it is most "
                    f"likely to be is a question, which is answered rather than made into a lesson"
                )
                errors.append(f"[warn] (already on the base branch) {message}" if legacy else message)

    # Near-duplicate content (same language, Jaccard >= 0.55): real duplicates
    # that a title check misses. Reported as a warning so maintainers can review
    # but PRs aren't blocked for similar-but-different lessons (2026-08-30).
    if fm and fm.get("title"):
        for other, _lang, sim in similarity_to_existing(
                path, repo, dirs=dirs, text=text, lessons_dir=corpus_lessons):
            errors.append(
                f"[warn] near-duplicate content: {sim:.0%} similar to {other}"
                f" (merge or differentiate; translations are auto-excluded)"
            )

    # Fake verification placeholder: [warn] so existing legacy lessons don't
    # break the gate, but new contributions get flagged for maintainer review.
    if fm and fm.get("title"):
        fake = detect_fake_verification(text)
        if fake:
            errors.append(f"[warn] {fake}")

    # Public surface (2026-10-28): a command name the corpus has never seen is either a new public
    # tool (allowlist it) or something that should not be published (rewrite it, or declare
    # `public_analogue:`). Checked on the body text, which is what a reader will actually follow.
    if fm:
        errors += validate_public_surface(
            fm, text, repo, vocabulary=vocabulary, use_git=use_git,
            allow_fallback=allow_vocabulary_fallback)

    # Evidence refs validation (Issue #1439)
    if fm and fm.get("evidence_refs"):
        errors += validate_evidence_refs(fm["evidence_refs"])

    # Supersedes chain validation (Issue #1440)
    if fm and fm.get("supersedes"):
        supersedes_id = fm["supersedes"]
        if not isinstance(supersedes_id, str) or not supersedes_id.strip():
            errors.append("supersedes must be a non-empty lesson ID string")
        else:
            # Check that the superseded lesson exists
            superseded_path = _find_lesson_by_id(supersedes_id.strip(), repo,
                                                 lessons_dir=corpus_lessons)
            if not superseded_path:
                errors.append(
                    f"supersedes target '{supersedes_id}' not found in active lessons"
                )
            # Warn if status is not superseded (inconsistent)
            if fm.get("status") != "superseded":
                pass  # OK: new lesson declares what it supersedes

    # If status is superseded, warn if no lesson references it via supersedes
    if fm and fm.get("status") == "superseded":
        lesson_id = path.stem
        if not _has_superseding_lesson(lesson_id, repo, exclude_file=path,
                                       lessons_dir=corpus_lessons):
            errors.append(
                f"[warn] status=superseded but no active lesson has"
                f" supersedes='{lesson_id}' — add supersedes to the"
                f" replacement lesson or revert to active/stale"
            )

    # Existing (pre-base) files are advisory: demote structural findings to
    # warnings so metadata-only touches aren't blocked by legacy debt (#1506).
    if existing:
        errors = [
            e if e.startswith("[warn]") else f"[warn] (existing file, legacy) {e}"
            for e in errors
        ]
    return errors


# ── CLI ─────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if not argv or "--help" in argv or "-h" in argv:
        print(__doc__)
        return 0

    json_mode = "--json" in argv
    argv = [a for a in argv if a != "--json"]

    existing_mode = "--existing" in argv
    argv = [a for a in argv if a != "--existing"]

    if "--all" in argv:
        files = sorted(_iter_active_lessons())
    else:
        files = [Path(a) for a in argv]

    failures = 0
    warnings = 0
    report = {}
    for f in files:
        all_issues = validate_file(f, existing=existing_mode)
        errors = [e for e in all_issues if not e.startswith("[warn]")]
        warns = [e for e in all_issues if e.startswith("[warn]")]
        report[str(f)] = all_issues
        if errors:
            failures += 1
        elif warns:
            warnings += 1

    if json_mode:
        print(json.dumps({"files": report, "failures": failures, "warnings": warnings}, indent=2))
    else:
        for f, issues in report.items():
            if issues:
                for e in issues:
                    tag = "WARN" if e.startswith("[warn]") else "FAIL"
                    print(f"{tag} {f}")
                    print(f"  - {e.removeprefix('[warn] ')}")
        if failures or warnings:
            print(f"\n{len(files)} file(s) checked, {failures} failed, {warnings} with warnings.")
        else:
            print(f"OK: {len(files)} file(s) passed the lesson quality gate.")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
