---
# Copy this block and replace every value. It must parse as YAML — a JSON object
# also works, because JSON is a subset of YAML. (Until 2026-09-17 this block glued a
# legacy JSON line underneath these keys, so the whole block parsed as *nothing* and
# the gate reported "missing required field: title" for a title that was right there.)
domain: "meta"                                    # REQUIRED — a topic from data/domains.json
title: "<English Title: 4-120 chars>"             # REQUIRED — 4-120 chars
tags:                                             # REQUIRED — 1-10 tags, each >= 2 chars, unique
  - "<tag1>"
  - "<tag2>"
status: "draft"                                   # REQUIRED — draft | published | archived | active | stale | superseded
evidence_level: "E1"                              # REQUIRED — E0-E4 (or provenance.evidence); E2/E3 need a resolvable source
summary_plain: "<plain-language sentence, <= 120 chars>"      # required for NEW lessons (#1783)
trigger: "<error fragment or keyword phrase, <= 160 chars>"   # required for NEW lessons (#1783)
verify: "<checkable pass/fail criterion, <= 200 chars>"       # required for NEW lessons (#1783)
---

# <English Title>

## Problem

<!-- What went wrong? What was the symptom? Be specific. -->

## Root Cause

<!-- Why did it happen? Include technical detail. -->

## Solution

<!-- How to fix it. Include commands, config, or code. -->

### Step 1

### Step 2

### Step 3

## Verification

<!-- How to confirm the fix works. -->

## Notes

<!-- Caveats, edge cases, related lessons. -->

---

### Template Rules

| Rule | Standard | Reason |
|------|----------|--------|
| **Filename** | `kebab-case-english.md` | No Chinese, no project prefixes |
| **Frontmatter** | YAML inside `---` (JSON also accepted: it is a YAML subset) | A block that does not parse makes **every** required field read as missing |
| **Required fields** | `title`, `domain`, `tags`, `status`, `evidence_level` (or `provenance.evidence`) | Schema enforcement |
| **Domain** | One of the 46 topics in `data/domains.json` | The gate rejects a domain outside that vocabulary |
| **Tags** | 1-10 tags, 2+ chars each | BM25 retrieval |
| **Section order** | Problem → Root Cause → Solution → Verification | Consistency |
| **Intake link** | `provenance.issue: "#123"` — or `provenance.issues: ["#123", "#124"]` when one lesson converts several reports of the same failure. Each intake may be claimed by exactly one lesson; the receipt names the lesson for every number listed | The receipt, and "is this intake done?" |
| **Structured fields** | `summary_plain`, `trigger`, `verify` — required for **new** lessons (#1783) | Answerable in plain language + retrievable by fragment |
| **SEO overrides** | `seo_title`, `seo_description` — opt-in, per page; not required and not for batch use | Override `<title>` / meta description only for a page with a measured search-intent mismatch |
| **Code blocks** | Language-specified fenced blocks | Syntax highlighting |
| **Paths** | `<placeholder>` not `/home/user/...` | Portability |

---

### Structured Fields (optional for the corpus, required for new lessons)

Three **optional** frontmatter fields (#1783). They never replace
`Problem` / `Root Cause` / `Solution` / `Verification` — the body is still the lesson,
these are what make it *findable* and *usable* by a non-technical reader.

```yaml
summary_plain: "公司网络里装不上 Python 包，是因为下载源要先换成公司内部的镜像。"
trigger: "pip install timeout behind proxy"
verify: "pip install -v httpie 退出码为 0"
```

| Field | What it is | Limit |
|-------|------------|-------|
| `summary_plain` | One plain-language sentence for a non-technical reader — what happened, in words a non-engineer can repeat to a colleague | ≤ 120 chars |
| `trigger` | The short, matchable condition that should make an agent **search** — an error fragment or keyword phrase, not a question | ≤ 160 chars, one line |
| `verify` | A checkable pass/fail criterion — something a reader can run or observe, and that fails when the fix is absent | ≤ 200 chars |

**`summary_plain`** — one sentence a model can repeat to the user verbatim:

```yaml
# ✅ good: names the symptom and the cause in plain words
summary_plain: "公司网络里装不上 Python 包，是因为下载源要先换成公司内部的镜像。"

# ❌ bad: a restatement of the title, in jargon, that tells the reader nothing
summary_plain: "pip 的 index-url 配置异常导致的解析超时问题。"
```

**`trigger`** — the corpus is indexed by error text and keywords, so a whole-sentence
Chinese question retrieves **nothing**; a distinctive fragment retrieves the lesson:

```yaml
# ✅ good: the words that actually appear in the error, short enough to match
trigger: "pip install timeout behind proxy"

# ❌ bad: a natural-language question — nothing in the index matches it
trigger: "我的构建为什么一直失败，应该怎么解决？"
```

**`verify`** — checkable, i.e. a reader can tell pass from fail without asking you:

```yaml
# ✅ good: a command with an observable result
verify: "pip install -v httpie 退出码为 0"

# ❌ bad: not a criterion at all — nothing to run, nothing to observe, and it
# cannot fail, so it verifies nothing
verify: "注意编码问题"
```

Full definitions, why `trigger` matters for retrieval, and the optional corpus
backfill: `docs/maintainer/lesson-fields.md`.

---

### Optional SEO Overrides (`seo_title` / `seo_description`)

Two **optional** frontmatter fields, intentionally opt-in and per page. They only
change the lesson page's `<head>` — `title`, `og:title`, `meta description` and
`og:description` — and **never** the frontmatter `title`, page `<h1>`, slug or body.
Leave them out unless a page has a measured search-intent mismatch worth testing.

```yaml
seo_title: "Docker Compose networks & depends_on: app crashes on startup"
seo_description: "Failure lesson, not a tutorial: containers crash before Postgres accepts TCP; compose service hostnames don't resolve. Fix: custom network + healthchecks."
```

- `seo_title` is the **full** `<title>` (no automatic `— MisakaNet` suffix); collapsed to one line.
- `seo_description` is clipped to 160 chars; drafts still get a `Draft (not published): ` prefix.
- Changing them requires the normal generated-file chain (`update_lessons_json.py` →
  `build_lesson_pages.py` → `export_public_vocabulary.py`, plus `gen_ranking_snapshot.py` under WSL).
  Details: `docs/maintainer/lesson-fields.md` §5.
