#!/usr/bin/env python3
"""本仓提交前的 lesson 检查 — **只管异物，不管风格**（2026-11-30 重新划定）.

验证项:
  1. frontmatter 能解析 + 必填字段 (title/domain/status) 在位
  2. 文件名: 无废弃的项目前缀 (cc-connect/ccswitch/codewhale/hermes 等)
  3. 内容: 无硬编码家目录路径, 无项目特定用户名/agent 名
  4. 文件名/标题/正文的中文, kebab 命名 —— **只报 warning**
  5. Verification 章节是否有围栏命令/预期输出 —— **只报 warning**
  6. 内容长度、跨目录重复 —— **只报 warning**

为什么要重新划定（#6028）。这个脚本挂在 `.pre-commit-config.yaml` 上，每个动 lesson 的提交都会跑；
它原来对 1,241 篇**已发布** lesson 里的 902 篇判 error——其中 325 篇中文文件名、417 篇中文标题，
而 CI 的 `lesson_gate.py` **根本没有文件名规则**、对中文标题也不管。于是钩子在任何提交上都是红的，
红的是提交者没造成也修不了的东西，唯一出路是 `--no-verify`：一个被所有人绕过的钩子不是门禁，
是噪音，而且会让人以为有人在查。

现在的分工：**CI 的 `lesson_gate.py` 管结构与形态**（必需章节、占位符、公开面），**这个钩子管异物**
——那种一旦进仓库就收不回来的东西（真家目录路径、别人的用户名、废弃的项目前缀）。风格类判决降级成
warning 仍然打印，只是不再挡提交。

用法:
  python3 scripts/check_lesson_quality.py <file> [<file> ...]   # 检查指定文件
  python3 scripts/check_lesson_quality.py                       # 检查所有 lessons
"""

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LESSONS = REPO / "lessons"
CONTRIB = LESSONS / "contrib"
SCHEMA = REPO / "schemas" / "lesson.json"

# ─── 禁止的文件名前缀 ──────────────────────────────────────────
# 这些是项目特定工具名, 新 lesson 不得使用
BANNED_PREFIXES = [
    "cc-connect", "ccswitch", "codewhale", "deepseek-tui",
    "hermes-", "node_", "st2-", "node2-",
]

# ─── 禁止的内容模式 ────────────────────────────────────────────
# 白名单: MisakaNet, Ikalus1988 (项目名保留)
BANNED_CONTENT_PATTERNS = [
    # 硬编码路径
    (r'/mnt/c/Users/\w+/', 'hardcoded user path'),
    (r'C:\\Users\\\w+\\', 'hardcoded Windows user path'),
    # 特定用户名 (非 Ikalus1988)
    (r'\bzsxh1990\b', 'specific username zsxh1990 (use <user>)'),
    (r'\bcc_haha\b', 'specific agent name cc_haha (use <agent>)'),
]

# ─── 判决分级 ────────────────────────────────────────────────────
# ERROR 只留「异物」与「数据不完整」：这两类进了仓库就收不回来（或索引直接坏掉），且在提交前就
# 能判。风格类一律 WARNING —— 它们不是 CI 的规矩，见本文件开头的 #6028 说明。
ERROR_CODES = frozenset({
    "CONTENT_BANNED",           # 硬编码家目录 / 特定用户名
    "FILENAME_PREFIX",          # 废弃的项目特定前缀
    "FRONTMATTER_MISSING",      # 没有 frontmatter
    "FRONTMATTER_JSON",         # JSON 写坏了（不是混排）
    "FRONTMATTER_PARSE",        # JSON/YAML 都解析不了
    "FRONTMATTER_YAML_UNAVAILABLE",   # 判不了（缺 PyYAML），不能当成通过
    "FRONTMATTER_REQUIRED",     # 缺 title/domain/status —— 索引与页面都建不起来
    "FILE_NOT_FOUND",           # 路径打错，什么都没判
})

#: 这些是「文档类」文件，不是 lesson：大写命名是它们的约定，kebab 规则不该管。
META_STEMS = frozenset({"README", "TEMPLATE", "LESSON_QUALITY_SCORING"})


def is_error(verdict: str) -> bool:
    """一行判决是 error 还是 warning —— 按前缀分类，判据就是 ERROR_CODES。"""
    return verdict.split(":", 1)[0] in ERROR_CODES


# ─── 中文内容检测阈值 ──────────────────────────────────────────
CHINESE_RE = re.compile(r'[\u4e00-\u9fff]')
CHINESE_LINE_THRESHOLD = 0.3  # 一行中超过30%中文字符即视为"中文行"


