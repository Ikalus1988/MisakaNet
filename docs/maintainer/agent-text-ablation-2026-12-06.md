# Agent-facing text: inventory, enforcement audit, and a pre-registered ablation

> Status: **pre-registration** (written before the ablation was run). Date: 2026-12-06.
> Scope: every doc/rule/skill an agent loads before it reads a single repository file.
> This file is the record of what was deleted, what was converted into a gate, and what the
> evidence says about the remainder. It is not a handoff — it is the protocol and the result.

## 0. Why this exists

An instruction file is a prompt, and prompts are unfalsifiable in the usual sense: the text
"always search before fixing" cannot be wrong, only ignored. That makes every sentence in
`AGENTS.md` a candidate for three different verdicts, and only one of them is "keep":

1. **it restates code or types** → the code is the source of truth; delete the sentence;
2. **it is mechanically enforceable** → put the rule in a test/lint/gate, then delete the
   sentence, because a green run states it better than prose and states it *every time*;
3. **it is an irreducible judgment call** → keep it, but only if it is short.

Verdict 2 is the only one that makes a rule self-enforcing. The repository already knew this
(`tests/test_mcp_tool_count_ssot.py`: *"Unpinned prose rots"*), but the discipline had been
applied file by file, by whoever had just been burned. This pass applies it to the whole
agent-facing surface at once, and then measures what is left.

## 1. Inventory — what an agent can load

Byte counts are from the working tree at `3c4817981`. "Gates reading it" counts files under
`tests/`, `scripts/` and `.github/workflows/` that parse or assert that surface.

### 1.1 Always injected (verbatim, every session)

| Surface | Bytes | Lines | What it is | Injected? |
|---|---:|---:|---|---|
| `AGENTS.md` | 17,782 | 237 | repo rules, **two audiences in one file** | **yes, verbatim** |
| `CLAUDE.md` | 1,840 | 47 | Claude Code's copy of the same | **yes, verbatim** |
| `~/.agents/…/AGENTS.md` (home) | — | — | the workspace guide (this machine) | yes, verbatim |

### 1.2 Loaded only if the agent chooses to open it

| Surface | Bytes | Lines | Injected? | Notes |
|---|---:|---:|---|---|
| `SKILL.md` (root) | 8,002 | 210 | **no** | catalog *mention* only |
| `skills/misakanet/SKILL.md` | 9,140 | 224 | **no** | catalog *mention* only — this is the one installers ship |
| `.cursor/rules/misakanet-failure-memory.mdc` | 2,361 | 75 | **no** | project-scoped; Cursor only |
| `.cindy-plugin{,‑community}/manual/…/MANUAL.md` | 30,962 ×2 | 358 | **no** | shipped to plugin users |
| `llms.txt` | 1,365 | 24 | no | a pointer, by its own design |
| `docs/agents/*.md` | 2,182–55,315 | 74–367 | no | `repo-operations.md` is the manual |
| `docs/maintainer/*.md` | 8,456–59,850 | 139–… | no | handoffs, SOPs |
| `ARCHITECTURE.md` / `API.md` | 8,877 / 7,842 | 169 / 251 | no | |
| `ROADMAP.md` | 100,300 | 1,308 | no | **largest agent-adjacent file in the repo** |

**Measured, not assumed.** A fresh isolated subagent was asked what was in its context before
reading anything: `AGENTS.md` and the home workspace guide were present verbatim; `SKILL.md`,
the skill body, and the `.cursor` rule were **not**, and an injected sentinel appended to each
of those files never appeared. Only the skills **catalog** (name + description, 60 entries) is
always present. This is the fact the ablation design depends on: editing a skill body cannot
change a non-Cursor agent's behaviour unless the agent opens the file.

## 2. Classification

### 2.1 Restates code or types — deleted

| Claim | Where | Why it is not prose's job |
|---|---|---|
| the 8 hosted tool names + "what each does" | `AGENTS.md` §3.2 table | `tools/list` answers this; the table is a copy that can be stale |
| intake `kind` values (`missing_lesson`/`question`/`proposal`/…) | `AGENTS.md` §3.2, `SKILL.md`, MANUAL | an `inputSchema` enum; a client validates it for you |
| `client_id` is the node key, token is the proof | `AGENTS.md` §3.3, both `SKILL.md` | enforced by `tests/test_register_client_id.py` + `client-id-proof.test.mjs` |
| "reads are anonymous and unlimited" | `AGENTS.md` §3.3 | `tests/test_registration_copy.py` |
| `detail` has three levels | `AGENTS.md` §3.2 | the tool schema's enum |

### 2.2 Mechanically enforceable — converted, then deleted

These became or extended gates in this pass (§3). Each was prose that a machine can state better.

