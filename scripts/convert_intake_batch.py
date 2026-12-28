#!/usr/bin/env python3
"""Try to convert every open intake into a lesson, and say why the ones that fail do.

This is the batch half of `docs/maintainer/intake-flywheel.md`. It exists so the flywheel can be
turned on **after** the intake form starts emitting a shape `intake_lesson_to_file.convert()` can
read — not before, because a scheduled job that opens an empty pull request every night is noise in
the one place (the Actions list) where noise hides real failures.

It is deliberately report-first:

* ``--report`` (default) prints what it *would* convert and the skip histogram. Run this first; if
  ``converted`` is 0, the form is the problem and no workflow will fix it.
* ``--write`` writes the lesson files (and nothing else — no branch, no PR, no issue). The caller
  decides whether that is worth a pull request.

The skip histogram is the point. A single number ("3 of 172") says nothing; "162 missing Problem/
Root Cause/Fix, 7 unknown domain, 2 single tag" says which lever to pull.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import intake_lesson_to_file as conv  # noqa: E402
import lesson_gate  # noqa: E402  — the same gate CI runs, so a candidate it would reject is not written

#: Domain guesses by topic keyword. Kept in one place and deliberately crude: a wrong domain is
#: correctable in the pull request, while a converter that refuses everything converts nothing.
DOMAIN_RULES = (
    ("fanuc", ("fanuc", "karel", "maketp", "反编译", "反汇编", "pc 字节码", "报警")),
    # There is no `macos` domain in `data/domains.json` — a guess that names one is a skip, not a
    # conversion. macOS-specific lessons live under `development`/`devops`.
    ("development", ("macos", "homebrew", "brew ", "p7zip", "bsd grep", "launchd", "appkit")),
    ("windows", ("windows", "powershell", "win32", "wsl", "cmd.exe", ".cmd", "注册表", "盘符")),
    ("dsh", ("dsh", "cordis", "bundle patch", "plugin_manager", "dsh.profile", "superagent")),
    ("feishu", ("feishu", "飞书", "lark-cli", "bitable", "多维表格")),
    ("mcp", ("mcp", "json-rpc", "streamable", "tool call")),
    ("cloudflare-worker", ("wrangler", "cloudflare worker", "workers kv", "isolate")),
    ("docker", ("docker", "dockerfile")),
    ("python", ("python", "pip ", "pytest", "traceback")),
    ("mobile", ("ios", "android", "xcode", "ipa ")),
    ("rag", ("rag ", "embedding", "chroma", "向量")),
    ("devops", ("git ", " ci ", "workflow", "pnpm", "npm ", "gitleaks", "curl")),
    ("agent", ("agent", "prompt", "llm")),
)


#: Metadata header fields written by the intake form: they describe the submission, not its topic.
#: `**Source:** mcp` must not make every intake an MCP lesson.
_DOMAIN_METADATA_RE = re.compile(
    r"(?m)^\*\*(?:Kind|Source|Dedup|Contributor|Domain|Title|Tags|Tags|Trigger|Language):\*\*.*$")

#: Industrial-robot sources and vendors. There is no `robotics` domain in `data/domains.json`;
#: `automation` is the industrial-automation bucket this corpus already uses (`fanuc` keeps its own
#: dedicated domain, checked first below).
_ROBOT_BRAND_RE = re.compile(
    r"\b(?:kuka|abb|yaskawa|motoman|kawasaki|nachi|mitsubishi|st[aä]ubli|daihen)\b", re.IGNORECASE)
_ROBOT_TERMS = (
    "robot-forum", "robotforum", "robotware", "iiqworks", "iiqka", "roboguide",
    "krc", "irc5", "s4c", "dx100", "dx200", "yrc1000", "smartpad",
)


def infer_domain(text: str) -> str:
    """Topic domain from the submission content — never its footer or metadata header.

    Measured on the 2026-12-28 robot-forum burst (#7103, #7113, #7116, #7207, #7240 …): every
    body ends with `_Submitted via remote MCP (mimo)_`, so the `mcp` keyword rule matched *after*
    no industrial-robot brand matched and published KUKA/ABB/Yaskawa lessons under `mcp`.
    """
    cleaned = conv.clean(text or "")
    cleaned = _DOMAIN_METADATA_RE.sub("", cleaned)
    lowered = cleaned.lower()
    # FANUC owns a dedicated canonical domain and its rule has always been first.
    fanuc_domain, fanuc_keys = DOMAIN_RULES[0]
    if any(key in lowered for key in fanuc_keys):
        return fanuc_domain
    if _ROBOT_BRAND_RE.search(lowered) or any(term in lowered for term in _ROBOT_TERMS):
        return "automation"
    for domain, keys in DOMAIN_RULES[1:]:
        if any(key in lowered for key in keys):
            return domain
    return ""


def is_convertible(row: dict) -> bool:
    """An intake is convertible when it is an `[Intake]` issue that did not escalate to a decision.

    Some intakes become `decision` issues (2026-11-10 label audit: #4639 and #4629 carry both
    `mcp-intake` and `decision`). They are still intakes by origin but their content is a question
    for the owner, not a lesson: converting one would publish a decision as advice. `decision`
    therefore wins over the intake label here.
    """
    labels = {label.get("name") for label in (row.get("labels") or []) if isinstance(label, dict)}
    return str(row.get("title", "")).startswith("[Intake]") and "decision" not in labels


#: How many issues one `gh issue list` call asks for. **A page size, not a budget**: the queue is what
#: it is, and a page that comes back exactly full is a truncation signal (see `open_intakes`).
#: Measured 2026-11-22: 469 open `mcp-intake` issues against the old default of 300, which made the
#: batch see the newest 300 only — 74 intake-shaped reports instead of 183, and `convertible 0`
#: instead of 6. Same failure as #5486 ("read a 200-character prefix of a 660-line list, and called it
#: 'nothing to do'"), and the reason the number is now well above the queue rather than just above it.
PAGE_LIMIT = 1000


def open_intakes(limit: int = PAGE_LIMIT) -> list[dict]:
    out = subprocess.run(
        ["gh", "issue", "list", "--repo", "Ikalus1988/MisakaNet", "--state", "open",
         "--label", "mcp-intake", "--limit", str(limit),
         "--json", "number,title,body,labels"],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise SystemExit(f"gh issue list failed: {out.stderr[:300]}")
    rows = json.loads(out.stdout or "[]")
    if limit and len(rows) >= limit:
        # A full page is indistinguishable from a queue that ends there — and the difference is
        # invisible in the output, because both print "scanned N" and then a histogram of why the
        # prefix it did read was unconvertible. Fail instead of reporting on a prefix: a wrong
        # "nothing convertible" is worse than a red run nobody can mistake for progress.
        raise SystemExit(
            f"gh returned {len(rows)} issues, exactly the --limit ({limit}): the page may be "
            f"truncated, so every number this run prints would describe a prefix of the queue, not "
            f"the queue. Re-run with a larger --limit.")
    return [row for row in rows if is_convertible(row)]


def precheck_skip(issue: dict, record: dict, repo: Path = REPO) -> str | None:
    """The reason this candidate must not be written, or None when it may be.

    Gate **before** writing, with the gate's own rules. A batch that skipped this step opened a pull
    request carrying a lesson CI refuses — measured twice: 2026-11-02 (a body under the 400-character
    floor) and 2026-11-16 (`#5104`, 23 files, two rules this list did not ask about):

    * **one intake, one lesson.** A lesson converted from an intake another lesson already cites makes
      the conversion receipt ambiguous (`scripts/intake_receipt.py` reads `provenance.issue`).
    * **public surface.** `validate_public_surface` compares the lesson's command names against the
      vocabulary **from the base ref**, so a new lesson's own words never enter its own answer key.

    Both are the gate's functions, not a reimplementation: the two checkers drifted apart precisely
    because this module used to ask a shorter list of questions.
    """
    if not lesson_gate.validate_content_len(record["content"], lesson_gate.MIN_NEW_LESSON_CHARS):
        return "would fail the lesson gate"
    if lesson_gate.validate_sections(record["content"]):
        return "would fail the lesson gate"
    if lesson_gate.validate_section_content(record["content"]):
        return "would fail the lesson gate"
    if lesson_gate.find_duplicate_intake_claim(str(issue["number"]), repo):
        return "intake already cited by a lesson"
    rendered = conv.render(record, created="2026-11-16")
    frontmatter, _body = lesson_gate.parse_frontmatter(rendered)
    if lesson_gate.validate_public_surface(frontmatter, rendered, repo):
        return "would fail the lesson gate (public surface)"
    return None


#: Skip reasons that no amount of re-reading can fix: the submission is missing something only the
#: reporter can supply (a section, a tag, a public name). Everything here is actionable *by the
#: author*, which is why `needs-salvage` is the right state rather than a silent skip.
STRUCTURAL_SKIP = (
    "missing Root Cause",
    "missing Root Cause/Fix",
    "missing Fix",
    "missing Problem",
    "no tag",
    "would fail the lesson gate",
    "would fail the lesson gate (public surface)",
)


def is_structural_skip(reason: str) -> bool:
    """Can the reporter still rescue this, by editing the submission? Then it is `needs-salvage`."""
    return reason.strip() in STRUCTURAL_SKIP


def label_unconvertible(skipped_numbers: dict[str, list[int]], *, runner=None,
                        labels: tuple[str, ...] = ("auto-rejected", "needs-salvage")) -> int:
    """Record the batch's verdict on the issues themselves. Returns how many were labelled.

    This is the half that was missing: the batch said "105 missing Root Cause" in a log line every
    two hours and the queue kept the issues open forever, because a verdict that is only printed is
    not a state. Labelling is idempotent (`--add-label` on a labelled issue is a no-op), writes no
    comment (a hundred comments is noise, and the closing comment 7 days later explains itself),
    and starts the clock that `close_settled_intakes.salvage_expired` reads.

    Two labels, because they answer two different readers: `auto-rejected` puts the issue on the
    salvage digest's own list (so it is *visible* while the window runs) and `needs-salvage` is the
    guard whose clock `close_settled_intakes.salvage_expired` reads.

    Only structural reasons are labelled. "intake already cited by a lesson" is not a defect in the
    submission and must not start an expiry.
    """
    run = runner or (lambda args: subprocess.run(args, capture_output=True, text=True,
                                                encoding="utf-8", errors="replace"))
    labelled = 0
    for reason, numbers in skipped_numbers.items():
        if not is_structural_skip(reason):
            continue
        for number in numbers:
            proc = run(["gh", "issue", "edit", str(number),
                        *[flag for label in labels for flag in ("--add-label", label)]])
            if proc.returncode == 0:
                labelled += 1
    return labelled


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="write the lesson files")
    ap.add_argument("--limit", type=int, default=PAGE_LIMIT,
                    help="page size for the gh call; a full page is refused as possible truncation")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--label-unconvertible", action="store_true",
                    help="label every structural skip `needs-salvage` so the 7-day window "
                         "(`close_settled_intakes.salvage_expired`) starts; no comments")
    args = ap.parse_args(argv)

    canonical = set(json.loads((REPO / "data" / "domains.json").read_text(encoding="utf-8"))["canonical"])
    issues = open_intakes(args.limit)
    overrides: dict[str, dict] = {}
    writable: list[dict] = []
    skips: collections.Counter = collections.Counter()
    #: reason → issue numbers, so a verdict the machine reached can be *recorded* instead of being
    #: printed once and forgotten. The label is the state (`needs-salvage`), and its clock is what
    #: closes the issue 7 days later if nobody fixes the shape.
    skipped_numbers: dict[str, list[int]] = collections.defaultdict(list)

    for issue in issues:
        domain = infer_domain(f"{issue['body']} {issue['title']}")
        record, notes = conv.convert(issue, canonical, {"domain": domain} if domain else None)
        if record is None:
            reason = notes[0].split("(")[0][:60]
            skips[reason] += 1
            skipped_numbers[reason].append(int(issue["number"]))
            continue
        reason = precheck_skip(issue, record)
        if reason:
            skips[reason] += 1
            skipped_numbers[reason].append(int(issue["number"]))
            continue
        overrides[str(issue["number"])] = {"domain": record["domain"]}
        writable.append(issue)

    written = 0
    if args.write and writable:
        queue = Path("/tmp/intake-batch-issues.json")
        queue.write_text(json.dumps(writable, ensure_ascii=False), encoding="utf-8")
        ov = Path("/tmp/intake-batch-overrides.json")
        ov.write_text(json.dumps(overrides, ensure_ascii=False), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(REPO / "scripts" / "intake_lesson_to_file.py"),
             "--issues-json", str(queue), "--overrides", str(ov), "--write"],
            cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(result.stdout[-2000:], file=sys.stderr)
        written = result.stdout.count("   ")

    labelled = 0
    if args.label_unconvertible:
        labelled = label_unconvertible(skipped_numbers)

    report = {
        "labelled": labelled,
        "scanned": len(issues),
        "converted": len(writable),
        "written": written,
        "skipped": sum(skips.values()),
        "by_reason": dict(skips.most_common()),
        "numbers": [row["number"] for row in writable],
        "skipped_numbers": {reason: nums for reason, nums in sorted(skipped_numbers.items())},
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print(f"scanned {report['scanned']} open intake(s) — convertible {report['converted']}, "
              f"skipped {report['skipped']}")
        for reason, count in skips.most_common():
            print(f"  {count:4d}  {reason}")
        if report["converted"] == 0:
            print("\n0 convertible is the form's answer, not the converter's: see "
                  "docs/maintainer/intake-flywheel.md §4 L1.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
