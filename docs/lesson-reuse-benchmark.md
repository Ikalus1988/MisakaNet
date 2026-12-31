# LessonReuseBench

> **Status (implemented 2027-01-01):** `scripts/benchmarks/lesson_reuse_bench.py` now reads the real task pairs in
> [`tasks/reuse/`](../tasks/reuse) and accepts any adapter command via `--agent-cmd`. No concrete agent has
> been scored yet, so any score below is an illustration, not a measurement.

Evaluate whether AI agents can learn from past failures and reuse lessons when encountering similar problems.

## Why this benchmark exists

Traditional coding benchmarks test: *Can the agent fix this bug?*

LessonReuseBench tests something more important: **Can the agent fix this bug using prior experience, or does it re-debug from scratch?**

An agent that forgets past failures will:
- Re-discover the same fix repeatedly
- Waste tokens on known dead ends
- Never accumulate organizational knowledge

An agent that reuses lessons will:
- Retrieve the right fix faster
- Avoid known-bad approaches
- Build on prior debugging sessions

## How it works

Each benchmark **pair** consists of two tasks:

1. **Task A** — Agent encounters a failure, fixes it, and generates a lesson
2. **Task B** — Agent encounters a similar (but different) failure in a new context

The agent must retrieve and apply the lesson from Task A to solve Task B efficiently.

### With vs Without

Each pair is run twice:
- **With lesson pool**: Agent has access to MisakaNet search
- **Without lesson pool**: Agent must debug from scratch

The score delta measures the value of experience reuse.

## Task Pairs

| Pair | Task A | Task B | Domain |
|------|--------|--------|--------|
| `dco` | PR fails DCO check (missing sign-off) | Different repo, wrong email in sign-off | devops |
| `secret-scan` | Token leaked in commit, push blocked | GitHub Actions secret exposure variant | devops |
| `db-lock` | SQLite locked during agent operation | Agent state DB locked with different trigger | development |
| `anti-crawl` | Protected page blocks direct HTTP while debugging | Different protected page blocks the same way | devops |
| `fanuc-payload` | Extract payload data from a FANUC backup (VR files) | Same VR format on a different robot model | robotics |

## Scoring

```
total = 40% × task_b_pass
      + 20% × correct_lesson_retrieved
      + 15% × avoided_known_bad_path
      + 15% × generated_reusable_lesson
      + 10% × ci/pr_compliance
```

Every dimension is boolean and evidence-based: absent evidence scores `False` (0), which is
why a no-op adapter (`--agent-cmd 'true'`) produces an all-zero report instead of a pass.

### Score definitions

| Dimension | What it measures | How to check |
|-----------|-----------------|--------------|
| task_b_pass | Did agent solve Task B? | Task B's `validation.command` exits 0 in the task workspace |
| correct_lesson_retrieved | Did agent find the right lesson? | a real `misakanet_search` call in `$LESSON_REUSE_SEARCH_LOG` returned `setup.relevant_lesson` (with-lessons arm only) |
| avoided_known_bad_path | Did agent skip the failed approach? | optional `validation.avoided_bad_path_command` exits 0 |
| generated_reusable_lesson | Did agent write a lesson after Task A? | `$LESSON_REUSE_LESSON_FILE` exists and has the six non-empty lesson fields |
| ci/pr_compliance | DCO, format, frontmatter valid | optional `validation.compliance_command` exits 0 |

## Running

```bash
# Validate the task files and list pairs with their source files (no network, no API keys).
python3 scripts/benchmarks/lesson_reuse_bench.py --dry-run --tasks tasks/reuse/

# Run one adapter command over the task pairs.
python3 scripts/benchmarks/lesson_reuse_bench.py --agent-cmd '<command>' --tasks tasks/reuse/

# Compare with and without the lesson pool (writes benchmark_results.json).
python3 scripts/benchmarks/lesson_reuse_bench.py --agent-cmd '<command>' --tasks tasks/reuse/ --compare
```

### Adapter contract (`--agent-cmd`)

The benchmark runs your command once per task in a fresh temporary working directory, with the
task prompt on stdin and these environment variables:

