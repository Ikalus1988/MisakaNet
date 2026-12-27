# `docs/llms-full.txt`：从手写清单改为生成物并加存活门禁（2026-12-28）

## 缺陷

`docs/llms-full.txt` 是 `docs/.well-known/agent.json`（`endpoints.llmsFull`）和
`docs/.well-known/api-catalog` 对外公布的全量页面索引，但它在首次手写后**没有任何写入者**：

- 文件声称 `## Lessons (205)`，而仓内 `data/lessons.json` 与 `docs/lessons/` 都是 **1381** 条；
- 205 条 lesson URL 里有 **88** 条在本地的 `docs/lessons/<slug>/index.html` 根本不存在
  （课程页 slug 跟着标题/改名变过，手写清单停在旧 URL 上）；
- 没有生成器、没有 CI 或 pytest 读取它。`docs.yml` 只检查课程页/topic 页与 sitemap，
  `sync_lesson_count.py --check` 的受管面里也没有它。

结果：按 `agent.json` 抓取索引的 agent / 爬虫拿到 205 这个过期规模和 88 条死链。

用新门禁回放旧文件（`git show HEAD:docs/llms-full.txt`）：

- `scripts/build_llms_full.py::validate_document` 报 **91** 条问题：
  - **88** 条 `lesson URL ... has no local page`；
  - 1 条 `Lessons heading says 205, canonical count is 1381`；
  - 其余为题/计数相关的一致性问题。

## 修法

### 生成器 `scripts/build_llms_full.py`

- **计数来自 SSOT，不手写**：`## Lessons (N)` 的 `N` 与条目数都来自
  `sync_lesson_count.canonical_count(root)`（即 `data/lessons.json` 的行数）；Guides 的计数来自
  `docs/*.md` 的发现结果；Sections 的计数来自清单长度。
- **URL 来自页面生成器同一套粘性 slug 规则**：`build_lesson_pages.py` 新抽出
  `assign_slugs()`（id 钉子 → 标题钉子 → 新标题 slug），`plan_with_slugs()` 与 llms-full 生成器都
  调用它，避免两份“这篇课程到底在哪个 URL”的实现漂移。`docs/.generated-pages.json` 的
  `slugs`/`titles` 是钉子状态。
- **URL 编码规则与站点一致**：`docs/lessons/` 目录名是**原始 UTF-8 slug**（例如中文标题生成的
  `对拍-405-行-0-偏差仍全错...`），页面 `canonical`、`og:url` 和 `sitemap.xml` 都直接写原始
  UTF-8 slug，不预先 percent-encode（`build_lesson_pages.py` 的 `_redirects` 注释记录过：
  原地写 `%E7...` 会被平台二次编码）。生成器照同样规则输出；门禁对 URL 段做
  `urllib.parse.unquote` 后再检查安全字符并映射到磁盘目录，因此 percent-encoded 的等价写法
  也能被正确解析，但生成物始终是站点同款原始 UTF-8。
- **Guides & articles**：从 `docs/*.md` 自动发现（排除 `NON_GUIDE_DOCS` 里 8 个非指南页），
  保持原来 58 条列表；每条 URL 解析到 `docs/<slug>.md` 或 `docs/<slug>/index.html`。
- **Sections**：`install` / `journey` / `search`，每条解析到 `docs/<slug>/index.html`。
- 写入使用 `scripts/write_if_changed.py`，未变化不写盘，保持行尾不变。

### 接入生成链

- `scripts/update_lessons_json.py` 在写出已发布索引的同一个分支（`OUTPUT == PUBLISHED_INDEX`）里调用
  `refresh_llms_full()`。所以：
  - 每日 / 自动 `update-lessons.yml` 更新课程后会带上 `docs/llms-full.txt`；
  - `publish-dist.yml` 从 `main` 重建 `dist` 前会重生成它，不会出现 main 与 dist 两套源；
  - `lesson-gate.yml` 的 main-side 链会因为 `check_dist_diff.py main-side`
    发现提交里漏了它而报 stale；
  - 测试把索引重定向到临时路径时不会写这份已发布文件。
- `scripts/ci/check_dist_diff.py` 的 `MAIN_SIDE` 增加 `docs/llms-full.txt`（它留在 `main`，
  测试与 `docs.yml` 直接读取；dist 只做原样携带）。
- CI 门禁：
  - `tests/test_llms_full.py`（必需 pytest 矩阵里）；
  - `docs.yml` 的 push 步骤 `python3 scripts/build_llms_full.py --check --quiet`；
  - `pr-checks.yml` audit 的 full-scope 步骤 `python3 scripts/build_llms_full.py --check`。
- `scripts/build_llms_full.py --check` 同时检查**文本**和**磁盘**：文本必须等于
  `render(root)`；解析文档本身，核对三个段落的标题计数与条目数、Lessons 计数等于 canonical
  count，并逐条检查 `docs/lessons/<slug>/index.html`、指南源文件、Section 页面确实存在。

### 门禁正反验证

- **旧文件必红**（`git show HEAD:docs/llms-full.txt` 喂给 `validate_document`）：
  91 条问题，其中 88 条 missing local page、1 条 `205 != 1381`。
- **新文件**：`python3 scripts/build_llms_full.py --check` → ✅ 1381 lessons；
  生成后 missing = 0；lesson bullets = 1381（唯一）= canonical count = 1381。
- **防假绿**（`tests/test_llms_full.py`）：
  - 在 tmp 根生成后删除 `docs/lessons/alpha-lesson/index.html` → `problems()` 报
    `no local page`，CLI `--check --root <tmp>` 退出 1；
  - 把标题改成 `## Lessons (205)` → 报 heading 与目录计数不符；
  - 把一条 lesson URL 改成不存在的 slug → 报 `no local page`；
  - 删掉一条 bullet → 报标题计数与列出条目数不符；
  - 删除指南源文件但文档仍链接 → 报 `no local source page`；
  - 参考页（`docs/insights/report.html`）与目录格式的指南目标不会被误报。

## 刻意不改

- 没有改历史 `docs/data/lessons.json`、`docs/field-reports/**`、`docs/maintainer/handoff-*.md`
  里的旧计数（历史记录保留原样）。
- 没有手写补 1381 条链接，也没有在生成器里写死 205/1381。
- 没有改 `docs/llms.txt` 的计数机制（仍由 `sync_lesson_count.py` 管理）；
  `agent.json` / `api-catalog` 的 llmsFull URL 保持不变，测试断言它们指向
  `https://misakanet.org/llms-full.txt` 且与生成文件 `docs/llms-full.txt` 的静态托管路径一致。
- 没有改部署、没有 force push、没有合并 PR。
