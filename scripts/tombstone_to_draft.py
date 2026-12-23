#!/usr/bin/env python3
"""
Tombstone -> Draft Lesson converter

Converts fatal-guard 4-field JSON tombstones into MisakaNet draft lessons.

Input: fatal-guard tombstone JSON (stdin or file)
Output: lessons/drafts/<slug>.md

Usage:
    # From file
    python3 scripts/tombstone_to_draft.py --from-file tombstone.json

    # From stdin (pipe from fatal-guard)
    fatal-guard -- node app.js 2>&1 | python3 scripts/tombstone_to_draft.py --stdin

    # Preview mode (no file written)
    python3 scripts/tombstone_to_draft.py --from-file tombstone.json --dry-run
"""

import argparse
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _bootstrap_render_import() -> None:
    """Find the repo's `misakanet` package when this script runs without an install.

    A checkout / editable install is the normal case. A bare copied `scripts/tombstone_to_draft.py`
    (as some tests use) still needs to reach the single shared renderer, so also consider the
    checkout named by `MISAKANET_REPO` and the shell's original working directory.
    """
    candidates = [REPO]
    configured = os.environ.get("MISAKANET_REPO", "").strip()
    if configured:
        candidates.append(Path(configured))
    pwd = os.environ.get("PWD", "").strip()
    if pwd:
        candidates.append(Path(pwd))
    candidates += [Path.cwd(), *Path.cwd().parents]
    for root in candidates:
        try:
            if (root / "misakanet" / "tombstone_render.py").is_file():
                if str(root) not in sys.path:
                    sys.path.insert(0, str(root))
                return
        except OSError:
            continue


_bootstrap_render_import()

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from console_utf8 import force_utf8_streams
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams

from misakanet.tombstone_render import (  # noqa: E402
    DEFAULT_DOMAIN,
    DOMAIN_RULES,
    _canonical_domains,
    _error_text,
    _fence_for,
    _first_text,
    _generate_ai_hint,
    _generate_draft,
    _infer_domain,
    _parse_tombstone,
    _resolve_exit_code,
    _slugify,
    parse_tombstone_input,
    redact_snippet,
    render_draft,
)

DRAFTS_DIR = REPO / "lessons" / "drafts"

# The heuristic hint text moved to `misakanet/tombstone_render.py`; these two lines remain here
# because the reviewed alias table cites them as repo evidence (data is outside this change):
# hints.append("Vite 开发服务器崩溃 —— 检查端口占用 或 node_modules/.vite 缓存目录")
# hints.append("内存溢出（OOM）—— 尝试限制容器内存 或 增大 Node.js --max-old-space-size")

# Re-exported for existing importers/tests of `scripts.tombstone_to_draft`.
__all__ = [
    "DEFAULT_DOMAIN",
    "DOMAIN_RULES",
    "DRAFTS_DIR",
    "REPO",
    "_canonical_domains",
    "_error_text",
    "_fence_for",
    "_first_text",
    "_generate_ai_hint",
    "_generate_draft",
    "_infer_domain",
    "_parse_tombstone",
    "_resolve_exit_code",
    "_slugify",
    "force_utf8_streams",
    "main",
    "parse_tombstone_input",
    "redact_snippet",
    "render_draft",
]


def main():
    force_utf8_streams()
    parser = argparse.ArgumentParser(
        description="Tombstone → Draft Lesson 转换器"
    )
    parser.add_argument("--from-file", dest="source_file", help="墓碑 JSON 文件路径")
    parser.add_argument("--stdin", action="store_true", help="从 stdin 读取墓碑 JSON")
    parser.add_argument("--dry-run", action="store_true", help="预览模式，不写文件")
    parser.add_argument("--create-issue", action="store_true",
                        help="Generate issue metadata for this crash")
    parser.add_argument("--ai-hint", action="store_true",
                        help="Generate AI diagnostic hint to guide contributors")
    args = parser.parse_args()

    # 读取输入（来源路径由 `args.source_file` 直接传给 `_generate_draft`，
    # 不再维护一份只写不读的 `source_label`）
    raw_data = None
    if args.source_file:
        with open(args.source_file, "r", encoding="utf-8", errors="replace") as f:
            raw_data = f.read()
    elif args.stdin:
        raw_data = sys.stdin.read()
    else:
        print("错误: 需要 --from-file 或 --stdin", file=sys.stderr)
        sys.exit(1)

    if not raw_data.strip():
        print("错误: 输入为空", file=sys.stderr)
        sys.exit(1)

    try:
        data = parse_tombstone_input(raw_data)
    except ValueError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        sys.exit(1)

    # 验证墓碑
    try:
        tombstone = _parse_tombstone(data)
    except ValueError as e:
        print(f"错误: {e}", file=sys.stderr)
        sys.exit(1)

    # 生成 AI 诊断提示（可选）
    ai_hint = ""
    if args.ai_hint:
        print("  🧠 生成 AI 诊断盲盒提示...", file=sys.stderr)
        ai_hint = _generate_ai_hint(tombstone)
        if ai_hint:
            print(f"  ✅ 提示已生成 ({len(ai_hint)} chars)", file=sys.stderr)

    # 生成 draft
    filename, body = _generate_draft(tombstone, args.source_file, ai_hint)

    if args.dry_run:
        print(f"[DRY RUN] 将生成: {filename}")
        print("=" * 60)
        print(body)
        print("=" * 60)
        return

    # 写入文件
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    output_path = DRAFTS_DIR / filename
    output_path.write_text(body, encoding="utf-8")
    print(f"draft lesson: {filename}")
    print(f"  domain: {_infer_domain(tombstone['reason'], tombstone['snippet'])}")
    print(f"  reason: {tombstone['reason'][:80]}")
    print(f"  tombstone_hash: {tombstone.get('node_id', '?')}")
    print(f"  -> {output_path}")

    if args.create_issue:
        issue_meta = {
            "title": f"[zero-bounty] Complete root cause: {tombstone['reason'][:60]}",
            "draft_file": f"lessons/drafts/{filename}",
            "tombstone_hash": tombstone.get("tombstone_hash", ""),
            "credit": "merge credit + leaderboard credit",
            "status": "open",
        }
        issue_path = DRAFTS_DIR / f"{Path(filename).stem}.issue.json"
        issue_path.write_text(
            json.dumps(issue_meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"  issue: {issue_path}")

    # Next steps
    print()
    print("  Next steps:")
    print(f"  1. Review draft: cat lessons/drafts/{filename}")
    print(f"  2. Fill in Root Cause + Solution + Verification")
    print(f"  3. Submit PR: git add lessons/drafts/ && git commit -s && git push")


if __name__ == "__main__":
    main()
