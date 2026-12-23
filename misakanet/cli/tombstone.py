"""`misakanet tombstone validate|draft` — the local, zero-network half of the crash pipeline.

The crash pipeline is: guard → tombstone (JSON) → draft lesson → review. `validate` needs nothing but
stdlib, and `draft` now renders with the same shared renderer as `scripts/tombstone_to_draft.py`:

    misakanet tombstone validate crash.json
    cat crash.json | misakanet tombstone validate -
    misakanet tombstone draft crash.json --dry-run     # works anywhere (no checkout)
    misakanet tombstone draft crash.json --out DIR     # write <slug>.md into DIR (no overwrite)
    misakanet tombstone draft crash.json               # needs a checkout; writes lessons/drafts/
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from misakanet.console import force_utf8_streams
from misakanet.tombstone import validate_payload
from misakanet.tombstone_render import (
    _infer_domain,
    _parse_tombstone,
    parse_tombstone_input,
    render_draft,
)

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="misakanet tombstone",
        description="Check a crash tombstone against the v1 contract, or turn it into a draft lesson.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="check the payload against the v1 contract (no network)")
    validate.add_argument("source", help="tombstone JSON file, or - to read stdin")
    validate.add_argument("--json", action="store_true", help="machine-readable verdict")

    draft = sub.add_parser(
        "draft",
        help="turn a tombstone into a draft lesson (preview with --dry-run, or write with --out)",
    )
    draft.add_argument("source", help="tombstone JSON file, or - to read stdin")
    draft.add_argument("--dry-run", action="store_true", help="print the draft instead of writing it")
    draft.add_argument(
        "--out",
        metavar="DIR",
        help="write <slug>.md into DIR instead of a checkout's lessons/drafts/ (never overwrites)",
    )
    return parser


def _read_text(source: str) -> str:
    return sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")


def _read(source: str) -> dict:
    data = json.loads(_read_text(source))
    if not isinstance(data, dict):
        raise ValueError("the tombstone must be a JSON object")
    return data


def _repo_root() -> Path | None:
    """The checkout that owns `scripts/tombstone_to_draft.py`, or None.

    `MISAKANET_REPO` wins so a script can point at a clone from anywhere; otherwise walk up from the
    working directory, which is what "run it from the repo" produces.
    """
    configured = os.environ.get("MISAKANET_REPO", "").strip()
    candidates = [Path(configured)] if configured else []
    candidates += [Path.cwd(), *Path.cwd().parents]
    for candidate in candidates:
        if (candidate / "scripts" / "tombstone_to_draft.py").is_file():
            return candidate
    return None


def _validate_out(raw: str) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("--out must be a non-empty directory path")
    if "\x00" in raw:
        raise ValueError("--out must not contain a NUL byte")
    path = Path(raw)
    if ".." in path.parts:
        raise ValueError("--out must not contain '..' path traversal")
    if path.exists() and not path.is_dir():
        raise ValueError(f"--out is not a directory: {path}")
    return path


def _write_new_draft(target_dir: Path, filename: str, body: str) -> Path:
    if (
        not filename
        or filename in {".", ".."}
        or Path(filename).name != filename
        or "/" in filename
        or "\\" in filename
    ):
        raise ValueError(f"unsafe draft filename: {filename!r}")
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"cannot create draft directory {target_dir}: {exc}") from exc
    target = target_dir / filename
    try:
        with open(target, "x", encoding="utf-8") as handle:
            handle.write(body)
    except FileExistsError as exc:
        raise ValueError(f"refusing to overwrite existing draft: {target}") from exc
    except OSError as exc:
        raise ValueError(f"cannot write draft {target}: {exc}") from exc
    return target


def _load_draft_payload(source: str) -> dict:
    """Draft input accepts strict JSON plus the converter's mixed-text tombstone extraction."""
    raw = _read_text(source)
    try:
        data = parse_tombstone_input(raw)
    except ValueError as exc:
        # Keep the JSON-parse failure shape of `_read`: both map to EXIT_USAGE.
        raise json.JSONDecodeError(str(exc), raw, 0) from exc
    if not isinstance(data, dict):
        raise ValueError("the tombstone must be a JSON object")
    return data


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    args = build_parser().parse_args(argv)
    if args.command == "validate":
        try:
            data = _read(args.source)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"misakanet tombstone: cannot read {args.source}: {exc}", file=sys.stderr)
            return EXIT_USAGE

        problems = validate_payload(data)
        if args.json:
            print(json.dumps({"valid": not problems, "problems": problems}, ensure_ascii=False, indent=2))
        elif problems:
            print("invalid tombstone v1:", file=sys.stderr)
            for problem in problems:
                print(f"  - {problem}", file=sys.stderr)
        else:
            print(f"valid tombstone v1 ({data.get('reason')}, schemaVersion 1)")
        return EXIT_OK if not problems else EXIT_INVALID

    try:
        data = _load_draft_payload(args.source)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"misakanet tombstone: cannot read {args.source}: {exc}", file=sys.stderr)
        return EXIT_USAGE

    # draft: refuse an invalid payload before rendering — the converter would skip it with a
    # less specific message.
    problems = validate_payload(data)
    if problems:
        print("invalid tombstone v1; fix these before drafting:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return EXIT_INVALID

    source_ref = "" if args.source == "-" else args.source
    try:
        filename, body = render_draft(data, source_file=source_ref)
        tombstone = _parse_tombstone(data)
    except (TypeError, ValueError) as exc:
        print(f"invalid tombstone v1; fix these before drafting: {exc}", file=sys.stderr)
        return EXIT_INVALID

    if args.dry_run:
        print(f"[DRY RUN] 将生成: {filename}")
        print("=" * 60)
        print(body)
        print("=" * 60)
        return EXIT_OK

    if args.out is not None:
        try:
            out_dir = _validate_out(args.out)
            target = _write_new_draft(out_dir, filename, body)
        except ValueError as exc:
            print(f"misakanet tombstone: {exc}", file=sys.stderr)
            return EXIT_USAGE
    else:
        root = _repo_root()
        if root is None:
            print(
                "misakanet tombstone draft needs a MisakaNet checkout to write lessons/drafts/ "
                "(the repo's gate reads it).\n"
                "Set MISAKANET_REPO=/path/to/MisakaNet, or use --dry-run to preview or --out DIR "
                "to write the draft elsewhere:\n"
                "  misakanet tombstone draft crash.json --dry-run\n"
                "  misakanet tombstone draft crash.json --out ./drafts",
                file=sys.stderr,
            )
            return EXIT_USAGE
        try:
            target = _write_new_draft(root / "lessons" / "drafts", filename, body)
        except ValueError as exc:
            print(f"misakanet tombstone: {exc}", file=sys.stderr)
            return EXIT_USAGE

    domain = _infer_domain(tombstone["reason"], tombstone["snippet"])
    print(f"draft lesson: {filename}")
    print(f"  domain: {domain}")
    print(f"  reason: {tombstone['reason'][:80]}")
    print(f"  -> {target}")
    return EXIT_OK
