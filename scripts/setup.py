#!/usr/bin/env python3
"""
MisakaNet 交互式安装向导 — 检查环境、配置依赖、生成 config.yaml。

用法:
  python3 scripts/setup.py          ← 交互式向导
  python3 scripts/setup.py --check  ← 只检查环境，不配置
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from console_utf8 import force_utf8_streams
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams

REPO = Path(__file__).resolve().parent.parent
REQUIRED_PYTHON = (3, 10)


def _check(msg: str, ok: bool) -> None:
    icon = "✅" if ok else "❌"
    print(f"  {icon} {msg}")


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, **kw)


def check_environment() -> dict:
    """检查环境并返回状态字典。"""
    print("\n🔍 环境检查")
    print("-" * 40)
    state = {}

    # Python 版本
    v = sys.version_info
    ok = v >= REQUIRED_PYTHON
    _check(f"Python {v.major}.{v.minor}.{v.micro}", ok)
    state["python_ok"] = ok

    # Git
    git_path = shutil.which("git")
    ok = git_path is not None
    _check(f"Git: {git_path or '未找到'}", ok)
    state["git_ok"] = ok

    if ok:
        try:
            gv = _run([git_path, "--version"])
            _check(f"  {gv.stdout.strip()}", True)
        except Exception:
            pass

    # GitHub 认证
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        try:
            r = _run(["git", "credential", "fill"],
                     input="protocol=https\nhost=github.com\n")
            for line in r.stdout.split("\n"):
                if line.startswith("password="):
                    token = line.split("=", 1)[1].strip()
                    break
        except Exception:
            pass
    ok = bool(token)
    _check(f"GitHub 认证: {'已配置' if ok else '未配置'}", ok)
    state["github_auth_ok"] = ok

    # 核心依赖（纯 stdlib，无需安装）
    _check("核心搜索: 纯标准库（纯 Python stdlib）", True)
    state["core_ok"] = True


    # Lessons 统计
    lessons = list(REPO.glob("lessons/**/*.md"))
    ignore_names = {"index.md"}
    lessons = [f for f in lessons if f.name not in ignore_names and not f.name.startswith(".")]
    _check(f"Lessons 知识库: {len(lessons)} 篇", len(lessons) > 0)
    state["lesson_count"] = len(lessons)

    # Git 仓库状态
    if git_path:
        try:
            r = _run([git_path, "status", "--porcelain"], cwd=str(REPO))
            dirty = bool(r.stdout.strip())
            _check(f"Git 工作区: {'有未提交更改' if dirty else '干净'}", not dirty)
            state["git_dirty"] = dirty
        except Exception:
            pass


    print()
    return state


def setup_wizard():
    """交互式配置向导。"""
    state = check_environment()

    print("=" * 50)
    print("  MisakaNet 安装向导")
    print("=" * 50)
    # 配置 GitHub Token
    if not state.get("github_auth_ok"):
        print("\n🔑 GitHub Token 配置")
        print("  贡献 lesson 需要 GitHub Token")
        print("  获取: GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens")
        token = input("  输入 Token (跳过直接回车): ").strip()
        if token:
            # 写入 .env 文件。
            #
            # 用标准 dotenv 写法（KEY=VALUE，不带 `export`）：python-dotenv、Node 的 dotenv 等
            # 主流库都不认 `export` 前缀，写进去等于"文件里有 token，程序读不到"（2026-09-18 评审
            # 意见 6）。而且 `source .env` 只对当前 shell 生效——IDE 启动的进程、服务、CI 都继承
            # 不到，所以提示里必须说清楚这一层，而不是让用户以为配好了。
            env_path = REPO / ".env"
            existing = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
            if "GITHUB_TOKEN" not in existing:
                with open(env_path, "a") as f:
                    f.write(f"\n# MisakaNet setup\nGITHUB_TOKEN={token}\n")
                print("  ✅ Token 已写入 .env（标准 dotenv 格式：GITHUB_TOKEN=…）")
                print("     本次 shell: set -a; . ./.env; set +a")
                print("     想让它对 IDE / 服务 / CI 也生效：写进 ~/.bashrc、~/.zshrc，"
                      "或系统环境变量（不要只靠 source）")
                print("     ⚠️ .env 里是明文凭据：别提交它（.gitignore 已含 .env），"
                      "也别贴进 issue")

    # 生成 config.yaml
    config_path = REPO / "config.yaml"
    example_path = REPO / "config.yaml.example"
    if not config_path.exists() and example_path.exists():
        print("\n⚙️ Hub 配置")
        ans = input("  创建 config.yaml（从示例复制）? (Y/n): ").strip().lower()
        if ans != "n":
            shutil.copy(str(example_path), str(config_path))
            print("  ✅ config.yaml 已创建")
            print("  编辑: nano config.yaml")
            ans = input("  现在编辑 config.yaml? (y/N): ").strip().lower()
            if ans == "y":
                editor = os.environ.get("EDITOR", "nano")
                subprocess.run([editor, str(config_path)])

    print("\n" + "=" * 50)
    print("  ✅ MisakaNet 就绪")
    print("=" * 50)
    print(f"  搜索:   python3 search_knowledge.py \"关键词\"")
    print(f"  贡献:   python3 scripts/contribute.py path/to/lesson.md")
    print(f"  新建:   python3 scripts/new_lesson.py")
    print()


def main():
    force_utf8_streams()
    parser = argparse.ArgumentParser(description="MisakaNet 安装向导")
    parser.add_argument("--check", action="store_true", help="只检查环境，不配置")
    args = parser.parse_args()

    if args.check:
        check_environment()
    else:
        setup_wizard()


if __name__ == "__main__":
    main()
