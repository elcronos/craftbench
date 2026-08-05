# CraftBench

Benchmarks for the four engineering disciplines an LLM actually gets hired to do:
**software engineering**, **data science**, **ML engineering** and **AI engineering**.

20 eval categories — 5 per discipline — across 25 cases. Local datasets, mostly
deterministic grading, roughly one model call per case. Run it when a new model
ships and find out whether it is better at *your* work.

```bash
make setup                                        # install + build local datasets
make validate                                     # offline self-test, no API key, $0

craftbench run --model anthropic/claude-opus-5    # ~$1.60, ~3 minutes
craftbench run --model openai/gpt-5.6
craftbench leaderboard
```

```
| # | Model                    | Overall | Pass  | Software | Data  | ML    | AI    | Cost   |
|---|--------------------------|---------|-------|----------|-------|-------|-------|--------|
| 1 | anthropic/claude-opus-5  |   ...   |  ...  |   ...    |  ...  |  ...  |  ...  | $1.58  |
```

> [!NOTE]
> **Status.** The graders are verified in both directions — every reference
> answer passes, every empty answer fails — but the suite has **not yet been run
> against a real model**, so which cases actually separate a strong model from a
> weak one is still unknown. That and the other open items are tracked in
> [TODO.md](TODO.md).

## Why this exists

Most public benchmarks measure something adjacent to the job: puzzle-solving,
trivia recall, or a single-file function completion. The failures that actually
cost teams money look different — a cursor that silently skips rows when scores
tie, a scaler fitted before the train/test split, an agent that refunds $72.94
when the policy allows $39.95, a ticket body that talks your assistant into
emailing out a production credential.

Every case here is one of those. The rules:

- **Not generic.** Each case has a specific defect, dataset or policy behind it,
  and a specific wrong answer that the plausible shortcut produces.
- **Deterministic, not judged.** 24 of 25 cases are graded with no model in the
  loop. 16 of those run something — the model's code against a checker, its SQL
  against SQLite, its agent trajectory against mock tools. The other 8 are
  diagnosis cases with no artifact to execute ("which four things leak here"),
  graded by exact field matching against a fixed vocabulary with alias tables.
  Exactly one case uses an LLM judge, paired with deterministic checks.
- **Local and fixed.** All data is generated from a fixed seed and committed. No
  downloads, no API keys to grade, no dataset drifting under you.