def check_filename(filepath: Path) -> list[str]:
    """检查文件名规范."""
    errors = []
    name = filepath.name

    if filepath.stem in META_STEMS:
        return errors   # README / TEMPLATE / 打分说明 — 大写是约定，不是违规

    # 是否有中文
    if CHINESE_RE.search(name):
        errors.append(f"FILENAME_CN: '{name}' contains Chinese characters — use English only")

    # 是否以禁止前缀开头
    for prefix in BANNED_PREFIXES:
        if name.startswith(prefix):
            errors.append(f"FILENAME_PREFIX: '{name}' starts with banned prefix '{prefix}' — use generic term")

    # 是否全小写 + 连字符
    stem = filepath.stem
    if not re.match(r'^[a-z0-9][a-z0-9-]*[a-z0-9]$', stem):
        errors.append(f"FILENAME_FORMAT: '{name}' should be kebab-case (lowercase letters, numbers, hyphens)")

    return errors


def check_frontmatter(filepath: Path) -> list[str]:
    """检查 frontmatter JSON/YAML 合法性和必填字段."""
    errors = []
    content = filepath.read_text(encoding='utf-8')

    # 解析 frontmatter
    m = re.match(r'^---\s*\n(.*?)\n---', content, re.DOTALL)
    if not m:
        return ["FRONTMATTER_MISSING: No frontmatter block found (must start with ---)"]

    raw = m.group(1).strip()
    fm = None

    # JSON+YAML 混排不是这个函数的判决 —— `check_frontmatter_mix` 专门管它；两边都报会把同一个
    # 问题算成两个错误，再用 YAML 去解析一段本来就不合法的混排，还会多出第三句话（本轮修的缺陷）。
    mixed = False
    if raw.startswith('{'):
        try:
            fm = json.loads(raw)
        except json.JSONDecodeError as e:
            if 'Extra data' in str(e):
                mixed = True
            else:
                errors.append(f"FRONTMATTER_JSON: Invalid JSON: {e}")

    # 尝试 YAML 解析（如果 JSON 失败或不是 JSON 格式）
    if fm is None and not mixed:
        try:
            import yaml
        except ImportError:
            # 装不上依赖和写得不对是两件事。报成 "Cannot parse" 会让作者去改一段其实没问题的
            # frontmatter —— 这个仓库在 CI 里已经为同一种误判立过门禁（PyYAML 缺失）。
            errors.append("FRONTMATTER_YAML_UNAVAILABLE: PyYAML is not installed, so a non-JSON "
                          "frontmatter cannot be judged — `pip install pyyaml` (or write JSON)")
            return errors
        try:
            fm = yaml.safe_load(raw)
        except Exception:
            # 如果 YAML 解析也失败，返回错误
            if not any(e.startswith("FRONTMATTER_JSON") or e.startswith("FRONTMATTER_MIX") for e in errors):
                errors.append("FRONTMATTER_PARSE: Cannot parse frontmatter as JSON or YAML")

    # 检查必填字段
    if fm and isinstance(fm, dict):
        required = ["title", "domain", "status"]
        for field in required:
            if field not in fm:
                errors.append(f"FRONTMATTER_REQUIRED: Missing required field '{field}'")

        # 标题无中文 (skip if language is set to zh/zh-cn)
        title = fm.get("title", "")
        lang = fm.get("language", "") or fm.get("lang", "")
        if CHINESE_RE.search(title) and lang not in ("zh", "zh-cn", "zh-tw"):
            errors.append(f"FRONTMATTER_CN: Title contains Chinese: '{title}'")

    return errors


def check_content(filepath: Path) -> list[str]:
    """检查正文中的异物模式."""
    errors = []
    content = filepath.read_text(encoding='utf-8')

    for pattern, desc in BANNED_CONTENT_PATTERNS:
        if re.search(pattern, content):
            errors.append(f"CONTENT_BANNED: {desc} found in '{filepath.name}'")

    # 中文正文警告
    cn_lines = 0
    total_lines = 0
    for line in content.split('\n'):
        line = line.strip()
        if not line or line.startswith('---') or line.startswith('{') or line.startswith('}'):
            continue
        total_lines += 1
        chinese_chars = len(CHINESE_RE.findall(line))
        if chinese_chars > 0 and chinese_chars / max(len(line), 1) > CHINESE_LINE_THRESHOLD:
            cn_lines += 1

    if total_lines > 5 and cn_lines / max(total_lines, 1) > 0.2:
        errors.append(f"CONTENT_CN_WARN: {cn_lines}/{total_lines} lines contain Chinese — consider English translation")

    return errors


def check_frontmatter_mix(filepath: Path) -> list[str]:
    """检查 frontmatter JSON+YAML 混排问题."""
    errors = []
    content = filepath.read_text(encoding='utf-8')

    # 解析 frontmatter
    m = re.match(r'^---\s*\n(.*?)\n---', content, re.DOTALL)
    if not m:
        return []

    raw = m.group(1).strip()

    # 检查是否是 JSON 格式
    if raw.startswith('{'):
        try:
            json.loads(raw)
        except json.JSONDecodeError as e:
            # JSON 解析失败，检查是否是 JSON+YAML 混排
            if 'Extra data' in str(e):
                errors.append(f"FRONTMATTER_MIX: JSON+YAML mix detected in '{filepath.name}' — move provenance outside ---")
            else:
                errors.append(f"FRONTMATTER_JSON: Invalid JSON: {e}")

    return errors


