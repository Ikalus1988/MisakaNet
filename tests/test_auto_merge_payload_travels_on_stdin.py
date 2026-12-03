#!/usr/bin/env python3
"""The lesson auto-merge channel must not pass its payload through a shell argument.

Why this file exists (2026-12-03)
---------------------------------
`auto-merge-lessons.yml` built the decision payload, wrote it to `payload.json`, and then invoked
the judge as

    python3 scripts/lesson_pr_mergeable.py --json "$(cat "$TMP/payload.json")"

On PR #6148 (366 changed files) the indented payload came to **133,302 bytes**. Linux's per-argument
limit is `MAX_ARG_STRLEN = 131,072`, so `execve` failed, bash reported

    python3: Argument list too long

and `$?` was **126** — which the workflow's `case` reads as *"unexpected verdict … refusing to act"*.
The job went red with a refusal on a pull request that was in fact fine.

Three properties made this worth a gate rather than just a fix:

* **it scales the wrong way** — it appears only on the largest lesson pull requests, which are the
  ones where a silently-missed merge costs the most;
* **it reports the wrong thing** — the log says "unexpected verdict", not "argument too long", so the
  first reader looks at the judge instead of at the call site;
* **the fix already existed** — `--json -` reads stdin, and had been supported since the judge was
  written. Nothing enforced that the workflow used it.

What is pinned below is the *shape of the call*, because the failure is in how the payload travels,
not in what it contains. A size assertion would have to pick a number, and the next reader would
wonder whether 131,072 is a fact about this repository or about Linux.

Mutated 2026-12-03, measured:

| mutation | reddened |
|---|---|
| restore `--json "$(cat …)"` | 2 — the call-site rule **and** the repo-wide rule |
| keep `--json -` but drop the `< file` redirect | 1 — the call-site rule |
| drop `-` support from the judge | 1 — `test_the_judge_still_accepts_dash_for_stdin` |

The first row is why the repo-wide rule exists: the call-site rule alone would have caught the
restore, but a *second* `$(cat …)` call site added elsewhere would not have been.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "auto-merge-lessons.yml"
JUDGE = REPO / "scripts" / "lesson_pr_mergeable.py"


def _code_lines() -> list[str]:
    """The workflow with its comments stripped — a comment may *name* the broken form."""
    text = WORKFLOW.read_text(encoding="utf-8")
    return [line.split("#", 1)[0] for line in text.splitlines()]


def test_the_payload_does_not_travel_as_a_shell_argument() -> None:
    """`--json "$(cat …)"` is capped by MAX_ARG_STRLEN; `--json - < file` is not."""
    call_sites = [line for line in _code_lines() if "lesson_pr_mergeable.py" in line and "--json" in line]
    assert call_sites, "the judge is no longer invoked from this workflow — update this test"
    for line in call_sites:
        assert '--json -' in line, (
            f"`{line.strip()}` passes the payload as a command-line argument. On a 366-file pull "
            "request the indented payload is 133 KB against Linux's 131,072-byte limit, and the "
            "result is `Argument list too long` (exit 126) reported as an unexpected verdict "
            "(#6148, 2026-12-03)")
        assert "<" in line, f"`{line.strip()}` says stdin but does not redirect a file into it"
        assert "$(cat" not in line, f"`{line.strip()}` still shells out to `cat` into the argv"


def test_the_judge_still_accepts_dash_for_stdin() -> None:
    """The workflow's fix depends on this; a judge that dropped `-` would silently restore the bug."""
    source = JUDGE.read_text(encoding="utf-8")
    assert 'raw = sys.stdin.read() if args.payload == "-" else args.payload' in source, (
        "lesson_pr_mergeable.py no longer reads stdin for `--json -`, so the workflow's call site "
        "cannot be changed to it (or was changed back)")
    assert 'or \'-\' to read it from stdin' in source, "the help text lost the stdin contract"


def test_no_workflow_feeds_a_json_payload_through_argv() -> None:
    """The same shape anywhere else would have the same ceiling — checked repo-wide, not just here."""
    offenders = []
    for path in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0]
            if re.search(r"--json\s+\"?\$\(cat\b", code):
                offenders.append(f"{path.name}:{number}: {line.strip()}")
    assert offenders == [], (
        "these invocations pass a JSON payload through argv, which fails at MAX_ARG_STRLEN and "
        "reports as something else entirely:\n  " + "\n  ".join(offenders))