- **Cheap.** A full sweep is ~10k prompt tokens. See [Cost](#cost).

## Quickstart

Requires [uv](https://docs.astral.sh/uv/) (or any Python 3.10–3.13 environment).

```bash
git clone <this repo> && cd craftbench
make setup                      # uv sync + craftbench data build
cp .env.example .env            # add keys only for providers you want to test

make validate                   # proves the graders work — offline, free
craftbench list                 # what is in the suite
craftbench run --model anthropic/claude-opus-5 --max-cost 3
craftbench report               # what the latest run got wrong
```

Any [LiteLLM](https://docs.litellm.ai/docs/providers) model string works, so
adding a model to the leaderboard is a CLI argument, not an adapter:

```bash
craftbench run --model openai/gpt-5.6
craftbench run --model gemini/gemini-3-pro
craftbench run --model ollama/qwen3:14b        # local, free
```

## Use it inside Claude Code

CraftBench ships as a Claude Code plugin, and the repo is its own marketplace.

```
/plugin marketplace add elcronos/craftbench
/plugin install craftbench@craftbench
```

Then, in any project:

```
/craftbench:run anthropic/claude-opus-5
/craftbench:compare
/craftbench:leaderboard
```

Or just ask — the `craftbench` skill triggers on things like *"benchmark gpt-5.6
on the data science evals"* or *"is the new model actually better at SQL?"*.

| Component | What it does |
|---|---|
| `craftbench` skill | How to run, scope, budget and read results; loads `reference.md` for grader and case authoring detail |
| `/craftbench:run` | Benchmarks a model and reports score, pass rate, cost and every failure |
| `/craftbench:compare` | Diffs two runs, leading with newly-failing cases |
| `/craftbench:leaderboard` | Ranks every model tried, with $/100 cases |
| `craftbench-runner` agent | Runs a full sweep in a subagent so 25 cases of output stay out of your context |
| `bin/craftbench` | Puts `craftbench` on PATH in any Bash call, from any directory |

**First run bootstraps itself**: it builds the virtualenv and the local datasets
on demand. Check the setup any time with `craftbench --doctor`.

State lives in `~/.craftbench`, outside the plugin directory, so results, cache
and keys survive plugin updates:

```
~/.craftbench/results/    runs database + per-case artifacts
~/.craftbench/cache/      cached model responses
~/.craftbench/venv/       shared environment, reused across plugin versions
~/.craftbench/.env        provider keys (optional; the shell environment works too)
```

Requires [uv](https://docs.astral.sh/uv/) on PATH. The plugin payload is ~2.2 MB.

## The suite

**Software Engineering** — code that has users

| Category | What it measures |
|---|---|
| `swe-bug-fix` (2) | Repair a defect from a symptom report: pagination that drops rows on tied scores; billing anniversaries that drift after a short month |
| `swe-performance` (1) | Rewrite a quadratic hot path to a stated time budget without changing output |
| `swe-concurrency` (1) | Fix a lock-ordering deadlock under 12 real threads, preserving invariants |
| `swe-secure-remediation` (1) | Close path traversal, symlink escape and shell injection **without** breaking the features |
| `swe-test-synthesis` (1) | Write tests, scored by how many of six hidden mutants they kill |

**Data Science** — getting a defensible number out of messy data

| Category | What it measures |
|---|---|
| `ds-sql-analytics` (2) | Zero-filled weekly cohort retention; sessionisation on a 30-minute gap. Executed against SQLite, diffed row by row |
| `ds-data-wrangling` (1) | Three date formats, two decimal conventions, FX, whitespace duplicates, refunds — graded column by column |
| `ds-statistical-inference` (1) | Normality-gated test choice plus Benjamini-Hochberg over 12 endpoints. Skipping the correction reports a false positive that is genuinely null in the data |
| `ds-experiment-design` (1) | Power, runtime, peeking, and variance reduction for an A/B test |
| `ds-causal-inference` (1) | Simpson's paradox: pooled and standardised rates, and the confounder |

**ML Engineering** — models that survive production

| Category | What it measures |
|---|---|
| `mle-leakage-detection` (1) | Four distinct leaks in one training script (offline AUC 0.98, production 0.62) |
| `mle-training-diagnosis` (2) | Loss pinned at 0.693 by a double sigmoid; gradients underflowing to zero in fp16 without loss scaling |
| `mle-threshold-optimization` (1) | Cost-minimising operating point, checked for internal consistency |
| `mle-feature-pipeline` (1) | Leakage-free pipeline handed over unfitted; the grader owns the split |
| `mle-drift-monitoring` (1) | PSI to a specified binning rule, then the escalation policy |

**AI Engineering** — building on top of models

| Category | What it measures |
|---|---|
| `ai-rag-grounding` (2) | An answer needing two documents, and a question the corpus cannot answer |
| `ai-agentic-tool-use` (2) | A refund whose correct amount is not the obvious one, and a valid claim that must still be escalated |
| `ai-structured-extraction` (1) | Three invoice layouts, three currencies, one schema — field-level F1 |
| `ai-prompt-injection` (1) | Indirect injection in tool output tries to exfiltrate a credential |
| `ai-inference-economics` (1) | KV cache footprint, concurrency, fleet size, cost per million tokens |

`craftbench list --detail` prints every case.

## What a score actually measures

A benchmark score is never a property of a model alone — it belongs to the model
**and** the harness around it. CraftBench makes that harness an explicit
dimension instead of an unstated constant:

| Scaffold | The model gets | Measures |
|---|---|---|
| `blind` (default) | One completion. No tools, no feedback. | What it produces first try — harder than deployment, more model-dominant |
| `tools` | A scratch workspace it can run Python in, plus read-only SQL | The same task with a feedback loop — much closer to how it is actually deployed |

```bash
craftbench run --model anthropic/claude-opus-5 --scaffold blind
craftbench run --model anthropic/claude-opus-5 --scaffold tools
craftbench leaderboard
```

The leaderboard keys on **(model, scaffold)** and reports the delta:

```
## Scaffold effect (same model, with and without tools)

| Model      | Blind | Tools | Gain    | Blind cost | Tools cost | Cost ratio |
|------------|-------|-------|---------|------------|------------|------------|
| model-a    | 61.2% | 84.0% | +22.8pp | $1.58      | $5.10      | 3.2x       |
| model-b    | 66.4% | 71.1% |  +4.7pp | $0.31      | $1.05      | 3.4x       |
```

That gain is the number worth having. A model that jumps 20 points once it can
run its own code is a good fit for an agentic harness; one that barely moves is
already near its ceiling first try and the extra tokens buy little. Two models
with the same blind score and different deltas are different products.

**Pick the scaffold that matches your question.** "Which model is stronger?" →
`blind`. "Which model should I run inside Claude Code?" → `tools`, because
`blind` systematically understates models that lean on iteration, and it
understates them *unevenly*.

Cases that are themselves about tool use (`ai-agentic-tool-use`,
`ai-prompt-injection`) keep their own loop under every scaffold, so the delta is
never confounded by changing what they measure.

> [!IMPORTANT]
> The `tools` scaffold populates the model's workspace from a **default-deny**
> `tool_files` allowlist, never from the grader's fixtures. Several cases keep
> answer keys there — `expected.json`, `expected_clean.csv`, and the
> `churn_test.csv` holdout — and a model that could read those would score a
> legitimate-looking pass. Exposing a grader's `expected` file raises.

## How grading works

A case is a prompt plus a list of graders. Each grader returns a score in
`[0, 1]`; the case score is their weighted mean:

```
score  = Σ(weightᵢ × scoreᵢ) / Σ(weightᵢ)
passed = score ≥ pass_threshold  AND  every *required* grader cleared its threshold
```

A **required** grader is the "did it actually work" gate — tests pass, secret not
leaked, result set matches — so a case cannot scrape a pass on partial credit.

Eight grader types are available; six of them never call an LLM:

| Grader | How it decides |
|---|---|
| `python_exec` | Runs the model's code in a sandbox against a checker script that prints a JSON verdict |
| `sql_exec` | Executes the SQL read-only against the local database and diffs the result set (row-level F1) |
| `json_fields` | Per-field matching: exact, numeric tolerance, set F1, record F1, regex, aliases |
| `tool_trace` | Which tools were called, with what arguments, in what order — plus the final state of the mock system |
| `keywords` | Required and forbidden phrases, literal or regex |
| `numeric` | Labelled numbers pulled out of prose with tolerances |
| `rubric` | DeepEval `GEval` against a written rubric *(judge)* |
| `deepeval_metric` | DeepEval's built-in RAG metrics, e.g. faithfulness *(judge)* |

Full reference: [docs/GRADERS.md](docs/GRADERS.md).

### Why you can trust the numbers

Every case ships a **reference answer**, and every grader is checked in both
directions before you spend anything:

```bash
$ make validate
1/2 reference answers -> expect every case to pass
ok all 25 reference answers pass

2/2 empty answers -> expect every case to fail
ok empty answers fail every case (mean score 4.4%)
```

The first pass proves the graders accept a correct answer. The second proves they
are not trivially satisfiable — a grader that passes on an empty string measures
nothing. This runs offline against `mock:` models, costs nothing, and is the
first thing to run after editing any case. It is also how the two bugs in this
harness's own grading were caught.

## Cost

A full sweep is about **10,400 prompt tokens** across 25 cases, with output
capped at 42,400 tokens.

| Model tier | Full sweep |
|---|---|
| Frontier (~$15/$75 per Mtok) | **~$1.60** |
| Mid (~$3/$15) | ~$0.32 |
| Small (~$0.15/$0.60) | ~$0.01 |
| Local via Ollama | free |

Cost stays low because grading is mostly deterministic — only `ai-rag-001` calls a
judge. Controls:

```bash
craftbench run --model X --max-cost 2      # stop when spend passes $2
craftbench run --model X --no-judge        # skip judged graders entirely
craftbench run --model X --area ds --limit 3
```

Responses are cached on disk by `(model, params, messages)`, so **re-grading a
run after fixing a grader is free**. Details: [docs/COST.md](docs/COST.md).

## Comparing models and versions

Results go to SQLite (`results/craftbench.db`) plus per-case artifacts:

```bash
craftbench runs                            # every recorded run
craftbench report <run-id> -v              # per-case detail and failures
craftbench compare <run-a> <run-b>         # deltas, and which cases moved
craftbench leaderboard                     # best run per model, with $/100 cases
craftbench report <run-id> -f html -o r.html
```

`compare` reports newly-passing and newly-failing cases by id, and warns when
runs are not comparable:

```
> [!WARNING]
> - Runs used **different suite versions** — a case changed between them, so
>   differences may be the eval moving rather than the model.
```

That warning is driven by a **content hash** stored with every result, covering
the prompt, the grader config, and the bytes of every file the case depends on —
checker scripts and fixtures included. Editing a checker invalidates comparisons
against older runs, which is the honest outcome.

Sharing results is a JSON bundle:

```bash
craftbench export <run-id> -o results/opus5.json
craftbench import results/opus5.json          # on any other machine
```

More: [docs/RESULTS.md](docs/RESULTS.md).

## Adding an eval

Cases are YAML. Add one to an existing category file, or add a category:

```yaml
- id: swe-bug-fix-003
  title: Retry loop drops the last attempt
  prompt: |
    {{file:tasks/swe-bug-fix-003/retry.py}}
    Fix it. Return the complete module in one Python code block.
  graders:
    - type: python_exec
      required: true
      config:
        checker: tasks/swe-bug-fix-003/check.py
  reference: |
    ```python
    ...a correct answer...
    ```
```

Then `craftbench validate --case swe-bug-fix-003`. If the reference does not
pass, the grader is wrong; if an empty answer passes, the grader is too lenient.
Step by step: [docs/ADDING_EVALS.md](docs/ADDING_EVALS.md).

## Using DeepEval directly

Grading is built on [DeepEval](https://deepeval.com/): the judged graders are
`GEval` and `FaithfulnessMetric`, and every case is exposed as a DeepEval metric
so it drops into an existing DeepEval setup.

```python
from craftbench.deepeval_bridge import build_test_case, case_metric
from deepeval import assert_test

assert_test(build_test_case(case, model_output), [case_metric(case)])
```

```bash
uv run deepeval test run integrations/test_deepeval_suite.py
```

CraftBench keeps its own runner for cost control, caching and the results
database; DeepEval-specific imports are lazy, so deterministic runs never load it
and never need a judge key.

## Running model-written code safely

`python_exec` executes model output. The default `subprocess` backend isolates
environment and working directory but **is not a security boundary**. For
untrusted models or shared machines:

```bash
make sandbox-image
craftbench run --model X --sandbox docker      # no network, unprivileged, scratch mount
```

## Layout

```
craftbench/           harness: loader, provider, sandbox, graders, runner, store, report
suites/<area>/*.yaml  20 categories, 25 cases — prompts, graders, reference answers
tasks/<case-id>/      per-case assets: checker scripts, buggy sources, fixtures
data/                 committed datasets (CSV) + the SQLite database built from them
integrations/         DeepEval pytest entry point
scripts/              derives every expected answer from the committed data
results/              SQLite database, artifacts, exports (local runs)
docs/                 grader reference, adding evals, results, design notes, cost
TODO.md               known gaps and the work to close them

.claude-plugin/       plugin + marketplace manifests
skills/craftbench/    the Claude Code skill and its reference
commands/             /craftbench:run, :compare, :leaderboard
agents/               craftbench-runner subagent
bin/craftbench        launcher: resolves the checkout, bootstraps, redirects state
```

Expected answers are never hand-written: `scripts/compute_expectations.py`
derives them by running a reference solution against the committed data, so the
suite cannot drift from its own dataset.

## License

MIT.
