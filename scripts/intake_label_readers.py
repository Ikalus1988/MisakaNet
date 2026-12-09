#!/usr/bin/env python3
"""Render the digest sections for the two intake labels that nothing else reads.

Both labels are written every day and read by nobody:

* `needs-injection-review` is applied by `workers/register-proxy-sw.js` when the injection scan
  flags an intake, and the only other mention of it in the tree is documentation;
* `ready-to-close` is applied by `scripts/post_intake_receipts.py` once the receipt is posted, and
  the only other reader is that script's own test.

A label nobody reads is a note to self that nobody collects: the flags accumulate, and "waiting
for a human" looks exactly like "nobody knows". This is the reader — not a new dashboard, but two
sections of the daily salvage digest, which is the one intake surface a person already opens.

It lists and explains. It never comments, labels, or closes anything: closing stays a human act
(`docs/maintainer/intake-triage.md` §2), which is why the section says a click is owed rather than
performing the click.

Empty is rendered, not omitted
------------------------------
A section that disappears on a clean day cannot be told apart from a step that silently failed,
so each section prints `none` when the label has no open issue. By the same logic a missing input
file is an **error**, not an empty list: "could not look" must never be printed as "nothing there".

    python3 scripts/intake_label_readers.py \
        --injection-file /tmp/needs_injection_review.json \
        --ready-file /tmp/ready_to_close.json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

INJECTION_LABEL = "needs-injection-review"
READY_LABEL = "ready-to-close"

#: Long titles are cut, not wrapped: a digest line that runs into a paragraph stops being scannable.
TITLE_LIMIT = 60


def _age_days(created_at, now: datetime) -> int | None:
    """Days since the issue was opened, or None when the API did not give a usable date."""
    if not created_at:
        return None
    try:
        then = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
    except ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return max(0, (now - then).days)


def _title(title) -> str:
    """One line, truncated — a newline in a title would break the list it is rendered into."""
    text = " ".join(str(title or "").split()) or "(no title)"
    return text if len(text) <= TITLE_LIMIT else text[:TITLE_LIMIT - 1] + "…"


def _items(issues: list[dict], now: datetime, label: str) -> list[str]:
    lines: list[str] = []
    for issue in issues:
        number = issue.get("number")
        if number is None:
            continue
        age = _age_days(issue.get("createdAt") or issue.get("created_at"), now)
        age_text = "age unknown" if age is None else f"opened {age}d ago"
        lines.append(f"- #{int(number)} {_title(issue.get('title'))} — {age_text}")
    if not lines:
        # Rendered on purpose: "none" is a result, a missing section is an outage.
        lines.append(f"- none — no open issue carries `{label}` right now.")
    return lines


def render_sections(injection_issues: list[dict], ready_issues: list[dict],
                    now: datetime | None = None) -> str:
    """The two sections, always both present, each with at least one line."""
    now = now or datetime.now(UTC)
    out = [
        f"## 🔐 Needs a security review — `{INJECTION_LABEL}` "
        "(this digest is the only reader this label has)",
        "",
        f"The worker writes `{INJECTION_LABEL}` whenever the injection scan flags an intake, and "
        "no script in the repository reads it back. It is surfaced here, on the page a person "
        "already opens, so a flag becomes a decision. This section only lists the intakes; "
        "reviewing them is a human act.",
        "",
        *_items(injection_issues, now, INJECTION_LABEL),
        "",
        f"## ✅ Can be closed — `{READY_LABEL}` "
        "(this digest is the only reader this label has)",
        "",
        f"`scripts/post_intake_receipts.py` applies `{READY_LABEL}` after it posts the receipt, "
        "and nothing reads the label afterwards: the reporter has been told, but the issue stays "
        "open. Closing is a human act (triage §2), so this section makes the outstanding click "
        "visible instead of making it. Nothing here closes an issue.",
        "",
        *_items(ready_issues, now, READY_LABEL),
    ]
    return "\n".join(out)


def _load(path) -> list[dict]:
    p = Path(path)
    if not p.is_file():
        raise SystemExit(
            f"{path}: no issue list to read. The caller writes this file, so a missing one means "
            "the listing failed — that is not the same as an empty list, and must not render as "
            "`none`.")
    try:
        data = json.loads(p.read_text(encoding="utf-8") or "[]")
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{path}: not JSON: {exc}") from exc
    if not isinstance(data, list):
        raise SystemExit(f"{path}: expected a JSON list of issues, got {type(data).__name__}")
    return data


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="render the digest sections for labels that have no other reader")
    parser.add_argument("--injection-file", required=True,
                        help=("`gh issue list --label " + INJECTION_LABEL
                              + " --json number,title,createdAt`"))
    parser.add_argument("--ready-file", required=True,
                        help=f"`gh issue list --label {READY_LABEL} --json number,title,createdAt`")
    args = parser.parse_args(argv)
    # The sections carry emoji headings the digest already uses (📋). A Windows console defaults to
    # GBK, where printing them raises UnicodeEncodeError — a crash that looks like a broken renderer
    # and leaves the sections missing, i.e. exactly the failure mode this script exists to prevent.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(render_sections(_load(args.injection_file), _load(args.ready_file)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
