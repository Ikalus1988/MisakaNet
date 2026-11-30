#!/usr/bin/env python3
"""
misakanet-index.py — 御坂网络知识索引生成器（非规范版本）

⚠️  WARNING: 此脚本 **不是** data/lessons.json 的规范生成器。
    规范生成器是 scripts/update_lessons_json.py（由 update-lessons.yml 每日运行）。

    本脚本输出缺少 preview/triggers/verified/evidence_refs/supersedes 字段，
    若误用会静默回滚线上搜索页的 evidence 统计。参见 Issue #1374。

    仅用于本地调试或独立索引场景，不要提交其输出到 data/lessons.json。

用法:
  python3 misakanet-index.py                     # 输出到 stdout
  python3 misakanet-index.py --output lessons.json  # 写入文件
"""

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from misakanet.evidence import evidence_of, trust_score  # noqa: E402

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from console_utf8 import force_utf8_streams
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams


def parse_frontmatter(text: str) -> dict | None:
    """解析 --- 包裹的 JSON frontmatter（支持空行）"""
    m = re.match(r"^---[ \t]*\n(.*?)\n[ \t]*---", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            return None
    return None


def extract_summary(content: str, max_length: int = 160) -> str:
    """从内容中提取第一段有效文本作为摘要"""
    import re
    # Remove frontmatter (both ---{json}--- and ---\nyaml\n--- formats)
    m = re.match(r"^---.*?---\s*", content, re.DOTALL)
    if m:
        content = content[m.end():]

    lines = content.split("\n")
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("---") or stripped.startswith("{"):
            continue
        if stripped.startswith("#") or stripped.startswith("##"):
            continue
        if stripped.startswith("```"):
            continue
        if len(stripped) > max_length:
            return stripped[:max_length] + "…"
        return stripped
    return ""


def build_index(lessons_dir: str | Path) -> list[dict]:
    """扫描 lessons/ 目录，构建知识索引"""
    lessons_dir = Path(lessons_dir)
    if not lessons_dir.exists():
        print(f"[warn] {lessons_dir} 不存在，返回空索引", file=sys.stderr)
        return []

    index = []
    # Scan both core and contrib subdirectories
    for subdir in ["core", "contrib"]:
        subdir_path = lessons_dir / subdir
        if not subdir_path.exists():
            continue
        for f in sorted(subdir_path.glob("*.md")):
            if f.name in ("index.md", "README.md") or f.name.startswith("."):
                continue

            content = f.read_text(encoding="utf-8")
            fm = parse_frontmatter(content)

            # Domain: use frontmatter domain, fallback to subdirectory
            domain = fm.get("domain", "") if fm else ""
            if not domain or domain == "contrib":
                domain = fm.get("subdomain", subdir) if fm else subdir

            # Evidence level (#786): frontmatter wins when present; legacy
            # lessons that predate the field get a content-inferred level
            # (same inference the intake pipeline uses — queue_lesson.py).
            # Coogen borrow (Phase 2): public pages show evidence counts
            # (E3+/E4) instead of composite averages.
            raw_level = fm.get("evidence_level") if fm else None
            if raw_level is not None:
                evidence_level = evidence_of(fm)
                evidence_source = "frontmatter"
            else:
                from scripts.infer_evidence_level import infer_evidence_level
                evidence_level, _ = infer_evidence_level(content)
                evidence_source = "inferred"

            confidence = fm.get("confidence", 0.5) if fm else 0.5

            entry = {
                "id": f.stem,
                "title": fm.get("title", f.stem) if fm else f.stem,
                "domain": domain,
                "tags": fm.get("tags", []) if fm else [],
                "summary": extract_summary(content),
                "url": f"lessons/{subdir}/{f.name}",
                "created": fm.get("created", "") if fm else "",
                "updated": fm.get("updated", "") if fm else "",
                "validity_period_days": fm.get("validity_period_days", 365) if fm else 365,
                "environment_version": fm.get("environment_version", "") if fm else "",
                "confidence": confidence,
                "status": fm.get("status", "active") if fm else "active",
                "evidence_level": evidence_level,
                "evidence_source": evidence_source,
                # trust = quality(confidence) scaled by evidence (E0 keeps 70%,
                # E4 keeps 100%) — the number public pages may show instead of
                # a composite/average score.
                "trust_score": trust_score(confidence, evidence_level),
            }
            index.append(entry)

    return index


def main():
    force_utf8_streams()
    import argparse

    print(
        "⚠️  WARNING: misakanet-index.py is NOT the canonical lessons.json generator.\n"
        "   Use scripts/update_lessons_json.py instead (Issue #1374).\n"
        "   This script omits preview/triggers/verified/evidence_refs/supersedes fields.\n",
        file=sys.stderr,
    )

    parser = argparse.ArgumentParser(description="御坂网络知识索引生成器")
    parser.add_argument(
        "--lessons-dir",
        default="lessons",
        help="lessons 目录路径 (默认: lessons)",
    )
    parser.add_argument(
        "--output", "-o",
        help="输出文件路径（默认输出到 stdout）",
    )
    args = parser.parse_args()

    index = build_index(args.lessons_dir)
    output = json.dumps(index, ensure_ascii=False, indent=2)

    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"已写入 {args.output}: {len(index)} 条知识", file=sys.stderr)
    else:
        print(output)


if __name__ == "__main__":
    main()