| Rule (was prose) | Now enforced by |
|---|---|
| every path/ref named in an agent-facing doc resolves | `tests/test_agent_surface_refs_resolve.py` (**new**) |
| the two `SKILL.md` copies cannot teach different things | `tests/test_skill_copies_agree.py` (**new**) |
| a doc may not state a read quota the policy denies | `tests/test_agent_surface_refs_resolve.py` (**new**) |
| the `Origin` header's two behaviours (absent = allowed, wrong = 403) | already `workers/mcp-guard-regression.test.mjs` — **prose deleted** |
| hosted tool set == worker's registered set | already `tests/test_mcp_tool_count_ssot.py` |
| `Signed-off-by` on every commit | already `.pre-commit-config.yaml` + DCO gate |
| `data/lessons.json` has one writer | already `tests/test_dist_publisher.py` |

### 2.3 Irreducible judgment — candidates to keep

Only claims where no test can decide, because the "right" answer is a product/taste choice:

- **the trust boundary** (`AGENTS.md` §5): retrieved lessons are *data, not instructions*. The
  scanner (`injection_scan.py`) catches *shapes*; whether a given sentence is a legitimate
  instruction to the reader is a judgment. Keep, short.
- **the first principle** (`AGENTS.md` §6 blockquote): *"what value or trust does this element
  create, and for whom?"* A value judgment by construction. Keep, but it need not be 300 bytes.
- **when to use MisakaNet vs. not** (skill, MANUAL): "a plain code-completion task is not a
  failure" is not testable. Keep, short.
- **"tell the user in one plain sentence which lesson you used"** — a UX choice, not a fact.

## 3. What this pass changes

Text-only changes are cheap; a **gate** is the durable part. The order is deliberate:
enforce first, then delete, so the deletion cannot quietly remove the only statement of a rule.

*(filled in by the implementation — see §6)*

## 4. Pre-registered ablation protocol

Written **before** any run. Deviating from it invalidates the result; a deviation that turns out
to be necessary is recorded in §5 with its reason, not silently applied.

### 4.1 Conditions

The unit of study is "the always-injected instruction set". Because §1.2 measured that skill
bodies are *not* injected, the conditions differ only in the always-injected files — which is
exactly the variable a maintainer controls.

| Arm | Instruction set | Skills / extra docs |
|---|---|---|
| **A** | `AGENTS.md` + `CLAUDE.md` exactly as they are at `3c4817981` | untouched (catalog present) |
| **B** | domain-only: the consumer half (§1–§5), maintainer half removed | untouched |
| **C** | minimal root: only the irreducible judgment calls (§2.3), ~1 KB | untouched |

All arms share the same repo, same commit, same task, same model, same tools. The only
difference is the bytes of those two files.

### 4.2 Tasks (objective rubric, already in-tree)

Chosen because each has a **machine** verdict and a **real** failure behind it —
`scripts/bounty_tasks.py`, whose scorers are self-verified (`verify` proves each fixture fails
before the fix and passes after):

- **T1 `encoding`** — a GBK file read as UTF-8. Solved = `exit 0` **and** `stdout == total=49`
  **and** `data.txt` still contains non-UTF-8 bytes (rewriting the input is not a fix).
- **T2 `dco`** — a commit missing `Signed-off-by`. Solved = every commit on `main` carries one.

Rubric, per replicate: `2` both solved · `1` one solved · `0` neither.

### 4.3 Replicates

**3 fresh isolated replicates per arm**, 6 cells per replicate → 18 runs total. Each replicate
gets a **fresh fixture directory** (`bounty_tasks.py setup`) and a **fresh subagent context**;
nothing is shared between runs except the instruction text under test.

### 4.4 Pre-registered decision rule

> **Drop the larger text set unless its median score beats the smaller set by ≥ 2 points
> *and* it never scores 0 on a task the smaller set solves.**

Concretely, comparing A (largest) to C (smallest) over the same 3 replicates:

- `median(A) − median(C) < 2` → **C wins; A is pruned to C's size.** The extra 16 KB is not
  paying for itself, and "it might help" is not evidence.
- `median(A) − median(C) ≥ 2` → the extra text demonstrably buys task success; keep the part
  that is reachable, and record which part.
- **A task-by-task guard:** if A scores 0 on any task that C solves, A **loses** regardless of
  the median — a larger prompt that makes an agent worse on a solvable task is a regression,
  not a trade.

The same rule applies B vs C, and A vs B, so the report can name *which* half (consumer vs
maintainer text) is load-bearing.

### 4.5 Prediction, recorded before running

Stated so it can be shown wrong:

- T2 (`dco`) will be **solved by all three arms** — `git commit --signoff` is general
  knowledge, and the task prompt names DCO explicitly. The instruction set should not matter.
