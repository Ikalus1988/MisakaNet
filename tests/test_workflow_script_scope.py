#!/usr/bin/env python3
"""A `github-script` body may not redeclare the names the action already puts in scope.

The defect this pins, measured live (2026-12-02)
------------------------------------------------
`.github/workflows/lock-bounty-comments.yml` carried:

    const { github, context } = require('./.github/scripts/detect-spam-comments.js');

`actions/github-script` builds the script with `new AsyncFunction(..., "github", "context", …)`, so
`github` and `context` arrive as **parameters**. Declaring them again is a redeclaration, and
JavaScript resolves that at *parse* time:

    SyntaxError: Identifier 'github' has already been declared
        at new AsyncFunction (<anonymous>)

The step therefore never executed a single line, and neither the module nor the workflow could tell
anyone: run 46816312654 shows the error and nothing else. Measured over the workflow's whole life —
**44 failures in its first 50 runs, zero successes** — so the spam guard it was written for never
fired once. That is precisely the shape #5983's own commit message says it set out to avoid
("a guard that fails open on its own missing dependency").

Why nothing caught it
---------------------
Everything that ran, passed, and each check measures something adjacent:

* `tests/test_workflow_files_are_parseable.py` asks whether the **YAML** parses — it does;
* `tests/test_workflow_gh_script_contexts.py` asks whether a body reads `github.event` — a
  different mistake, and this body does not;
* #5983's own verification ran `node --check .github/scripts/detect-spam-comments.js` on the
  **module**, which is valid on its own. Nothing had ever parsed the *inline body*.

The rule
--------
For every `script: |` body in `.github/workflows/*.yml`, a **top-level** `const` / `let` / `var` (or
`function` / `class`) may not declare one of the names `actions/github-script` injects:

    github  context  core  exec  glob  io  require  fetch  getOctokit  octokit

Top level is the scope that matters: the body is wrapped in one function whose parameters are those
names. A *nested* `function draw(context) {…}` is a new scope and is not this defect, so the check
only looks at declarations whose indentation equals the body's own base indent.

Deliberately not a JavaScript parser
-----------------------------------
`node` is not installed in the required cross-platform matrix (`.github/workflows/ci-cross-platform.yml`
has no `setup-node`), so a gate that shelled out to node would skip there — and a skipped gate reads
as coverage. This reads the text the same way its neighbours do.

What it cannot see: a redeclaration produced by generated code, and any syntax error that is not a
name collision. Both would be caught by actually running the step, which is what
`tests/test_workflow_script_scope.py`'s fixtures are — a red/green pair built from the real files.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml"))

#: The names `actions/github-script` puts in the script's scope as parameters. Declaring one of them
#: with `const`/`let`/`var` inside that same scope is the SyntaxError above.
INJECTED = (
    "github", "context", "core", "exec", "glob", "io",
    "require", "fetch", "getOctokit", "octokit",
)

DECLARATION = re.compile(r"^\s*(?:const|let|var|function|class)\s+")


def script_bodies(text: str) -> list[tuple[int, str]]:
    """Every `script: |` block as (first body line number, body), by indentation.

    Same reading as `tests/test_workflow_gh_script_contexts.py` uses, for the same reason: line
    numbers are what make the failure actionable, and a YAML round-trip loses them.
    """
    bodies: list[tuple[int, str]] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        indent = len(line) - len(line.lstrip(" "))
        if line.strip().startswith("script: |"):
            body: list[str] = []
            cursor = index + 1
            while cursor < len(lines):
                nxt = lines[cursor]
                if nxt.strip() and (len(nxt) - len(nxt.lstrip(" "))) <= indent:
                    break
                body.append(nxt)
                cursor += 1
            bodies.append((index + 2, "\n".join(body)))
            index = cursor
            continue
        index += 1
    return bodies


def declared_names(statement: str) -> list[str]:
    """Names a single declaration introduces, including destructuring.

    `const { github, context } = …`          → github, context
    `const { github: gh } = …`               → gh            (renamed, so legal)
    `const [a, b] = …`                       → a, b
    `const fn = …` / `function fn() {}`      → fn
    """
    text = statement.strip()
    kind = re.match(r"^(const|let|var|function|class)\s+", text)
    if not kind:
        return []
    rest = text[kind.end():].lstrip()
    while rest.startswith("async "):  # `async function name`
        rest = rest[len("async "):].lstrip()

    # Destructuring object: take each key, and the local name when it is renamed.
    if rest.startswith("{"):
        close = rest.find("}")
        if close == -1:
            return []
        names = []
        for part in rest[1:close].split(","):
            part = part.strip()
            if not part or part.startswith("..."):
                # `...rest` introduces `rest`
                if part.startswith("..."):
                    names.append(part[3:].strip())
                continue
            if ":" in part:
                names.append(part.split(":", 1)[1].strip())
            else:
                names.append(part)
        return [n for n in names if n]

    # Destructuring array.
    if rest.startswith("["):
        close = rest.find("]")
        if close == -1:
            return []
        return [p.strip() for p in rest[1:close].split(",") if p.strip()]

    # Plain identifier: `name`, `name = …`, `name(...)` for function/class declarations.
    match = re.match(r"([A-Za-z_$][\w$]*)", rest)
    return [match.group(1)] if match else []


def collisions_in(body: str) -> list[tuple[int, str, str]]:
    """(line offset in body, declared name, statement) for each collision at the body's top level."""
    lines = body.splitlines()
    base_indent = None
    found: list[tuple[int, str, str]] = []
    for offset, line in enumerate(lines):
        if not line.strip() or line.strip().startswith("//"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if base_indent is None:
            base_indent = indent
        if indent != base_indent:
            continue  # a nested scope: its own parameters are not this defect
        if not DECLARATION.match(line):
            continue
        for name in declared_names(line):
            if name in INJECTED:
                found.append((offset, name, line.strip()))
    return found


def workflow_texts() -> list[tuple[Path, str]]:
    return [(path, path.read_text(encoding="utf-8")) for path in WORKFLOWS]


def test_the_workflow_set_is_not_empty() -> None:
    """A rule over zero files passes vacuously and reads as coverage."""
    assert len(WORKFLOWS) >= 20, f"expected the repository's workflows, found {len(WORKFLOWS)}"


def test_the_reader_finds_script_bodies() -> None:
    """If the extractor stopped matching, every assertion below would pass over nothing."""
    total = sum(len(script_bodies(text)) for _, text in workflow_texts())
    assert total >= 10, f"script bodies found across the workflows: {total} — the reader broke"


def test_no_script_body_redeclares_an_injected_name() -> None:
    problems = []
    for path, text in workflow_texts():
        for first_line, body in script_bodies(text):
            for offset, name, statement in collisions_in(body):
                problems.append(
                    f"{path.relative_to(REPO)}:{first_line + offset} redeclares `{name}` — "
                    f"actions/github-script already passes it in, so this is a SyntaxError at "
                    f"parse time and the step never runs:  {statement}"
                )
    assert not problems, (
        "a `script: |` body declares a name `actions/github-script` already provides in that "
        "scope. That is not a runtime bug — the whole step dies before its first line "
        "(measured: 44 of 50 runs failed, 0 succeeded, on lock-bounty-comments.yml):\n  "
        + "\n  ".join(problems)
    )


# ---- fixtures: the rule must be able to go red, and must not fire on legal code ----------------

def test_the_detector_catches_the_shape_that_broke_main() -> None:
    """The exact text from `lock-bounty-comments.yml` before this gate existed."""
    body = """
            const { github, context } = require('./.github/scripts/detect-spam-comments.js');
            const isSpam = await detectSpamComments({ github, context });
    """
    found = [name for _, name, _ in collisions_in(body)]
    assert found == ["github", "context"], found


def test_the_detector_catches_every_declaration_form() -> None:
    for statement, expected in (
        ("const github = 1;", "github"),
        ("let context = 2;", "context"),
        ("var core = 3;", "core"),
        ("function exec() {}", "exec"),
        ("class glob {}", "glob"),
        ("const { context: ctx } = x;", "context"),
        ("const [io] = x;", "io"),
    ):
        names = [n for _, n, _ in collisions_in("    " + statement)]
        if statement.startswith("const { context: ctx }"):
            assert names == [], "a renamed binding (`context: ctx`) declares `ctx`, which is legal"
            continue
        assert names == [expected], f"{statement} → {names}"


def test_the_detector_does_not_fire_on_legal_code() -> None:
    """The negative control. Without it, 'no problems' could be a rule that never matches."""
    legal = (
        "            const { detectSpamComments } = require('./.github/scripts/x.js');\n"
        "            const isSpam = await detectSpamComments({ github, context });\n"
        "            function draw(context) { const github = 1; return context; }\n"
        "            const renamed = { github: notGithub };\n"
    )
    assert collisions_in(legal) == []


def test_the_detector_ignores_nested_scope_declarations() -> None:
    """A nested `function f(context)` is a new scope — flagging it would make the rule unusable."""
    body = (
        "        const ok = 1;\n"
        "        function inner(context) {\n"
        "          const github = context;\n"
        "          return github;\n"
        "        }\n"
    )
    assert collisions_in(body) == []


def test_the_named_workflow_keeps_its_fix() -> None:
    """A direct assertion on the file that was red, so a revert is reported by name.

    The generic rule above already covers it; this one exists because the failure mode here was
    "nobody owns this workflow" — 44 straight failures and no reader. A named test is the reader.
    """
    text = (REPO / ".github" / "workflows" / "lock-bounty-comments.yml").read_text(encoding="utf-8")
    assert "const { detectSpamComments } = require(" in text, (
        "lock-bounty-comments.yml must require only the function; `github` and `context` are "
        "already declared by actions/github-script"
    )
    assert "const { github, context } = require(" not in text


if __name__ == "__main__":  # pragma: no cover - manual run
    import sys

    sys.exit(__import__("pytest").main([__file__, "-v"]))
