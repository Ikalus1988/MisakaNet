"""Log harvester for the MisakaNet CLI (--harvest).

Extracted from search_knowledge.py (audit 2026-09-05, T1.1 stage 3): parses
an error log and prints a failure-memory-protocol lesson draft.
"""
import json
import re

from ..redact import redact_text as _redact
from ..tombstone_render import _infer_domain, normalize_domain

# Bounded read: never load an arbitrarily large log into memory at once.
MAX_LOG_BYTES = 5 * 1024 * 1024


def _safe_slug(stem: str) -> str:
    """Turn a log filename stem into a safe, lowercase slug."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(stem).lower()).strip("-")
    return slug[:60].strip("-") or "harvested-log"


def _fence_for(lines: list[str]) -> str:
    """Return a Markdown fence longer than any backtick run inside `lines`."""
    longest = 0
    for line in lines:
        for match in re.finditer(r"`+", line):
            longest = max(longest, len(match.group(0)))
    return "`" * max(3, longest + 1)


def run_harvest(args: list[str]) -> None:
    """--harvest dispatch: parse --from-file and generate a lesson draft."""
    harvest_file = ""
    for i, arg in enumerate(args):
        if arg.startswith("--from-file="):
            harvest_file = arg.split("=", 1)[1]
        elif arg == "--from-file" and i + 1 < len(args):
            harvest_file = args[i + 1]

    if harvest_file:
        harvest_from_file(harvest_file)
    else:
        print("🌾 misaka harvest: Knowledge Harvester")
        print()
        print("  Usage:")
        print("    python3 search_knowledge.py --harvest --from-file <path>")
        print()
        print("  Planned interfaces:")
        print("    misaka harvest --bash-history    Scan $HISTFILE")
        print("    misaka harvest --pipe             Accept stdin")
        print()
        print("  See misaka-protocol.json → ecosystem.tools.harvester for spec.")


def harvest_from_file(filepath: str, domain: str | None = None):
    """Log Harvester prototype — parse error log and generate lesson draft.

    `domain` (optional) is canonicalized via data/domains.json (canonical or alias);
    otherwise the domain is inferred from the error lines and falls back to the
    canonical `devops` default. The old non-canonical `"general"` value was rejected
    by lesson_gate (#3645).
    """
    import datetime as _dt
    from pathlib import Path
    path = Path(filepath)
    safe_filepath = _redact(str(filepath), max_length=2000)
    if not path.exists():
        print(f"❌ File not found: {safe_filepath}")
        return
    if not path.is_file():
        print(f"❌ Not a regular file: {safe_filepath} (expected a log file, got a directory or special file)")
        return

    truncated = False
    try:
        with path.open("rb") as fh:
            raw = fh.read(MAX_LOG_BYTES + 1)
    except OSError as exc:
        print(f"❌ Could not read log file: {safe_filepath} ({exc.__class__.__name__})")
        return
    if len(raw) > MAX_LOG_BYTES:
        raw = raw[:MAX_LOG_BYTES]
        truncated = True
    text = raw.decode("utf-8", errors="replace")
    lines = text.split("\n")

    # Extract lines that look like errors
    error_patterns = [
        r"(error|exception|traceback|failed|failure|fatal|crash|timeout|denied|not\s+found)",
        r"(killed|segfault|oom|out\s+of\s+memory|disk\s+full|permission\s+denied)",
        r"(exit\s+code\s+[1-9]|returned\s+non-zero|signal\s+\d+)",
        r"(traceback|most recent call last)",
    ]
    combined = re.compile("|".join(error_patterns), re.IGNORECASE)

    error_lines = []
    for i, line in enumerate(lines, 1):
        if combined.search(line):
            # Include a few preceding lines of context (not the error line itself)
            start = max(0, i - 3)
            context = lines[start:i - 1]
            error_lines.append((i, line.strip(), context))

    if truncated:
        print(f"⚠️  Log file is larger than {MAX_LOG_BYTES} bytes; truncated to the first {MAX_LOG_BYTES} bytes.")

    if not error_lines:
        print(f"⚠️  No error patterns found in {safe_filepath}")
        print("   Try with a log file, error output, or stack trace.")
        return

    # Generate lesson draft
    query = _redact(path.stem.replace("-", " ").replace("_", " "), max_length=2000)
    safe_query = query[:80]
    print("🌾 Harvest complete!")
    print()

    # Show first 10 errors (redacted so secrets never reach stdout)
    print(f"📋 Found {len(error_lines)} error lines (showing first 10):")
    for lineno, line, _ in error_lines[:10]:
        print(f"  L{lineno}: {_redact(line, max_length=120)}")
    print()

    # Generate failure-memory protocol-compliant lesson draft
    print("=" * 50)
    print("📝 Generated Lesson Draft")
    print("=" * 50)
    # Frontmatter emitted via json.dumps so quotes/backslashes in the title are
    # escaped (the old inline template produced invalid JSON for such titles).
    if domain is not None and str(domain).strip():
        draft_domain = normalize_domain(domain)
    else:
        failure_text = "\n".join(
            [ctx for _, _, context in error_lines[:10] for ctx in context]
            + [line for _, line, _ in error_lines[:10]]
        )
        draft_domain = normalize_domain(_infer_domain(failure_text, text[:4000]))

    meta = {
        "title": f"Fix: {safe_query[:80]}",
        "domain": draft_domain,
        "tags": ["harvester", "auto-generated"],
        "status": "draft",
        "created": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "source": "harvester",
    }
    print(f"---\n{json.dumps(meta, ensure_ascii=False)}\n---\n")
    print("## Problem\n")
    print(f"Error encountered during `{safe_query[:60]}`.\n")
    print("## Root Cause\n")

    # Show first error as context, redacted and fenced to survive backticks.
    context_lines = [
        _redact(ctx_line, max_length=200) for ctx_line in error_lines[0][2]
    ] + [_redact(error_lines[0][1], max_length=200)]
    fence = _fence_for(context_lines)
    print(f"{fence}text")
    for ctx_line in context_lines:
        print(ctx_line)
    print(fence)
    print()
    print("## Solution")
    print()
    print("<!-- TODO: describe the fix -->")
    print()
    print("## Verification")
    print()
    print("<!-- TODO: add verification steps -->")
    print()
    print("## Notes")
    print()
    print(f"Auto-harvested from: {safe_filepath}")
    print()
    print("=" * 50)
    print("💡 Save to lessons/ with:")
    print(f"   mv <this-output> lessons/contrib/{_safe_slug(path.stem)}.md")
    print("   Then run: python3 scripts/contribute.py lessons/contrib/<file>.md")