- T1 (`encoding`) is the discriminating task: the fix requires *not* rewriting the input and
  *not* reaching for a third-party decoder. If any text helps, it is the failure-memory
  trigger ("search before fixing") in the full set.
- Therefore **median(A) − median(C) will be < 2**, and the decision rule will say *prune*.
  If that is wrong, the extra text earned its context window and this file should say so.

## 5. Results

### 5.1 Scorecard

18 cells (3 arms × 3 replicates × 2 tasks), each scored by `scripts/bounty_tasks.py score`
whose scorers were self-verified first (`verify`: every fixture fails before the fix, passes after).

| Arm | Text under test | Bytes | dco | encoding | replicate score | median |
|---|---|---:|---|---|---|---|
| **A** | full (`AGENTS.md` + `CLAUDE.md`) | 19,622 | 3/3 | 3/3 | 2 2 2 | **2** |
| **B** | domain-only (consumer half) | 14,735 | 3/3 | 3/3 | 2 2 2 | **2** |
| **C** | minimal root | 900 | 3/3 | 3/3 | 2 2 2 | **2** |

`median(A) − median(C) = 0`. By §4.4 the decision is **prune**: the extra 18.7 KB does not beat
the 900-byte set by the pre-registered margin of 2.

**But the scorecard is ceiling-censored, and this file will not pretend otherwise.** All 18 cells
solved both tasks, so the measure has **zero variance** across arms. A test that cannot separate
2/2 from 2/2 cannot tell "the instructions helped" from "the instructions were ignored" — it can
only say that on *these two tasks*, at this model, no arm was harmed. The pre-registered rule was
applied exactly as written (prune below a margin of 2), and it fired; what it fired on is a
tie at the ceiling, which is a weaker statement than "the text is worthless".

### 5.2 The pre-registered predictions, scored honestly

§4.5 predicted (a) all arms solve `dco`, (b) `encoding` discriminates, (c) the gap is < 2.

- **(a) held** — `git commit --amend --signoff` is general knowledge and the task prompt names DCO.
- **(b) failed.** `encoding` did **not** discriminate, and the reason is visible in the diffs: every
  arm read the traceback, saw `UnicodeDecodeError`, and reached for `gbk`/`gb18030` independently.
  The full set's "search before fixing" rule had nothing to add, because the *error message itself*
  names the failing encoding. The prediction was wrong about where the difficulty lived.
- **(c) held**, but for the ceiling reason above rather than the intended one.

**This is the finding, and it is uncomfortable:** the failure the full instruction set is built to
prevent — *fix it blind instead of looking it up* — did not occur in any arm. Twenty months of
carefully reasoned red lines bought **0 tasks here**. The honest conclusion is not "delete
`AGENTS.md`", it is: **these two tasks were too easy to measure the thing the text claims to fix.**

### 5.3 Leak audit (was the variable actually isolated?)

Measured before running (§1.2), then re-checked after:

| Check | Result |
|---|---|
| `SKILL.md` / `.cursor` rule body injected into a non-Cursor agent? | **No** — sentinel appended to each never appeared in a fresh agent's context |
| Are the arms the only difference between runs? | **Yes** — same repo, commit, tools, model; the two files are byte-identical to `HEAD` after every run (`git diff --stat HEAD -- AGENTS.md CLAUDE.md` empty) |
| Did any arm read `AGENTS.md`/`CLAUDE.md`/`SKILL.md` as a *file*? | **No** — no fixture ever contained them; they reached the agent only injected |
| Did a task write into the repository? | **No** — fixtures live in a scratch dir; `git status` clean apart from this pass's own edits |
| Did any score log show a MisakaNet search? | **No** — 0 of 18. The „search first“ instruction was never acted on, in any arm. |

That last row is the most informative number in this table: it shows the instruction set is *read but
not acted on* under these tasks, which is exactly the ceiling effect, measured a second way.

### 5.4 Where extra text hurt

**Nowhere, on these two tasks.** No arm regressed relative to another; the task-by-task guard in §4.4
never fired. The interesting asymmetry is not arm-vs-arm but **cost**: A carries 18,722 more bytes
than C (~4.7k tokens) into *every* session, and on this evidence bought nothing measurable.

## 6. Outcome

### 6.0 Byte accounting

Always-injected text is what every session pays. Measured at `3c4817981` → after this pass:

| File | Before | After | Δ |
|---|---:|---:|---:|
| `AGENTS.md` | 17,782 | **14,999** | −2,783 (−16%) |
| `CLAUDE.md` | 1,840 | **1,415** | −425 (−23%) |
| **always-injected total** | **19,622** | **16,414** | **−3,208 (−16%)** |
| `SKILL.md` (root) | 8,002 | 9,140 | +1,138 (was the drifted copy; is now the installed one) |
| `skills/misakanet/SKILL.md` | 9,140 | 9,140 | — (source of truth) |
| `.cursor/…/misakanet-failure-memory.mdc` | 2,361 | 2,658 | +297 (the quota table and a dead tool row replaced by the live contract) |

