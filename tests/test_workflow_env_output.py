#!/usr/bin/env python3
"""Every value a step writes into `$GITHUB_ENV` / `$GITHUB_OUTPUT` must be one line, or must be
unable to carry one.

Those two files are not a side channel: they are **the** interface between steps, and they are
line-oriented. A line is `NAME=value`, so whatever is in `value` is not merely data — a newline in
it starts a second `NAME=value` line, and the second name is the attacker's. That is the whole
mechanism, and it is the same one that made `GHSA-gg7f-65m5-6q6j` critical in `adopt-pr.yml`
(where a forged `NAME<<EOF` block put `GIT_CONFIG_*` into `git`'s environment and became command
execution) and the same one this file closes two smaller copies of:

1. `.github/workflows/misakanet-setup-ci.yml` read `version` out of
   `packages/misakanet-setup/package.json` **in the pull request's checkout** and wrote it
   verbatim:

       echo "EXPECT_VERSION=$(node -p "require('./…/package.json').version")" >> "$GITHUB_ENV"

   A fork chooses that string. `"1.0.0\\nGIT_CONFIG_COUNT=1"` (or any other variable) would have
   entered every later step's environment. The workflow runs on `pull_request` with
   `contents: read`, so the ceiling is lower than `adopt-pr.yml`'s — but it is the same defect, in
   a file whose own header says a check nothing runs is worse than no check.

2. `.github/workflows/intake-auto-review.yml` wrote `lesson_title`, `lesson_domain` and
   `lesson_tags` — derived straight from an **issue body**, which is attacker text by definition
   of that workflow — as `echo "lesson_title=$LESSON_TITLE"`. No step ever consumed them, so they
   were pure surface: a second output value for the asking, and nothing that needed it. Removed,
   and `kind` / `decision` / `final_score` now go through `one_line()`
   (`printf '%s' "$x" | tr -d '\\r\\n'`).

## What this gate checks

Three rules over the parsed workflows, not over a list of "files we fixed":

* **A. Named lines must be one line.** Any `>> "$GITHUB_ENV"` / `>> "$GITHUB_OUTPUT"` write whose
  first word is a *name* (`echo "NAME=…"`, `printf 'NAME=%s\\n' …`, or a group `}` whose body
  writes named lines) must satisfy one of: the value is a literal the gate can read, the value is
  passed through a collapse (`tr -d '\\r\\n'`, `head -n 1`, `one_line()`, `sanitize()`), or the write
  has a reviewed entry in `SAFE_WRITES` below. A write the gate cannot see the value of at all is
  red — invisibility is not safety.
* **B. Unnamed lines must be proven one-line.** `echo "$RESULT" >> "$GITHUB_OUTPUT"` writes lines
  of unknown shape; it is allowed only when the same script *reads back* the file, keeps the bytes
  (`${X%$'\\n'}` — the one trailing newline `$(cat …)` adds is the only byte removed), writes them
  to a fresh file with `printf '%s'`, and verifies the round trip. Otherwise a newline in the value
  is discarded silently and the consumer's own `while read -r name=value` sees a line that was
  never written as a line.
* **C. Heredocs must have an unguessable terminator.** `NAME<<EOF … EOF` is the documented way to
  write a multi-line value, and it is only safe while the value cannot contain the terminator line.

Every exception is a claim that someone can check by reading the producing step, and
`test_the_safe_list_does_not_go_stale` fails when a claim outlives the code it describes. The
self-tests at the bottom run the rules against the *shipped* text of both fixed files with the
defect put back, so the gate has been seen to fail on exactly the lines it exists to catch — a
gate that has only ever passed is not evidence of anything (see
`scripts/gate_mutation_audit.py`, and the first version of `tests/test_workflow_script_injection.py`,
which matched nothing at all for exactly this reason).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"

# ── the parts a shell writes to ────────────────────────────────────────────────────────────────

# `>> "$GITHUB_ENV"`, `>> "$GITHUB_OUTPUT"`, `>> $GITHUB_OUTPUT`, `>> "${GITHUB_OUTPUT:-/dev/null}"`.
SINK = (
    r'(?:\$GITHUB_ENV|\$\{GITHUB_ENV\}|\$GITHUB_OUTPUT|\$\{GITHUB_OUTPUT\}'
    r'|\$\{GITHUB_OUTPUT:-[^}]*\})'
)

# `echo … > "$GITHUB_OUTPUT"` is not idiomatic but it is a truncation of the same file, so it is
# treated as a write too: the *last* truncation decides what the next step reads, and a rule that
# only watched `>>` would be satisfied by writing the file a different way.
WRITE = re.compile(
    r'(?:(?P<append>>>|>)\s*"?' + SINK + r'"?|\s+>>\s*(?:\$GITHUB_ENV|\$GITHUB_OUTPUT))\s*$'
)

# `echo "NAME=value"` / `echo NAME=value` / `printf 'NAME=%s\n' "$V"` — the name is the first token
# of the printed text, which is what makes the line a key-value pair the value can break.
#
# The value is what `echo` prints *before* the redirect, so the redirect is cut off first and what
# remains is `[echo] [quote] NAME=value [quote]`. Naive alternatives both failed in a way worth
# recording: a non-greedy `.*?` up to "the next quote" stopped at the first quote inside a value
# (`"$([ "$H" != "x" ])"`), and a greedy `.*` up to "the matching quote at end of line" swallowed
# the redirect (`echo "exit=2" >> "$GITHUB_OUTPUT"` read as a value of `2" >> "$GITHUB_OUTPUT"`).
# Both are silent misreads: one hides a real value, the other invents an unsafe one.
NAMED_ECHO = re.compile(
    r"""^\s*echo\s+(?:"""
    r"""(?P<open>['"])(?P<name>[A-Za-z_][A-Za-z0-9_]*)=(?P<value>.*)(?P=open)"""
    r"""|(?P<bare_name>[A-Za-z_][A-Za-z0-9_]*)=(?P<bare_value>[^\s]*)"""
    r""")\s*$"""
)
NAMED_PRINTF = re.compile(
    r"""^\s*printf\s+(?P<q>['"])(?P<name>[A-Za-z_][A-Za-z0-9_]*)=[^'"]*(?P=q)""", re.S
)
# `echo "NAME=v"` with the quotes taken off: (the `echo` word, the text it prints, trailing space).
PRINTED_BARE = re.compile(r"""^(\s*echo\s*)(['\"])(.*)\2(\s*)$""", re.S)
# `printf 'empty=no\n'`: the whole printed text is a literal, so the value is the literal part.
NAMED_PRINTF_BARE = re.compile(
    r"""^\s*printf\s+(?P<q>['"])(?P<name>[A-Za-z_][A-Za-z0-9_]*)=(?P<literal>[^'"]*)(?P=q)\s*$""", re.S
)

# A write the gate cannot resolve to a single named line: `echo "$RESULT"`, `cat file`, a `python`
# heredoc that prints `f"{k}={v}"`, `{ … } >> file` whose body is not all named lines.
NAMED_WRITE_ONLY = True

# Collapse helpers: any of these makes a value one line. `tr -d '\r\n'` and `head -n 1` are the
# shell-level ones; `one_line()` / `sanitize()` are the named helpers a workflow declares for the
# same purpose. A helper call counts only when the helper's body collapses — see `_collapsers`.
COLLAPSE_CALL = re.compile(
    r"tr\s+-d\s+'\\r\\n'"
    r"|\btr\s+-d\s+['\"]\\\\[rn]['\"]"
    r"|\bhead\s+-n\s*1\b"
    r"|\bhead\s+-1\b"
    r"|\$\{[^}]*//[^}]*\}"          # ${V//$'\n'/} … a substitution, checked for the newline below
)

# Every value written as a named line, with the reason it cannot split the line.
#
# Two kinds of entry, deliberately not separated: a literal the gate could verify on its own (it
# does not, because `_value_is_safe` only knows collapse), and a `$VARIABLE` whose one-line-ness
# rests on where it came from. Both are claims, both are checkable by reading the producing step,
# and both go stale the same way. `test_the_safe_list_does_not_go_stale` fails when the line they
# describe moves.
#
# What is *not* on this list is the point of it: `echo "lesson_title=$LESSON_TITLE"` and the
# `$(node -p …)` version write are here only as the mutations the self-tests replay.
SAFE_WRITES: dict[str, tuple[tuple[str, str], ...]] = {
    "adopt-pr.yml": (
        (
            '',
            "the group's body is one `echo` per field through `sanitize()` (`tr -d '\\r\\n'`), and the two free-form fields (PR title and body) are written to files instead",
        ),
        (
            "$(echo $PR_JSON | jq -r '.headRef')",
            'a git ref — `git check-ref-format` refuses whitespace in any component',
        ),
        (
            "$(echo $PR_JSON | jq -r '.headRepo')",
            '`owner/name` from the API, neither segment able to contain a line break',
        ),
        (
            "$(echo $PR_JSON | jq -r '.baseRef')",
            'a git ref, as above',
        ),
        (
            '$([ "$(echo $PR_JSON | jq -r \'.headRepo\')" != "${{ github.repository }}" ] && echo true || echo false)',
            'a literal `true`/`false`',
        ),
        (
            '$MODE',
            'one of two literals assigned in this step (`dry-run`/`apply`)',
        ),
        (
            '$URL',
            '`gh pr create --json url --jq .url`, a link GitHub minted',
        ),
    ),
    "auto-draft.yml": (
        (
            '$DRAFT_FILE',
            '`ls -t lessons/drafts/draft-*.md | head -1`: a path this repository generated',
        ),
    ),
    "auto-merge-sweep.yml": (
        (
            '$count',
            'an integer accumulator',
        ),
    ),
    "auto-sync-prs.yml": (
        (
            '$(jq length open_prs.json)',
            '`jq length`, an integer',
        ),
    ),
    "bounty-claim-guard.yml": (
        (
            '$code',
            'an integer exit code captured a few lines above',
        ),
    ),
    "check-documented-gates.yml": (
        (
            '',
            "the group's body writes `compare_exit` (an integer) and two heredocs whose terminators are random per run (`DIFF_$(head -c 8 /dev/urandom ...)`)",
        ),
        (
            '2',
            'a literal written by the retry branch',
        ),
    ),
    "ci-cross-platform.yml": (
        (
            '$PYTEST_EXIT',
            'an integer exit code',
        ),
    ),
    "ci-lesson-search.yml": (
        (
            "result<<EOF",
            "the heredoc's opening line; the terminator is the fixed literal `EOF` and the content "
            "is `intake_bot.py`'s own JSON",
        ),
        (
            "$RESULT",
            "the heredoc's body, written verbatim until the literal `EOF` line",
        ),
        (
            "EOF",
            "the closing line of that heredoc",
        ),
        (
            '$DECISION',
            'a single decision word from `intake_bot.py`',
        ),
    ),
    "consolidate-question-clusters.yml": (
        (
            '',
            'the empty value in the `if [ -z … ]` branch',
        ),
        (
            '$number',
            'an issue number',
        ),
    ),
    "d1-backup.yml": (
        (
            '$STAMP',
            '`date -u +%Y%m%dT%H%M%SZ`',
        ),
        (
            '$SIZE',
            '`stat -c %s`, an integer',
        ),
        (
            '$INSERTS',
            'an integer from a jq count',
        ),
    ),
    "d1-bootstrap.yml": (
        (
            '$EXISTING',
            'a D1 database uuid from the API',
        ),
        (
            '$NEW_ID',
            'a D1 database uuid from the create response',
        ),
        (
            'false',
            'a literal `true`/`false`',
        ),
        (
            'true',
            'a literal `true`/`false`',
        ),
    ),
    "d1-cost.yml": (
        (
            '2',
            'a literal written by the branch that could not run the query',
        ),
        (
            '$RC',
            'an integer exit code',
        ),
    ),
    "decision-queue-digest.yml": (
        (
            'yes',
            'a literal `yes`/`no`',
        ),
        (
            'no',
            "the `printf 'empty=no'` literal, printed with its own newline",
        ),
    ),
    "dependency-vuln-audit.yml": (
        (
            '$clean',
            'a literal `false` assigned in this step',
        ),
        (
            'true',
            'a literal, written literally by the clean branch',
        ),
        (
            'false',
            'a literal, written literally by the discovering branch',
        ),
    ),
    "deploy-freshness.yml": (
        (
            'fresh',
            'a literal',
        ),
        (
            'stale',
            'a literal',
        ),
    ),
    "dsh-client-e2e.yml": (
        (
            'yes',
            'a literal `yes`/`no`, written literally',
        ),
        (
            'no',
            'a literal `yes`/`no`, written literally',
        ),
    ),
    "external-asset-integrity.yml": (
        (
            '$RC',
            'an integer exit code',
        ),
    ),
    "fatal-guard-publish.yml": (
        (
            '$(node -p "require(\'./package.json\').version")',
            "a semver read from `packages/fatal-guard/package.json` on a tag or dispatch run — not PR text; the next step's `npm view` compares it to the registry and a value carrying a second line would fail that comparison instead of becoming an env var",
        ),
        (
            '$ALREADY',
            'a literal `true`/`false`',
        ),
    ),
    "field-report-schema.yml": (
        (
            '$BASE',
            'a 40-char commit sha',
        ),
    ),
    "fix-dco.yml": (
        (
            "$(echo $PR_JSON | jq -r '.headRef')",
            'a git ref',
        ),
        (
            "$(echo $PR_JSON | jq -r '.headRepo')",
            '`owner/name`',
        ),
        (
            "$(echo $PR_JSON | jq -r '.baseRef')",
            'a git ref',
        ),
        (
            '$([ "$(echo $PR_JSON | jq -r \'.headRepo\')" != "${{ github.repository }}" ] && echo true || echo false)',
            'a literal `true`/`false`',
        ),
    ),
    "heartbeat.yml": (
        (
            '$DAY',
            '`date -u -d yesterday +%F`, ten bytes',
        ),
    ),
    "intake-auto-review.yml": (
        (
            'proposal_needs_surface',
            'a literal from the closed decision vocabulary',
        ),
        (
            'proposal',
            'a literal from the closed decision vocabulary',
        ),
        (
            'question',
            'a literal from the closed decision vocabulary',
        ),
        (
            '-1',
            'a literal score the question/proposal branch assigns',
        ),
    ),
    "intake-batch-convert.yml": (
        (
            'true',
            'a literal `true`/`false`, written literally',
        ),
        (
            'false',
            'a literal `true`/`false`, written literally',
        ),
    ),
    "intake-kind-audit.yml": (
        (
            '$status',
            'a literal word from the case branch',
        ),
        (
            '$AUDIT_DIGEST',
            'a sha256 hex digest',
        ),
        (
            '$clean',
            'a literal `yes`/`no`',
        ),
        (
            '$post_digest',
            'a sha256 hex digest',
        ),
        (
            '$verdict',
            'a literal word from the case branch',
        ),
    ),
    "intake-pipeline-test.yml": (
        (
            '${SOURCE_ID}',
            '`ci-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}` — two integers minted by the runner',
        ),
    ),
    "intake-review-band.yml": (
        (
            '$status',
            'a literal word from the case branch',
        ),
    ),
    "lesson-gate.yml": (
        (
            '$ADDED',
            'a newline-delimited list of file paths - one path per line, which is the format it is read in (`mapfile`)',
        ),
        (
            '$MODIFIED',
            'the same',
        ),
        (
            '$GATE_EXIT',
            'an integer exit code',
        ),
    ),
    "lesson-quality.yml": (
        (
            '$PASS',
            'a literal `true`/`false`',
        ),
        (
            '$SCORES',
            'escape *text*, two bytes, built from `lessons/**/*.md` paths that `lesson_gate.py` keeps to ASCII slugs; the only consumer is a `github-script` template literal, so a mis-escaped entry renders wrong instead of becoming a value another step parses',
        ),
    ),
    "misakanet-publish.yml": (
        (
            '$PKG',
            'a semver read from `package.json` on a release tag',
        ),
        (
            '$ALREADY',
            'a literal `true`/`false`',
        ),
    ),
    "misakanet-setup-ci.yml": (
        (
            '$RUNNER_TEMP/prefix',
            '`$RUNNER_TEMP` is a runner path and `/prefix` is a literal',
        ),
        (
            '$EXPECT_VERSION',
            "assigned on the line above from `node -p ... | tr -d '\r\n'` and matched against a semver regex before it is written; the self-tests below assert both halves",
        ),
    ),
    "misakanet-setup-publish.yml": (
        (
            '',
            '`version`/`manifest`/`latest_tag`, each a semver or `none`, and `tgz`/`sha256` produced by `npm pack` on a tag or dispatch trigger',
        ),
        (
            'false',
            'a literal `true`/`false`, written literally',
        ),
        (
            'true',
            'a literal `true`/`false`, written literally',
        ),
        (
            '$ALREADY',
            'a literal `true`/`false`',
        ),
    ),
    "nightly-mirror-consistency.yml": (
        (
            '$RC',
            'an integer exit code',
        ),
    ),
    "portfolio-drift-watch.yml": (
        (
            '$EXIT',
            'an integer exit code',
        ),
    ),
    "pr-checks.yml": (
        (
            '$(pwd):$PYTHONPATH',
            '`pwd` and the inherited path — no newline in either',
        ),
        (
            '${SUSPICIOUS}',
            'a literal `true`/`false` assigned from integer comparisons',
        ),
        (
            '${NOTES}',
            'built only from integers interpolated into literal sentences',
        ),
        (
            '$ISSUES issues found (non-blocking)',
            'an integer count and a literal tail',
        ),
        (
            '$PYTEST_EXIT',
            'an integer exit code',
        ),
        (
            '$NODE_EXIT',
            'an integer exit code',
        ),
        (
            '$coverage',
            'a coverage percentage parsed out of the report',
        ),
        (
            '$MYPY_EXIT',
            'an integer exit code',
        ),
        (
            'full',
            'one of four literals, written literally',
        ),
        (
            'lessons-only',
            'one of four literals, written literally',
        ),
        (
            'ci-only',
            'one of four literals, written literally',
        ),
        (
            'js-deps-only',
            'one of four literals, written literally',
        ),
        (
            'pass',
            'a literal word, written literally by each branch',
        ),
        (
            'fail',
            'a literal word, written literally by each branch',
        ),
        (
            'skipped',
            'a literal word, written literally by each branch',
        ),
    ),
    "pr-shape-notify.yml": (
        (
            '${PR}',
            'an integer',
        ),
        (
            '${SHA}',
            'a 40-char sha',
        ),
        (
            'false',
            'a literal `true`/`false`, written literally',
        ),
        (
            'true',
            'a literal `true`/`false`, written literally',
        ),
    ),
    "provenance-gate.yml": (
        (
            '$ADDED',
            'a newline-delimited list of file paths, one per line — the value *is* the list, and it is read back with `mapfile`',
        ),
        (
            '$MODIFIED',
            'the same',
        ),
    ),
    "publish-dataset.yml": (
        (
            '$VERSION',
            'a semver from the release manifest',
        ),
    ),
    "publish-mcp-registry.yml": (
        (
            '$VERSION',
            'a semver from the release manifest',
        ),
    ),
    "registry-drift-watch.yml": (
        (
            '',
            "`compare_exit`/`attempts` integers, plus `report` as a heredoc with a per-run terminator (`REPORT_$(head -c 8 /dev/urandom ...)`) -- the report is a third party's scraped page",
        ),
    ),
    "release-please.yml": (
        (
            '$VERSION',
            "a semver from release-please's manifest",
        ),
        (
            'false',
            'a literal `true`/`false`, written literally',
        ),
        (
            'true',
            'a literal `true`/`false`, written literally',
        ),
        (
            'failure',
            'a literal word from the branch',
        ),
        (
            'success',
            'a literal word from the branch',
        ),
    ),
    "seo-watch.yml": (
        (
            '$?',
            'a shell exit status',
        ),
        (
            'false',
            'a literal `true`/`false`, written literally',
        ),
        (
            'true',
            'a literal `true`/`false`, written literally',
        ),
    ),
    "site-health.yml": (
        (
            '$status',
            'an integer exit code',
        ),
    ),
    "sync-d1.yml": (
        (
            '$EXISTING',
            'a D1 database uuid',
        ),
        (
            '$NEW_ID',
            'a D1 database uuid',
        ),
    ),
    "update-badges.yml": (
        (
            '$LESSON_COUNT',
            'a count',
        ),
        (
            '$DOMAIN_COUNT',
            'a count',
        ),
        (
            '$TOOL_COUNT',
            'a count',
        ),
    ),
    "update-lessons.yml": (
        (
            'false',
            'a literal `true`/`false`, written literally',
        ),
        (
            'true',
            'a literal `true`/`false`, written literally',
        ),
    ),
}
def _workflows() -> list[Path]:
    files = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
    assert files, f"no workflow files under {WORKFLOWS}; this gate is now vacuous"
    return files


@dataclass(frozen=True)
class Write:
    path: Path
    job: str
    step: str
    script: str      # the whole `run:` body, which is where a helper or a sanity read lives
    line: str        # the physical line carrying the write, stripped
    lineno: int


def _steps() -> list[tuple[Path, str, str, str]]:
    out = []
    for path in _workflows():
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or not isinstance(doc.get("jobs"), dict):
            continue
        for job_name, job in doc["jobs"].items():
            if not isinstance(job, dict):
                continue
            for step in job.get("steps") or []:
                if isinstance(step, dict) and isinstance(step.get("run"), str):
                    out.append((path, job_name, str(step.get("name", "<unnamed>")), step["run"]))
    return out


def _code_lines(script: str) -> list[tuple[int, str]]:
    """(1-based offset, line) for every line that is not a comment.

    Comments are stripped first, for the reason `tests/test_workflow_env_is_used.py` gives: the fix
    for this defect quotes the defective line in a comment, and a gate reading raw text would be
    satisfied by the prose describing what it is looking for. Measured on this file's own subject —
    the comment above the `EXPECT_VERSION` write contains the old `$(node -p …) >> "$GITHUB_ENV"`
    verbatim.
    """
    kept = []
    for idx, raw in enumerate(script.splitlines(), start=1):
        if raw.lstrip().startswith("#"):
            continue
        kept.append((idx, raw.rstrip()))
    return kept


def _writes() -> list[Write]:
    out: list[Write] = []
    for path, job, name, script in _steps():
        for lineno, line in _code_lines(script):
            if WRITE.search(line):
                out.append(Write(path, job, name, script, line.strip(), lineno))
    return out


def _collapsers(script: str) -> set[str]:
    """Functions in this script whose body collapses a value to one line."""
    declared = set(re.findall(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(\)\s*\{", script, re.M))
    out = set()
    for fn in declared:
        body = re.search(rf"^\s*{re.escape(fn)}\s*\(\)\s*\{{(.*)$", script, re.M)
        if body and COLLAPSE_CALL.search(body.group(1)):
            out.add(fn)
    return out


# The printed text, without the write at the end: `echo "NAME=v" >> "$GITHUB_OUTPUT"` -> `echo "NAME=v"`.
PRINTED = re.compile(r"^(?P<printed>.*?)\s*(?:>>|>)\s*\"?[^\s\"]*GITHUB_(?:ENV|OUTPUT)[^\s\"]*\"?\s*$")


GROUP_WRITE = re.compile(r"^(?:\}|\{\s*$)")


def _is_named(line: str) -> tuple[bool, str]:
    """(is this a `NAME=value` line?, the value expression when it is).

    A `{ ... } >> "$GITHUB_OUTPUT"` group is neither: its body is a list of named lines, each
    reviewed on its own, so the braces are marked as named with an empty value. That keeps the
    byte-for-byte rule below from demanding a round trip of a group that only writes name=value.
    """
    if GROUP_WRITE.match(line.strip()):
        return True, ""
    # What `echo` is asked to print, without its quotes: `echo "NAME<<EOF"` prints `NAME<<EOF`.
    m = PRINTED.match(line)
    printed = m.group("printed") if m else line
    m_q = PRINTED_BARE.match(printed)
    if m_q:
        printed = m_q.group(1) + m_q.group(2) + m_q.group(3) + m_q.group(2)
    m = NAMED_ECHO.match(printed)
    if m:
        return True, m.group("value") if m.group("open") else m.group("bare_value")
    m = NAMED_PRINTF_BARE.match(printed)
    if m:
        # A trailing `\n` in the format is the line terminator, not part of the value.
        return True, m.group("literal").removesuffix("\\n")
    m = NAMED_PRINTF.match(printed)
    if m:
        return True, printed[m.end():]
    return False, ""


def _printed_content(line: str) -> str:
    """What the write prints, with the `echo`/quotes and the redirect taken off.

    The allowlist has to be able to speak about *unnamed* writes too (`echo "$RESULT"`,
    `echo "result<<EOF"`, `echo "EOF"`) — those are the body/closer of a heredoc, where a value
    with no `NAME=` on it still lands in the file byte for byte. For a named write this returns
    `NAME=value`; for an unnamed one it returns the printed text itself.
    """
    m = PRINTED.match(line)
    printed = m.group("printed") if m else line
    m_q = PRINTED_BARE.match(printed)
    if m_q:
        return m_q.group(3)
    m_e = re.match(r"^\s*echo\s+(?P<text>.*)$", printed)
    if m_e:
        return m_e.group("text").strip()
    return printed.strip()


def _value_is_safe(value: str, script: str) -> bool:
    if COLLAPSE_CALL.search(value):
        return True
    helpers = _collapsers(script)
    return any(re.search(rf"\b{re.escape(h)}\b", value) for h in helpers)


def _allowed(write: Write) -> str | None:
    """The reviewed reason this write's value cannot split the line, or None.

    Matched on the value, not on the whole line: `echo "needed=false"` and
    `echo "changed=false"` are the same claim, and listing a line means the entry goes stale the
    first time somebody re-points the variable — which is the moment the claim needs re-checking
    anyway. An empty value is matched against the empty printed value, since a bare name with a
    literal on the other side of `=` is a reviewed shape of its own.
    """
    named, value = _is_named(write.line)
    printed = _printed_content(write.line)
    candidates: set[str] = set()
    if named:
        candidates.add(value)
    if printed:
        candidates.add(printed)
    for text, why in SAFE_WRITES.get(write.path.name, ()):
        if text in candidates:
            return why
    return None


# ── rule A: a named line is one line ──────────────────────────────────────────────────────────

# Parametrising over the writes is what makes the rules below cover every workflow, rather than the
# ones a person remembered to list.
_WRITES = _writes()


@pytest.mark.parametrize("write", _WRITES, ids=[f"{w.path.name}:{w.lineno}" for w in _WRITES])
def test_a_named_line_carries_a_value_that_cannot_split_it(write: Write) -> None:
    named, value = _is_named(write.line)
    if not named:
        return  # an unnamed write has no name on it to review; see the rule below
    if _value_is_safe(value, write.script):
        return
    why = _allowed(write)
    assert why, (
        f"{write.path.name}:{write.job}:{write.step} (line {write.lineno}) writes a named value "
        f"into $GITHUB_ENV/$GITHUB_OUTPUT without collapsing it:\n  {write.line}\n  value: {value}\n"
        "  These files are line-oriented: a newline inside the value starts a second "
        "`NAME=value` line, and the second name is the one the value's author chose — that is "
        "GHSA-gg7f-65m5-6q6j. Either collapse the value (`V=$(… | tr -d '\\r\\n')`, or the file's "
        "own `one_line()` helper) and tighten it to its expected shape (a semver, an integer, a "
        "git ref), or add the value to SAFE_WRITES in tests/test_workflow_env_output.py with the "
        "reason it cannot carry a newline. Do not delete the rule, and do not offer the value's "
        "producer as the reason."
    )


# ── rule B: a `NAME<<TERM` heredoc needs a terminator the value cannot forge ──────────────────


HEREDOC = re.compile(r"<<-?\s*'?\"?(?P<term>[A-Za-z_][A-Za-z0-9_]*)'?\"?")


@pytest.mark.parametrize("write", _WRITES, ids=[f"{w.path.name}:{w.lineno}" for w in _WRITES])
def test_a_heredoc_has_a_terminator_the_content_cannot_forge(write: Write) -> None:
    """The documented way to write a multi-line value — and the way `adopt-pr.yml` was exploited.

    A value containing the terminator line closes the heredoc early; everything after it becomes
    free-standing lines of the output file, which is how a PR title put `GIT_CONFIG_*` into `git`'s
    environment. The gate cannot tell a value from a script, so it asks whether the terminator is
    generated per run (`REPORT_EOF="REPORT_$(head -c 8 /dev/urandom …)"`) or is the fixed literal
    `EOF`, and the entry in `SAFE_WRITES` has to say why a fixed terminator is enough.
    """
    m = HEREDOC.search(write.line)
    if not m:
        return
    term = m.group("term")
    generated = term != "EOF" and bool(re.search(rf"{re.escape(term)}=", write.script))
    if generated:
        return
    _named, value = _is_named(write.line)
    why = _allowed(write)
    assert why, (
        f"{write.path.name}:{write.job}:{write.step} (line {write.lineno}) opens a heredoc whose "
        f"terminator (`{term}`) the content could forge:\n  {write.line}\n"
        "  A value carrying that line ends the heredoc early and the runner then rejects the whole "
        "output file — discarding **every** output of the step, including the status that would "
        "have reported a real failure. Generate the terminator per run, or record in SAFE_WRITES "
        "why this content cannot contain it."
    )


# ── rule C: an unnamed write keeps the bytes, or is not read as lines at all ──────────────────


CONSUMER_READ = re.compile(r"\bmapfile\b|\breadarray\b|while\s+IFS=[^;]*read\s+-r")


def _round_trip_is_proven(script: str) -> bool:
    """The consumer reads the file back and compares bytes, rather than trusting `$(cat …)`.

    `$(cat file)` strips *every* trailing newline; an empty file becomes a missing variable. A
    consumer that does not notice is reading a value nobody wrote — the shape measured in
    `intake-auto-review.yml`, where `OUTPUT=$(cat "$GITHUB_OUTPUT")` was added and removed again
    inside one review because it could not prove the bytes survived.
    """
    if not CONSUMER_READ.search(script):
        return False
    return bool(
        re.search(r"\$\{\w+%\$'\\n'\}", script)            # ${X%$'\n'} — one byte dropped
        and re.search(r"printf\s+'%s'", script)                 # written back, no newline added
        and re.search(r"^\s*cmp\b|\bdiff\s+-q\b|\bgrep\s+-qx?\b", script, re.M)  # then compared
    )


@pytest.mark.parametrize("write", _WRITES, ids=[f"{w.path.name}:{w.lineno}" for w in _WRITES])
def test_an_unnamed_write_keeps_its_bytes(write: Write) -> None:
    named, _value = _is_named(write.line)
    if named:
        return
    if _allowed(write) or _round_trip_is_proven(write.script):
        return
    assert False, (
        f"{write.path.name}:{write.job}:{write.step} (line {write.lineno}) writes a value with no "
        f"`NAME=` on it, so the gate cannot see what lines it produces:\n  {write.line}\n"
        "  Either the value is a fixed set of named lines the reader can check (record it in "
        "SAFE_WRITES), or the step must read the file back and prove the round trip "
        "(`${X%$'\\n'}`, `printf '%s'`, `cmp`). A consumer that collects the file with `$(cat …)` "
        "into an array splits on whitespace and drops trailing newlines, so it reads something "
        "nobody wrote."
    )


# ── the gate's own coverage ──────────────────────────────────────────────────────────────────


def test_the_gate_sees_the_writes_that_exist() -> None:
    """Otherwise every rule above passes on an empty list."""
    writes = _writes()
    assert len(_workflows()) > 40, f"only {len(_workflows())} workflows parsed"
    assert len(writes) > 100, (
        f"only {len(writes)} $GITHUB_ENV/$GITHUB_OUTPUT writes found across "
        f"{len(_workflows())} workflows. The workflows write to those files in well over a "
        "hundred places; if the count collapsed, `SINK` or the YAML parsing changed and this "
        "gate is checking a fraction of the surface it was written for."
    )
    assert any(w.path.name == "intake-auto-review.yml" for w in writes)
    assert any(w.path.name == "misakanet-setup-ci.yml" for w in writes)


def test_the_safe_list_does_not_go_stale() -> None:
    """An exception outlives the code it was written for, and then it is a hole.

    Each entry is a claim about a line. If the line changes, the claim stops applying — and the
    gate silently stops checking a value whose safety was never re-established. So a stale entry
    is an error, not a tidy-up, and every entry has to carry its reason.
    """
    live = {_is_named(w.line)[1] for w in _WRITES if _is_named(w.line)[0]}
    live |= {_printed_content(w.line) for w in _WRITES if not _is_named(w.line)[0]}
    reasons = {why for entries in SAFE_WRITES.values() for _text, why in entries}
    listed = {text for entries in SAFE_WRITES.values() for text, _why in entries}
    stale = sorted(text for text in listed if text not in live)
    assert not stale, (
        f"SAFE_WRITES lists values that no longer appear in any write: {stale}. Remove them, or "
        "re-establish what the code does now — an exception to a rule must not outlive the line "
        "it was written for."
    )
    for wf, entries in SAFE_WRITES.items():
        for text, why in entries:
            assert why.strip(), f"SAFE_WRITES[{wf!r}][{text!r}] has no reason recorded"
    assert len(reasons) > 30, "the reasons collapsed to a handful of boilerplate strings"


def test_the_vocabulary_the_gate_accepts_is_the_vocabulary_the_fix_uses() -> None:
    """The self-test of the *reader*: does `_is_named` / `_value_is_safe` see what they claim?

    Every mutation below is a line this repository actually carried, or the closest spelling of
    it. Without this, a `NAMED_ECHO` regex that matched nothing would pass the two rules above on
    every workflow in the directory — which is precisely how the first version of
    `tests/test_workflow_script_injection.py` shipped, and the reason its self-test exists.
    """
    must_be_named = [
        'echo "EXPECT_VERSION=$(node -p "require(\'./packages/misakanet-setup/package.json\').version")" >> "$GITHUB_ENV"',
        'echo "lesson_title=$LESSON_TITLE" >> "$GITHUB_OUTPUT"',
        'echo "kind=$KIND" >> "$GITHUB_OUTPUT"',
        "echo \"scores=$SCORES\" >> $GITHUB_OUTPUT",
        "printf 'empty=no\\n' >> \"$GITHUB_OUTPUT\"",
    ]
    for line in must_be_named:
        named, value = _is_named(line)
        assert named, f"_is_named does not read {line!r} as a named write"
        assert value, f"_is_named found no value in {line!r}"

    must_not_be_named = [
        'echo "$RESULT" >> "$GITHUB_OUTPUT"',
        'cat report.txt >> "$GITHUB_OUTPUT"',
        'python3 - >> "$GITHUB_OUTPUT"',
    ]
    for line in must_not_be_named:
        assert not _is_named(line)[0], f"_is_named mistakes {line!r} for a named write"

    collapses = "one_line() { printf '%s' \"$1\" | tr -d '\\r\\n'; }"
    assert _value_is_safe('$(one_line "$KIND")', collapses)
    assert _value_is_safe("$(printf '%s' \"$V\" | tr -d '\\r\\n')", "")
    assert _value_is_safe("$(printf '%s' \"$V\" | head -n 1)", "")
    assert _value_is_safe("REPORT_EOF", "") is False
    assert _value_is_safe('$(cat /tmp/body)', collapses) is False


def test_the_sink_is_recognised_in_every_spelling_in_use() -> None:
    for line in [
        'echo "a=1" >> "$GITHUB_OUTPUT"',
        "echo \"a=1\" >> $GITHUB_OUTPUT",
        'echo "a=1" >> "${GITHUB_OUTPUT:-/dev/null}"',
        'echo "A=1" >> "$GITHUB_ENV"',
        '  } >> "$GITHUB_ENV"',
    ]:
        assert WRITE.search(line), f"WRITE does not recognise {line!r}: the sink would go unscanned"

    for line in [
        'echo "a=1" > /tmp/out',
        'python3 - >> "$GITHUB_STEP_SUMMARY"',
        'cat "$RUNNER_TEMP/x" | tee -a report.txt',
    ]:
        assert not WRITE.search(line), f"WRITE mistakes {line!r} for a step-output write"


# ── guard the guard: the shipped text, with the defect put back ───────────────────────────────


def _shipped(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _offences(script: str) -> list[str]:
    """Every rule-A offence in one script, as `lineno: line`."""
    out = []
    collapsers = _collapsers(script)
    for lineno, line in _code_lines(script):
        if not WRITE.search(line):
            continue
        stripped = line.strip()
        named, value = _is_named(stripped)
        if not named:
            continue
        if COLLAPSE_CALL.search(value):
            continue
        if any(re.search(rf"\b{re.escape(h)}\b", value) for h in collapsers):
            continue
        out.append(f"{lineno}: {stripped}")
    return out


def _review_step() -> str:
    """The `Run auto-review` step's body out of the shipped workflow, as YAML gives it."""
    doc = yaml.safe_load(_shipped("intake-auto-review.yml"))
    for step in doc["jobs"]["auto-review"]["steps"]:
        if step.get("id") == "review":
            return step["run"]
    raise AssertionError("the `Run auto-review` step is gone; this self-test no longer reads it")


def _step_writes(script: str) -> list[str]:
    """Every name this step writes into `$GITHUB_ENV` / `$GITHUB_OUTPUT`, comments excluded.

    The step's comments name the fields that were removed (that is what a comment is for), so a
    substring search over the raw body would find `lesson_title` in the prose explaining its
    absence — the standing correction this repository has had to make five times.
    """
    names = []
    for _lineno, line in _code_lines(script):
        if not WRITE.search(line):
            continue
        named, _value = _is_named(line.strip())
        if named:
            names.append(line.strip())
    return names


def test_the_rule_flags_the_expact_version_line_that_shipped() -> None:
    """The real defect, replayed on the real file.

    `misakanet-setup-ci.yml` read the version out of the pull request's own `package.json` and
    wrote it verbatim. The fix collapses it **and** checks it is a semver; this test asserts both,
    because a collapse alone leaves an absurd value flowing into `--expect-version`, and a semver
    check alone would still hand a multi-line string to the file if the check were ever loosened.
    """
    text = _shipped("misakanet-setup-ci.yml")
    assert "tr -d '\\r\\n'" in text, "the collapse is gone from the shipped workflow"
    assert "is not a semver" in text, "the semver check is gone from the shipped workflow"

    old = (
        '          echo "EXPECT_VERSION=$(node -p "require(\'./packages/misakanet-setup/'
        'package.json\').version")" >> "$GITHUB_ENV"\n'
    )
    assert old not in text, "the old line is still there"
    mutated = text.replace(
        '          echo "EXPECT_VERSION=$EXPECT_VERSION" >> "$GITHUB_ENV"\n', old
    )
    assert mutated != text, "the mutation did not take: the fixed line moved"

    doc = yaml.safe_load(mutated)
    scripts = [
        step["run"]
        for job in doc["jobs"].values()
        for step in job.get("steps") or []
        if isinstance(step, dict) and isinstance(step.get("run"), str)
    ]
    offences = [o for script in scripts for o in _offences(script)]
    assert offences, "the gate did not fire on the line it exists to catch"
    assert any("EXPECT_VERSION=$(node -p" in o for o in offences), offences


def test_the_rule_flags_the_lesson_title_line_that_shipped() -> None:
    """An issue-body value, written as a named line, with nothing between the two.

    `lesson_title` came from `json.load(sys.stdin)['lesson_title']` of a review of an **issue
    body**; `echo "lesson_title=$LESSON_TITLE"` put it into the step output file. The same pass
    wrote `lesson_domain` and `lesson_tags`. All three are gone — nothing read them — and the
    remaining values go through `one_line()`. Both halves are asserted: the mutation must be red,
    and the shipped step must not carry the fields back.
    """
    shipped = _review_step()
    written = "\n".join(_step_writes(shipped))
    assert "lesson_title" not in written and "lesson_domain" not in written, (
        "`lesson_title` is back in the `Run auto-review` step. No step in this repository reads "
        "it; if one now does, it must be written through `one_line()` and the entry in "
        "SAFE_WRITES must say why the value cannot carry a newline."
    )
    assert 'one_line()' in shipped, "the `one_line()` helper is gone from the step"

    mutated = shipped.replace(
        'echo "final_score=$(one_line "$FINAL_SCORE")" >> "$GITHUB_OUTPUT"\n',
        'echo "final_score=$(one_line "$FINAL_SCORE")" >> "$GITHUB_OUTPUT"\n'
        'echo "lesson_title=$LESSON_TITLE" >> "$GITHUB_OUTPUT"\n',
    )
    assert mutated != shipped, "the mutation did not take: the fixed write moved"
    offences = _offences(mutated)
    assert any("lesson_title=$LESSON_TITLE" in o for o in offences), (
        f"the gate did not fire on `echo \"lesson_title=$LESSON_TITLE\"`; it returned {offences}"
    )


def test_the_rule_flags_an_uncollapsed_value_on_a_line_the_gate_can_read() -> None:
    """The near miss: the right variable, the right file, the collapse removed."""
    shipped = _review_step()
    mutated = shipped.replace('$(one_line "$KIND")', "$KIND")
    assert mutated != shipped, "the mutation did not take"
    assert any("echo \"kind=$KIND\"" in o for o in _offences(mutated)), _offences(mutated)


if __name__ == "__main__":  # pragma: no cover - convenience for `python tests/…py`
    import sys

    sys.exit(pytest.main([__file__, "-q"]))
