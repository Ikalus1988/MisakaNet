#!/usr/bin/env python3
"""The Cindy package is a shipped artifact; its manifest and the docs that cite it must agree.

`.cindy-plugin/` landed in #4397 and got its first follow-up ten minutes later (#4401: 1.1.0 →
1.2.0, `summary_plain` passed through). The integration page and the status matrix name the version
a reader is being asked to install — a version there that no longer matches `ghost.json` is the same
class of bug as a stale tool count: a number a reader trusts that nothing maintains.

Measured 2026-11-04: both docs still said 1.1.0 after the 1.2.0 bump, and no gate noticed. The
second test is the one that would have gone red.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
PLUGIN = REPO / ".cindy-plugin"
OFFICIAL = PLUGIN
COMMUNITY = REPO / ".cindy-plugin-community"
MANIFEST = PLUGIN / "ghost.json"
#: Where each page states the plugin version, and the sentence that carries it. Scoped to the
#: sentence rather than the file: `status.md` legitimately names other clients' versions (v1.3.1,
#: 0.154.0), and a whole-file scan would call those drift.
DOC_VERSION_PATTERNS = {
    # The repo's version is the one this gate is about; the market copy can be one release behind
    # while its review is pending (2026-11-04: repo 1.2.3, submitted 1.2.2).
    "docs/integrations/cindy.md": r"仓库已到 \*\*(\d+\.\d+\.\d+)\*\*",
    "docs/integrations/status.md": r"plugin bundle `misakanet`\s+(\d+\.\d+\.\d+)",
}
#: The tools the plugin's own MANUAL and the integration page promise. A tool removed from the
#: manifest without the docs moving is the drift these two files exist to prevent.
EXPECTED_TOOLS = {
    "misakanet_search",
    "misakanet_get_lesson",
    "misakanet_preflight",
    "misakanet_submit_intake",
    # The MANUAL and the integration page both promise this one; it was missing from the subset
    # check, so a manifest that dropped it would have passed.
    "misakanet_me_inbox",
}


def manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def named_paths(entry: dict) -> dict[str, Path]:
    """Every file or directory the manifest names, under the labels a failure should print."""
    paths = {"entry": PLUGIN / entry["entry"], "icon": PLUGIN / entry["icon"]}
    paths.update({f"locale:{lang}": PLUGIN / rel for lang, rel in entry["locales"].items()})
    paths.update({
        f"manual:{item['name']}": PLUGIN / item["dir"] for item in entry["manual"]["items"]
    })
    paths.update({
        f"skill:{item['name']}": PLUGIN / item["dir"]
        for item in entry.get("skill", {}).get("items", [])
    })
    return paths


def documented_versions(texts: dict[str, str]) -> dict[str, list[str]]:
    """The plugin version each page states, read from the sentence that states it.

    Missing is as wrong as different: a page that stops saying which version it is asking the
    reader to install has lost the claim, not just the number.
    """
    return {
        name: re.findall(DOC_VERSION_PATTERNS[name], text)
        for name, text in texts.items()
    }


def version_mismatches(texts: dict[str, str], version: str) -> list[str]:
    problems = []
    for name, found in documented_versions(texts).items():
        if not found:
            problems.append(f"{name}: no longer states the plugin version")
        for one in found:
            if one != version:
                problems.append(f"{name}: names {one}, the manifest is {version}")
    return problems


def test_the_manifest_is_a_package_this_repository_ships():
    entry = manifest()
    assert entry["schemaVersion"] == 3, "the Cindy manifest schema moved; update this gate with it"
    assert entry["id"] == "misakanet"
    assert re.fullmatch(r"\d+\.\d+\.\d+", entry["version"]), entry["version"]
    # 1.6.37 keeps the autonomous-network grant for failure auto-lookup (structured failure
    # signals only, no raw text; can be disabled in settings). It must stay limited to the one
    # endpoint, and the disclosure must say so.
    assert entry.get("network") == {"hosts": ["misakanet.org"]}, entry.get("network")
    names = [tool["name"] for tool in entry["tools"]]
    assert len(names) == len(set(names)), f"duplicate tool names: {names}"
    assert EXPECTED_TOOLS <= set(names), f"missing tools: {sorted(EXPECTED_TOOLS - set(names))}"
    for tool in entry["tools"]:
        assert tool.get("description"), f"{tool['name']} has no description"
        assert tool.get("parameters", {}).get("type") == "object", tool["name"]


def test_bundled_pi_disclosure_states_actual_local_data_and_no_turn_counter():
    entry = manifest()["bundledPiPackages"][0]
    disclosure = entry["disclosure"]
    assert disclosure.startswith("支持随包 Pi 扩展")
    assert "没有轮次计数" in disclosure
    assert "只保留缓存与轮次计数" not in disclosure
    assert "随机客户端标识" in disclosure
    assert "查询缓存" in disclosure
    assert "2 个只读工具" in disclosure
    assert "npm:misakanet" in disclosure


def _skill_frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "SKILL.md must start with YAML frontmatter"
    end = text.find("\n---\n", 4)
    assert end != -1, "SKILL.md frontmatter is not closed"
    fields = {}
    for line in text[4:end].splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
    return fields


def test_bundled_agent_skills_declare_the_same_name_and_description_as_their_skill_file():
    """Cindy projects bundled Agent Skills to Claude, Codex and Pi without task selection.

    The manifest item and the SKILL.md frontmatter are both shown/read by users and agents; the host
    rejects a package where they differ, so the repository gate must catch it first.
    """
    items = manifest().get("skill", {}).get("items", [])
    assert items, "the plugin should ship its automatic failure-recall Agent Skill"
    assert len(items) <= 4
    seen_names, seen_dirs = set(), set()
    for item in items:
        assert set(item) == {"dir", "name", "description"}, item
        name = item["name"]
        assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) and len(name) <= 64, name
        assert name not in seen_names and item["dir"] not in seen_dirs
        seen_names.add(name)
        seen_dirs.add(item["dir"])
        directory = (PLUGIN / item["dir"]).resolve()
        assert directory.is_relative_to(PLUGIN.resolve())
        skill_md = directory / "SKILL.md"
        assert skill_md.is_file(), f"{item['dir']}/SKILL.md is missing"
        raw = skill_md.read_bytes()
        assert len(raw) <= 64 * 1024
        # Git may check the file out with CRLF on Windows; the frontmatter contract is about the
        # fields, not the line ending.
        fields = _skill_frontmatter(raw.decode("utf-8").replace("\r\n", "\n"))
        assert fields.get("name") == name, fields.get("name")
        assert fields.get("description") == item["description"], fields.get("description")
        assert item["description"].strip() and len(item["description"]) <= 1024


def test_the_copy_discloses_local_memory_and_bundled_pi_extension_data_paths():
    """Market review 2026-12-31: the copy must disclose both added data paths.

    (a) the bundled adapters/pi extension sends redacted error/command fragments on failures and
    before high-risk commands, independent of the Cindy plugin's settings; (b) local memory is on
    by default, records error/command/fix/path material and injects it into the selected model's
    context (and can be disabled in settings).
    """
    entry = manifest()
    description = entry["description"]
    for needle in (
        "默认开启", "本地经验", "报错", "命令", "改法", "路径", "所选模型上下文",
        "Pi 扩展", "脱敏报错或命令片段", "不受 Cindy 设置开关控制",
    ):
        assert needle in description, f"manifest description must disclose {needle!r}"
    notes = entry["releaseNotes"]
    for needle in (
        "清空本地经验", "clearedAt", "Pi 扩展", "脱敏报错或命令片段",
        "不受 Cindy 设置开关控制", "本地经验", "所选模型上下文",
    ):
        assert needle in notes, f"releaseNotes must cover {needle!r}"
    tools = {tool["name"]: tool["description"] for tool in entry["tools"]}
    for tool_name in ("misakanet_search", "misakanet_preflight"):
        assert "Pi 扩展" in tools[tool_name], f"{tool_name} must disclose the Pi extension path"
        assert "不受本插件设置开关控制" in tools[tool_name], tool_name
    assert "本地经验默认开启" in tools["misakanet_search"]
    assert "所选模型的上下文" in tools["misakanet_search"]
    settings = (PLUGIN / "settings.html").read_text(encoding="utf-8")
    for needle in (
        "默认开启", "报错特征、命令、改法片段与路径", "所选模型的上下文",
        "Pi 扩展", "不受本页开关控制",
    ):
        assert needle in settings, f"settings page must disclose {needle!r}"
    local_terms = {
        "zh-CN": ("本地经验", "Pi 扩展"),
        "en": ("local memory", "Pi extension"),
        "ja": ("ローカル経験", "Pi 拡張"),
        "ko": ("로컬 경험", "Pi 확장"),
    }
    for lang, (local_word, pi_word) in local_terms.items():
        doc = json.loads((PLUGIN / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
        assert len(doc["description"]) <= 300, f"{lang}.description is {len(doc['description'])}"
        assert len(doc["whenToUse"]) <= 300, f"{lang}.whenToUse is {len(doc['whenToUse'])}"
        assert local_word in doc["description"], f"{lang}.description must disclose local memory"
        assert pi_word in doc["description"], f"{lang}.description must disclose the Pi extension path"
        for tool_name in ("misakanet_search", "misakanet_preflight"):
            assert pi_word in doc["tools"][tool_name]["description"], (lang, tool_name)


def test_pi_guard_copy_and_skill_never_promise_a_retry_bypass():
    """Market review 2026-12-31: a blocked Pi high-risk command must not become allowed on retry.

    The runtime keeps the delivered block for the runtime/session and returns it again on an
    identical retry; the format copy, disclosure and bundled skill must say so instead of
    promising a 10-minute retry bypass.
    """
    adapter = PLUGIN / "adapters" / "pi"
    runtime = (adapter / "lib" / "runtime.js").read_text(encoding="utf-8")
    assert "preflightBlocked" in runtime
    assert "preflight_block_repeat" in runtime
    assert "return { block: true, reason: blocked.reason }" in runtime
    assert "PREFLIGHT_BLOCK_RETRY_MS" not in runtime
    assert "blocked_retry" not in runtime
    formatter = (adapter / "lib" / "format.js").read_text(encoding="utf-8")
    assert "stays blocked" in formatter
    assert "Do not retry" in formatter
    assert "10 min cooldown" not in formatter
    skill = (PLUGIN / "skills" / "misakanet-failure-memory" / "SKILL.md").read_text(encoding="utf-8")
    assert "do **not** retry that exact command" in skill
    assert "stays blocked" in skill
    disclosure = manifest()["bundledPiPackages"][0]["disclosure"]
    assert "10 分钟内重试放行" not in disclosure
    assert "持续拦截" in disclosure
    manual = (PLUGIN / "manual" / "misakanet" / "MANUAL.md").read_text(encoding="utf-8")
    assert "10 分钟内重试放行" not in manual
    assert "持续拦截" in manual
    docs = (REPO / "docs" / "integrations" / "cindy.md").read_text(encoding="utf-8")
    assert "10 分钟内重试放行" not in docs


def test_every_file_the_manifest_names_exists():
    for label, path in named_paths(manifest()).items():
        assert path.exists(), f"{label} → {path} does not exist"
        if path.is_dir():
            assert any(path.iterdir()), f"{label} → {path} is empty"


def test_the_version_the_docs_name_is_the_manifest_version():
    version = manifest()["version"]
    texts = {name: (REPO / name).read_text(encoding="utf-8") for name in DOC_VERSION_PATTERNS}
    problems = version_mismatches(texts, version)
    assert not problems, (
        "the docs name a plugin version the manifest does not have (the 1.1.0 → 1.2.0 bump went "
        "through the package and not through its readers):\n  " + "\n  ".join(problems)
    )


def test_a_stale_version_in_a_doc_is_reported():
    """The gate can fail on the defect it forbids — measured live on 2026-11-04."""
    stale = {"docs/integrations/cindy.md": "仓库已到 **1.1.0**"}
    assert version_mismatches(stale, "1.2.0") == [
        "docs/integrations/cindy.md: names 1.1.0, the manifest is 1.2.0"
    ]
    same = {"docs/integrations/status.md": "plugin bundle `misakanet` 1.2.0, pending market review"}
    assert version_mismatches(same, "1.2.0") == []
    # A page that drops the sentence has lost the claim, not just the number.
    assert version_mismatches({"docs/integrations/cindy.md": "插件在审核中"}, "1.2.0") == [
        "docs/integrations/cindy.md: no longer states the plugin version"
    ]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is what parses the entry point")
def test_the_entry_point_parses():
    node = shutil.which("node")
    done = subprocess.run([node, "--check", str(PLUGIN / "main.js")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert done.returncode == 0, done.stderr


def test_plugin_version_constant_matches_the_manifest():
    """`PLUGIN_VERSION` is what the UA and X-MisakaNet-Version headers carry.

    The manifest version is what the market lists; they drifted once before (#4618's UA line made
    the constant load-bearing). Pinning the equality here means a bump that forgets one file fails
    in CI instead of in the endpoint's telemetry.
    """
    source = (PLUGIN / "main.js").read_text(encoding="utf-8")
    match = re.search(r"const PLUGIN_VERSION = '([^']+)'", source)
    assert match, "PLUGIN_VERSION is gone from main.js"
    assert match.group(1) == manifest()["version"], (
        f"main.js says {match.group(1)}, ghost.json says {manifest()['version']}"
    )


def test_the_client_id_comes_from_a_csprng_not_math_random():
    """The id is sent as X-MisakaNet-Client and counts distinct clients at the endpoint.

    The host's security contract (and the market review on PR 312) forbids weak randomness for any
    externally visible identifier, with no fallback when crypto is unavailable.
    """
    source = (PLUGIN / "main.js").read_text(encoding="utf-8")
    assert "Math.random(" not in source, "an externally visible id must not use Math.random"
    assert "getRandomValues" in source, "the client id must come from crypto.getRandomValues"
    assert "MISAKANET_NO_CSPRNG" in source, "a missing CSPRNG must fail, not fall back"


CAPABILITY_TERMS = {
    "zh-CN": ["报错", "异常", "CI 失败", "构建失败", "依赖冲突", "工具崩溃", "迁移", "preflight", "故障教训"],
    "en": ["error", "exception", "ci failure", "build failure", "dependency conflict",
           "tool crash", "migration", "preflight", "failure lesson"],
    "ja": ["エラー", "例外", "CI 失敗", "ビルド失敗", "依存関係の衝突", "ツールのクラッシュ",
           "移行", "preflight", "障害教訓"],
    "ko": ["오류", "예외", "CI 실패", "빌드 실패", "의존성 충돌", "도구 크래시",
           "마이그레이션", "preflight", "장애 교훈"],
}


def test_the_market_copy_names_the_real_failure_scenarios():
    """A buyer searching the market should find the plugin by the failures it actually covers.

    The four locales are maintained by hand alongside the manifest default; a copy edit that
    drops one scenario makes the package invisible for that whole class of failures.
    """
    entry = manifest()
    zh = json.loads((PLUGIN / "locales" / "zh-CN.json").read_text(encoding="utf-8"))
    assert entry["description"] == zh["description"], "manifest default copy drifted from zh-CN"
    assert entry["whenToUse"] == zh["whenToUse"], "manifest whenToUse drifted from zh-CN"
    for lang, terms in CAPABILITY_TERMS.items():
        locale = json.loads((PLUGIN / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
        copy = " ".join([
            entry["description"], entry["whenToUse"],
            locale["description"], locale["whenToUse"],
        ]).lower()
        missing = [term for term in terms if term.lower() not in copy]
        assert not missing, f"{lang}: market copy is missing capability terms {missing}"


def test_a_solved_problem_is_pointed_at_new_lesson_candidate():
    """The MANUAL used to tell a just-solved problem to submit `missing_lesson`.

    `new_lesson_candidate` is the taxonomy's bucket for "solved, no record yet"; `missing_lesson`
    means "searched, found nothing, still unsolved". PR 312's review caught the mismatch.
    """
    manual = (PLUGIN / "manual" / "misakanet" / "MANUAL.md").read_text(encoding="utf-8")
    solve_line = next(
        (line for line in manual.splitlines() if "刚解决" in line), ""
    )
    assert 'kind="new_lesson_candidate"' in solve_line, solve_line
    assert 'kind="missing_lesson"' not in solve_line, solve_line


# ── the GitHub release channel is gone (owner decision, 2026-12-08) ────────────────────────────
#
# The plugin used to declare `githubRelease` so sideloaded copies could look for a newer bundle on
# this repository's releases page. Measured on 2026-12-08: seven releases (`v1.5.51`…`v1.5.57`) were
# created by hand between 06:38 and 10:45, with titles in the manual command's shape and versions that
# **no commit in the repository carried** (the committed community manifest was 1.5.43). The host only
# scans the newest 30 releases, so that rate pushes the real version out of the window within a week
# — a user then installs a build whose source is not in git.
#
# Marketplace installs follow the marketplace (§1 of docs/integrations/cindy.md), so the channel was
# removed. These three tests are what keeps it removed without anyone remembering the decision.

def test_no_plugin_manifest_declares_a_release_channel():
    for manifest in (REPO / ".cindy-plugin" / "ghost.json",
                     REPO / ".cindy-plugin-community" / "ghost.json"):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        assert "githubRelease" not in data, (
            f"{manifest.parent.name} declares `githubRelease` again — the update channel is the "
            "marketplace only (owner decision 2026-12-08; see docs/integrations/cindy.md). Re-argue "
            "the three measurements there before re-adding it.")


def test_the_release_script_does_not_advertise_gh_release_create():
    source = (REPO / "scripts" / "release_cindy_plugin.py").read_text(encoding="utf-8")
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
    assert "gh release create" not in code, (
        "the release helper prints a `gh release create` command again — that is the path that "
        "produced seven source-less releases in one morning")
    assert 'githubRelease' in code, "the guard against re-adding the field is gone"


def test_the_bundle_workflow_is_gone():
    assert not (REPO / ".github" / "workflows" / "cindy-plugin-bundle.yml").exists(), (
        "the workflow that auto-created one release per plugin bump is back; the marketplace is the "
        "only update channel now")


# ── 2027-01-01 P1-2 / P1-3 / P1-4 / P2-5 package disclosures ────────────────

def test_both_channels_declare_the_persistent_library_and_disclose_its_lifecycle():
    terms = {
        "zh-CN": ("持久作品库", "卸载不删", "设置中可删除"),
        "en": ("persistent library", "survives uninstall", "delete in settings"),
        "ja": ("永続ライブラリ", "アンインストール", "設定で削除可能"),
        "ko": ("영구 라이브러리", "제거해도 유지", "설정에서 삭제"),
    }
    for base in (OFFICIAL, COMMUNITY):
        entry = json.loads((base / "ghost.json").read_text(encoding="utf-8"))
        assert entry.get("library") is True, f"{base.name}: must declare library:true"
        assert entry.get("minCindyVersion"), f"{base.name}: minCindyVersion must stay declared"
        for lang, needles in terms.items():
            doc = json.loads((base / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
            for needle in needles:
                assert needle in doc["description"], f"{base.name}/{lang}: description missing {needle!r}"
        zh = json.loads((base / "locales" / "zh-CN.json").read_text(encoding="utf-8"))
        assert entry["description"] == zh["description"]
        settings = (base / "settings.html").read_text(encoding="utf-8")
        for needle in ("持久作品库", "卸载不删", "设置中删除", "旧宿主"):
            assert needle in settings, f"{base.name}: settings must disclose {needle!r}"
    source = (OFFICIAL / "main.js").read_text(encoding="utf-8")
    assert "typeof cindy.library === 'function'" in source, "old hosts must fall back to data"
    assert "let memoryDegraded = false;" in source


def test_pi_guard_card_is_honest_and_never_claims_auto_install_or_enabled():
    for base in (OFFICIAL, COMMUNITY):
        settings = (base / "settings.html").read_text(encoding="utf-8")
        for needle in (
            "Pi 确定性守卫（可选）",
            "当前宿主不会自动代装",
            "设置 → Pi 扩展 → 管理扩展",
            "npm:misakanet",
            "不装也能用",
            "/misakanet",
            "旧 worktree",
            "不会显示「已启用」",
        ):
            assert needle in settings, f"{base.name}: Pi guard card missing {needle!r}"
        assert "一键自动启用" not in settings
        source = (base / "main.js").read_text(encoding="utf-8")
        assert "piGuardHintedVersion" in source, f"{base.name}: Pi hint needs a per-version marker"
        assert "agent === 'pi'" in source, f"{base.name}: Pi hint must target Pi sessions only"
        assert "Pi 确定性守卫（可选）" in source


def test_a_layer_transfer_ui_and_brain_protocol_are_present_without_new_network_targets():
    for base in (OFFICIAL, COMMUNITY):
        settings_html = (base / "settings.html").read_text(encoding="utf-8")
        for needle in ("导出为 JSON", "预览导入", "确认导入", "含本机私有排障内容", "memoryTransfer"):
            assert needle in settings_html, f"{base.name}: transfer UI missing {needle!r}"
        settings_js = (base / "settings.js").read_text(encoding="utf-8")
        for needle in (
            "memory-export-request", "memory-export-response",
            "memory-import-request", "memory-import-response",
            "dryRun: true", "dryRun: false", "BroadcastChannel('misakanet')",
            "fetch('/wake')", "navigator.clipboard",
        ):
            assert needle in settings_js, f"{base.name}: settings protocol missing {needle!r}"
        assert "https://" not in settings_js, f"{base.name}: transfer UI must not add network requests"
        source = (base / "main.js").read_text(encoding="utf-8")
        for needle in (
            "mergeMemoryPayloads",
            "MEMORY_EXPORT_FORMAT = 'misakanet-a-layer'",
            "memory-export-response",
            "memory-import-response",
            "MEMORY_REQ_DEDUPE_TTL_MS",
            "validateMemoryExport",
            "mergeMemoryImport",
            "path: 'drafts.json'",
        ):
            assert needle in source, f"{base.name}: main.js missing {needle!r}"


def test_manual_skill_and_docs_describe_the_new_behaviour_accurately():
    for base in (OFFICIAL, COMMUNITY):
        manual = (base / "manual" / "misakanet" / "MANUAL.md").read_text(encoding="utf-8")
        for needle in (
            "持久作品库", "卸载不删", "设置中删除",
            "导出 / 导入", "cindy_a_layer_transfer.py",
            "当前宿主不自动代装", "设置 → Pi 扩展 → 管理扩展",
            "npm:misakanet", "/misakanet", "旧 worktree", "不会显示「已启用」",
        ):
            assert needle in manual, f"{base.name}: MANUAL missing {needle!r}"
        assert "活不过一次卸载重装" not in manual
        assert "卸载重装即丢" not in manual
        skill = (base / "skills" / "misakanet-failure-memory" / "SKILL.md").read_text(encoding="utf-8")
        for needle in ("设置 → Pi 扩展 → 管理扩展", "npm:misakanet", "never claim the Pi guard is active"):
            assert needle in skill, f"{base.name}: SKILL missing {needle!r}"
    docs = (REPO / "docs" / "integrations" / "cindy.md").read_text(encoding="utf-8")
    for needle in (
        "持久作品库", "卸载不删", "设置中删除", "导出 / 导入",
        "cindy_a_layer_transfer.py", "20 项权限", "5 个工具",
        "设置 → Pi 扩展 → 管理扩展", "npm:misakanet",
    ):
        assert needle in docs, f"docs/integrations/cindy.md missing {needle!r}"
    assert "6 个工具" not in docs
    assert "卸载重装即丢" not in docs


def test_agent_skill_covers_non_pi_harnesses_without_pretending_hooks_exist():
    """ACP/Gemini and Claude Code sessions have no Pi hook; the bundled Skill is the explicit path.

    It must require preflight + search + get_lesson for risky work, say zero hits is not safety,
    require evidence-level disclosure, and never imply automatic search/injection on non-Pi
    harnesses. Pi guard rules stay intact (also guarded by the earlier Pi-bypass test).
    """
    for base in (PLUGIN, PLUGIN.parent / ".cindy-plugin-community"):
        skill = (base / "skills" / "misakanet-failure-memory" / "SKILL.md").read_text(encoding="utf-8")
        for needle in (
            "ACP/Gemini", "Claude Code", "non-Pi",
            "no automatic failure search or local A-layer injection",
            "misakanet_preflight", "misakanet_search", "misakanet_get_lesson",
            "preflight zero hits is not low risk",
            "zero hits", "proof of safety",
            "evidence level", "E0", "E3",
            "设置 → Pi 扩展 → 管理扩展", "npm:misakanet",
            "never claim the Pi guard is active",
            "do **not** retry that exact command", "stays blocked",
        ):
            assert needle in skill, f"{base.name}: SKILL must state {needle!r}"
        assert "activation hook is guaranteed" not in skill
        manual = (base / "manual" / "misakanet" / "MANUAL.md").read_text(encoding="utf-8")
        for needle in (
            "ACP/Gemini", "Claude Code", "自动失败检索", "A 层注入",
            "injected", "lastInjectedAt", "adopted", "lastAdoptedAt",
        ):
            assert needle in manual, f"{base.name}: MANUAL must state {needle!r}"
    docs = (REPO / "docs" / "integrations" / "cindy.md").read_text(encoding="utf-8")
    for needle in ("ACP/Gemini", "Claude Code", "injected", "adopted", "lastInjectedAt", "lastAdoptedAt"):
        assert needle in docs, f"docs/integrations/cindy.md missing {needle!r}"