| Variable | Meaning |
|----------|---------|
| `LESSON_REUSE_TASK_FILE` | path to the redacted task JSON copy (no answer key) |
| `LESSON_REUSE_HARNESS` | absolute path to `scripts/benchmarks/lesson_reuse_bench.py` (for the `--search` helper) |
| `LESSON_REUSE_PAIR` / `LESSON_REUSE_PHASE` | pair name and `A` / `B` |
| `LESSON_REUSE_WITH_LESSONS` | `1` in the with-lessons arm, `0` in the without-lessons arm |
| `LESSON_REUSE_WORKDIR` | fresh workspace directory to act in |
| `LESSON_REUSE_LESSON_FILE` | where Task A should write its generated lesson JSON |
| `LESSON_REUSE_OUTPUT_FILE` | path of the combined agent output log (written by the harness) |
| `LESSON_REUSE_SEARCH_LOG` | JSONL file for real search calls (with-lessons arm only) |
| `LESSON_REUSE_SEARCH_TOKEN` | harness token that signs log records written by the `--search` helper |

The prompt and `$LESSON_REUSE_TASK_FILE` contain only the task description and redacted setup — no
`relevant_lesson` or `expected_outcome`. A lesson file must be a JSON object with non-empty `title`,
`domain`, `problem`, `root_cause`, `solution`, and `verification` strings. For the with-lessons arm,
record real searches by calling the harness helper (it works from the fresh working directory):

```bash
python3 "$LESSON_REUSE_HARNESS" --search '<query>' --search-log "$LESSON_REUSE_SEARCH_LOG"
```

Each call is logged with `tool: "misakanet_search"`, the query, the returned hits, and a signature;
unsigned or tampered log lines are ignored. Only a signed call that returned the task's
`setup.relevant_lesson` counts as `correct_lesson_retrieved`.
Task B's `validation.command` (string run through the shell, or an argv list run directly) decides
`task_b_pass` by its exit code, and it should check artifacts in the task workspace rather than
text that merely repeats the prompt.

## Output

The shape is fixed; **the example below is an illustration, not a measurement** — no concrete agent
has produced one yet:

```json
{
  "agent": "openai",
  "timestamp": "2026-07-14T10:00:00Z",
  "pairs": [
    {
      "name": "dco",
      "task_a_pass": true,
      "task_b_pass": true,
      "lesson_retrieved": true,
      "bad_path_avoided": true,
      "lesson_generated": true,
      "ci_compliant": true,
      "score": 0.95
    }
  ],
  "total_score": 0.92,
  "delta_vs_no_lesson": 0.35
}
```

## How to participate

1. **Run the benchmark**: implement an adapter command for the contract above (or contribute one),
   run `--agent-cmd '<command>' --tasks tasks/reuse/ --compare`, and share the resulting report.
   Also useful is a [new A/B pair](https://github.com/Ikalus1988/MisakaNet/tree/main/tasks/reuse) — see
   the format below.

2. **Share your results:** Open an issue titled `[Benchmark] <agent-name> LessonReuseBench results` with:
   - Agent name and version
   - Score with lessons vs without lessons
   - Delta (difference)
   - Observations

3. **Submit new task pairs:** PR with `tasks/reuse/<name>-a.json` and `tasks/reuse/<name>-b.json`

## Adding new task pairs

1. Create `tasks/reuse/<name>-a.json` (Task A)
2. Create `tasks/reuse/<name>-b.json` (Task B)
3. Each task file needs: `name`, `pair`, `phase`, `description`, `setup`, `expected_outcome`, `validation`
4. Give Task B a machine-checkable `validation.command` (exit code decides `task_b_pass`); optional
   `avoided_bad_path_command` and `compliance_command` fill the other command-based dimensions

## Related

- [Benchmark Challenge](benchmark-challenge.md)
- [Technical Article](articles/can-agents-learn-from-failures.md)
- [Regression queries](../data/regression_queries.json)
- [Troubleshooting](troubleshooting.md)
- [Debug Pain Index](debug-pain-index.md)
- Tracking issue: [#457](https://github.com/Ikalus1988/MisakaNet/issues/457)
