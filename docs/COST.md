# Cost

A full sweep is **25 cases, ~10,400 prompt tokens**, with output capped at
42,400 tokens across the suite.

| Model tier | Full sweep |
|---|---|
| Frontier (~$15/$75 per Mtok) | ~$1.60 |
| Mid (~$3/$15) | ~$0.32 |
| Small (~$0.15/$0.60) | ~$0.01 |
| Local (Ollama) | free |

Reasoning models cost more than the table suggests, because reasoning tokens are
billed as output. Use `--max-cost` the first time you run one.

## Why it is cheap

**Grading is deterministic.** 24 of 25 cases are graded with no model in the
loop: 16 by executing something (code in a sandbox, SQL against SQLite, a tool
trajectory against mock state) and 8 by exact field matching. Exactly one case
calls an LLM judge. In a suite where every case is judged, grading typically
costs more than generation; here it rounds to zero.

**Prompts are lean.** The largest prompt in the suite is ~1,000 tokens. Cases
reference repo files through prompt templates rather than pasting large fixtures,
and checkers hold the fixtures instead of the prompt.

**One call per case.** Only agentic cases make several, bounded by `max_steps`
(8–12).

## The `tools` scaffold costs more

`--scaffold tools` lets the model run code before answering, so a case becomes
several calls instead of one, and each carries the growing tool transcript.
Budget roughly **3–5x the blind cost**, bounded by `--max-tool-steps` (default 6).

```bash
craftbench run --model X --scaffold tools --max-cost 8
craftbench run --model X --scaffold tools --max-tool-steps 3   # cheaper, tighter loop
```

Worth paying once per model: the blind→tools delta tells you whether that model
is worth pairing with an agentic harness at all. Not worth paying on every run —
the blind number is the cheap regression signal.

## Controls

```bash
craftbench run --model X --max-cost 2       # stop once spend passes $2
craftbench run --model X --no-judge         # skip judged graders entirely
craftbench run --model X --area ds          # one discipline
craftbench run --model X --limit 5          # first five matching cases
craftbench run --model X --difficulty medium
```

`--max-cost` is checked before each case is dispatched, so the ceiling is
approximate to within one case. The run is saved with a note recording that it
stopped early.

## Caching

Responses are cached on disk in `.cache/responses/`, keyed by a hash of model,
parameters, messages and tools. Consequences worth knowing:

- **Re-grading is free.** Fix a grader, re-run the same model, pay nothing — the
  responses come from cache and only the graders re-execute. This is the main
  reason iterating on this suite is cheap.
- Cached responses report `cost_usd = 0`, so run totals reflect money actually
  spent, not what a cold run would have cost.
- Agentic cases cache per step, so a replayed trajectory is deterministic.
- Use `--no-cache` when measuring genuine run-to-run variance, and `make clean`
  to drop the cache entirely.

## Judge cost

Only `ai-rag-001` uses a judge (DeepEval's `FaithfulnessMetric`). Keep the judge
cheap and fixed across the models you compare:

```bash
export CRAFTBENCH_JUDGE_MODEL=openai/gpt-5.4-mini
craftbench run --model anthropic/claude-opus-5 --judge-model openai/gpt-5.4-mini
```

Changing judges mid-comparison invalidates the comparison as surely as changing a
case. Judge spend is attributed to the run's `cost_usd`, so it shows up in the
leaderboard's cost column rather than hiding.

With `--no-judge`, judged graders are skipped and excluded from the weighted
mean — the remaining deterministic graders still produce a meaningful score, and
the run records `judge_enabled: false` so comparisons can warn.

## Free ways to work on the suite

Everything except generation runs offline:

```bash
make validate                                # reference + null passes, $0
craftbench run --model mock:reference        # replays reference answers
craftbench run --model mock:null             # empty answers; the discrimination floor
craftbench run --model ollama/qwen3:14b      # a real model, locally, free
make test                                    # harness unit tests
```

Use `mock:` models when developing graders and a local Ollama model when you want
real, imperfect output to test a grader's tolerance against.

## Cost per unit of information

The leaderboard reports **$/100 cases**, which is the comparison that matters
when a model is 4% better and 10x the price. A model that scores 78% at $0.30 and
one that scores 82% at $1.60 are different products, and the aggregate score
alone will not tell you which one to ship.