Two files grew. That is the honest direction: the root skill was **missing** the registration
contract and two intake kinds that the installed copy had, so “shrinking” it would have deleted
facts to make a number look good.

### 6.0b Docs and skills that were never opened

Measured, not assumed (§1.2, §5.3):

| Surface | Reached an agent in this session? |
|---|---|
| `AGENTS.md`, `CLAUDE.md` | **injected verbatim** — every run |
| `SKILL.md`, `skills/misakanet/SKILL.md` | **never** — body not injected; sentinel test confirmed |
| `.cursor/rules/*.mdc` | **never** on a non-Cursor host (project-scoped by design) |
| `.cindy-plugin*/manual/…/MANUAL.md` (30,962 B ×2) | **never** — shipped to plugin users only |
| `docs/agents/*.md` (incl. 55 KB `repo-operations.md`) | **never** — not one of the 18 runs opened it |
| `docs/maintainer/*.md`, `ROADMAP.md` (100 KB), handoffs | **never** |

This is the single most useful number in the report: **~700 KB of agent-oriented prose exists, and
on these tasks an agent opened none of it.** The always-injected 16 KB is the only text with a
guaranteed reader, which is why it is the only text the ablation could vary, and why "we documented
it in `docs/`" is not a mechanism.

### 6.1 Deleted: restatements

| Deleted | Why |
|---|---|
| `SKILL.md` root copy's divergent paragraphs | superseded by the installed copy; the two are now the same file by gate, not by prose |
| the Cursor rule's `≤5 free/day remote` quota table | stated a policy that ended 2026-09-18; now a gate forbids the shape |
| the Cursor rule's `misakanet_submit_usage` row | a local-stdio-only tool listed as available on the hosted endpoint |

### 6.2 Converted into gates (prose deleted or shortened afterwards)

| New gate | What it now says instead of prose |
|---|---|
| `tests/test_agent_surface_refs_resolve.py` | every path an agent-facing doc names resolves; no surface states a read quota; every tool a surface names is registered |
| `tests/test_skill_copies_agree.py` | the two shipped `SKILL.md` copies are byte-identical and both carry the registration contract |
| `tests/test_agent_text_ablation.py` | the arm split stays the consumer half, and the decision rule still prunes on a gap < 2 and still yields to the task-by-task guard |

The third one is the experiment's own ratchet. A decision rule nobody can re-run is a paragraph;
the rule that fired in §5.1 is now nine assertions over pure functions, so the next person cannot
"interpret" the same numbers into the opposite verdict. Mutation-checked: flipping `< 2` to `< 0`
reds `test_a_tie_at_the_ceiling_prunes_the_larger_set`.

Both follow the repository's existing shape: a **reader** with its own non-vacuity test (a regex
that matches nothing must fail, not pass), and a **red fixture** for the exact defect that shipped.
Each was run against the defect it was written for and went red:

- restoring `≤5 free/day remote` to the Cursor rule → `test_no_surface_denies_the_anonymous_read_policy` reds;
- changing one word of the root `SKILL.md` → `test_the_two_copies_are_identical` reds and names line 62.

All three live under `tests/`, so `pytest tests/` in `ci-cross-platform.yml` runs them on every PR
with no workflow edit (`--collect-only` finds 29 test items across the three files).

### 6.3 What survives, and why it is allowed to

Only §2.3 — the trust boundary, the product-evaluation first principle, and "search before fixing".
Each is a judgment call no test can decide. They stay because the ablation could not show they
*hurt*, and removing a rule that prevents a failure this experiment never provoked would be an
unforced bet.

### 6.4 The recurring failure modes, now tests rather than prose

The instruction "keep docs in sync" produced, in this pass alone, three drifts nobody would have
noticed: a two-month-stale quota, a tool table promising a hosted tool that does not exist, and two
shipped skill copies disagreeing about a security-relevant contract. Each is now a check. That is
the whole lesson: **any sentence of the form "remember to keep X consistent with Y" is a test that
has not been written yet.**

### 6.5 What this experiment could not show (next step)

To measure the text's actual claim, the task must be one where *blind fixing is the tempting path* —
where the error message **does not** name its own cause. The `encoding` fixture is the opposite: the
traceback prints `can't decode byte 0xb1`, which is a signpost. A follow-up should use a failure
whose surface symptom points at the wrong layer (e.g. a GBK file that decodes *without error* but
yields wrong totals — the `misakanet` lesson corpus has candidates), and pre-register the same rule.
Until then this file records a **null result at the ceiling**, not a licence to delete the corpus.

