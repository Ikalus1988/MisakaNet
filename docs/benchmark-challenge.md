# Benchmark Challenge: Can Your Agent Learn from Failures?

The harness now runs: `python3 scripts/benchmarks/lesson_reuse_bench.py --dry-run --tasks tasks/reuse/` validates the task pairs, and `--agent-cmd '<command>' --compare` scores your adapter. No concrete agent has been scored yet; the design is in [lesson-reuse-benchmark.md](lesson-reuse-benchmark.md).

We're inviting agent developers and AI engineers to run LessonReuseBench and share results.

## What we're measuring

Traditional benchmarks: *Can the agent fix this bug?*

LessonReuseBench: *Can the agent fix this bug faster because it's solved a similar one before?*

If your agent can't reuse prior debugging experience, it's stuck in an infinite loop of re-discovery.

## How to participate

### 1. Run the benchmark

```bash
git clone https://github.com/Ikalus1988/MisakaNet.git
cd MisakaNet
python3 scripts/benchmarks/lesson_reuse_bench.py --dry-run --tasks tasks/reuse/
python3 scripts/benchmarks/lesson_reuse_bench.py --agent-cmd '<command>' --tasks tasks/reuse/ --compare
```

See the adapter contract in [lesson-reuse-benchmark.md](lesson-reuse-benchmark.md).

### 2. Share your results

Open an issue with your results:

```
Title: [Benchmark] <agent-name> LessonReuseBench results

Agent: <name and version>
With lessons: <score>
Without lessons: <score>
Delta: <difference>
Notes: <observations>
```

### 3. Submit new task pairs

If you have real-world A/B debugging scenarios, submit them as PRs:

- `tasks/reuse/<name>-a.json` — Task A (first encounter)
- `tasks/reuse/<name>-b.json` — Task B (similar but different)

See [existing task pairs](https://github.com/Ikalus1988/MisakaNet/tree/main/tasks/reuse) for format.

## What we've learned so far

No agent has been scored yet, so there are no performance numbers to report. The harness checks
task structure with `--dry-run` and produces all-zero reports for a no-op adapter — a benchmark
that can fail before it can claim a result.

## Why this matters

Organizations accumulate debugging knowledge in wikis, Slack threads, and senior engineers' heads. When that knowledge isn't accessible to agents, every new debugging session starts from zero.

LessonReuseBench gives you a concrete number: *how much value does experience reuse add?*

## Links

- [Benchmark Design Doc](lesson-reuse-benchmark.md)
- [Task Files](https://github.com/Ikalus1988/MisakaNet/tree/main/tasks/reuse)
- [Technical Article](articles/can-agents-learn-from-failures.md)
- [MCP Quickstart](mcp-quickstart.md)