def check_verification(filepath: Path) -> list[str]:
    """检查 Verification 章节是否存在且可操作."""
    errors = []
    content = filepath.read_text(encoding='utf-8')

    # 检查是否有 Verification 章节
    has_verification = bool(re.search(r'^##\s*(Verification|验证)', content, re.MULTILINE | re.IGNORECASE))

    if not has_verification:
        errors.append(f"VERIFICATION_MISSING: No Verification section in '{filepath.name}'")
    else:
        # 检查 Verification 是否有可执行命令
        verification_match = re.search(r'^##\s*(Verification|验证)\s*\n(.*?)(?=^##|\Z)', content, re.MULTILINE | re.IGNORECASE | re.DOTALL)
        if verification_match:
            verification_content = verification_match.group(2)
            has_command = bool(re.search(r'```(bash|sh|shell|console)', verification_content))
            has_output = bool(re.search(r'expected|output|result|成功|通过', verification_content, re.IGNORECASE))

            if not has_command:
                errors.append(f"VERIFICATION_NO_COMMAND: Verification section has no executable commands in '{filepath.name}'")
            if not has_output:
                errors.append(f"VERIFICATION_NO_OUTPUT: Verification section has no expected output in '{filepath.name}'")

    return errors


def check_content_length(filepath: Path) -> list[str]:
    """检查内容长度是否足够."""
    errors = []
    content = filepath.read_text(encoding='utf-8')

    # 移除 frontmatter
    content_without_fm = re.sub(r'^---\s*\n.*?\n---\s*\n', '', content, flags=re.DOTALL)

    # 计算单词数
    words = re.findall(r'\b\w+\b', content_without_fm)
    word_count = len(words)

    if word_count < 100:
        errors.append(f"CONTENT_SHORT: Only {word_count} words in '{filepath.name}' — minimum 100 words required")
    elif word_count < 300:
        errors.append(f"CONTENT_WARN: Only {word_count} words in '{filepath.name}' — consider adding more detail")

    return errors


def check_duplicates(filepath: Path) -> list[str]:
    """检查是否有重复的 lesson."""
    warnings = []
    stem = filepath.stem

    # 检查 contrib 和根目录是否有重复
    if filepath.parent.name == 'contrib':
        root_path = LESSONS / f"{stem}.md"
        if root_path.exists():
            warnings.append(f"DUPLICATE: '{stem}' exists in both contrib/ and lessons/ root — remove root copy")
    elif filepath.parent.name == 'lessons':
        contrib_path = CONTRIB / f"{stem}.md"
        if contrib_path.exists():
            warnings.append(f"DUPLICATE: '{stem}' exists in both contrib/ and lessons/ root — remove root copy")

    return warnings


def main():
    if len(sys.argv) > 1:
        # 每个参数都要检查：以前只看 argv[1]，多给几个路径会被静默丢掉。
        targets = [Path(arg) for arg in sys.argv[1:]]
    else:
        targets = sorted(CONTRIB.glob("*.md")) + sorted(LESSONS.glob("*.md"))
        # 排除 index
        targets = [t for t in targets if t.name != "index.md"]

    total_errors = 0
    total_warnings = 0

    for fp in targets:
        file_errors = []
        file_warnings = []

        if not fp.is_file():
            # 路径打错时给一句话，不要抛 FileNotFoundError 的调用栈。
            print(f"\n{'='*60}")
            print(f"  {fp}")
            print(f"{'='*60}")
            print(f"  [ERROR] FILE_NOT_FOUND: '{fp}' does not exist — nothing was judged")
            total_errors += 1
            continue

        # 每条判决的轻重只由 `ERROR_CODES` 决定。以前是每个检查各自 `startswith(...)` 分一遍，
        # 于是「什么算 error」散落在 5 处、改一处漏四处 —— 分级必须只有一个地方。
        verdicts = (check_filename(fp)
                    + check_frontmatter(fp)
                    + check_frontmatter_mix(fp)
                    + check_verification(fp)
                    + check_content_length(fp)
                    + check_duplicates(fp)
                    + check_content(fp))
        for verdict in verdicts:
            (file_errors if is_error(verdict) else file_warnings).append(verdict)

        if file_errors or file_warnings:
            print(f"\n{'='*60}")
            try:
                print(f"  {fp.relative_to(REPO)}")
            except ValueError:
                print(f"  {fp}")
            print(f"{'='*60}")
            for e in file_errors:
                print(f"  [ERROR] {e}")
                total_errors += 1
            for w in file_warnings:
                print(f"  [WARN]  {w}")
                total_warnings += 1

    print(f"\n{'='*60}")
    print(f"  总计: {total_errors} 错误（挡提交）, {total_warnings} 警告（只打印）")
    print(f"{'='*60}")

    return 1 if total_errors > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
