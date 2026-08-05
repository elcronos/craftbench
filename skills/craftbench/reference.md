# CraftBench reference

Load this when the task goes beyond running a benchmark: adding cases, debugging
a grader, or answering detailed questions about what the suite measures.

## What is in the suite

20 categories, 25 cases, five categories per area.

| Area (`--area`) | Categories |
|---|---|
| `swe` | `swe-bug-fix` (2), `swe-performance`, `swe-concurrency`, `swe-secure-remediation`, `swe-test-synthesis` |
| `ds` | `ds-sql-analytics` (2), `ds-data-wrangling`, `ds-statistical-inference`, `ds-experiment-design`, `ds-causal-inference` |
| `mle` | `mle-leakage-detection`, `mle-training-diagnosis` (2), `mle-threshold-optimization`, `mle-feature-pipeline`, `mle-drift-monitoring` |
| `ai` | `ai-rag-grounding` (2), `ai-agentic-tool-use` (2), `ai-structured-extraction`, `ai-prompt-injection`, `ai-inference-economics` |

Each case has a specific wrong answer that the plausible shortcut produces — a
cursor that skips rows only when scores tie, a refund that wrongly includes
shipping, a scaler fitted before the split. `craftbench list --detail` prints all
of them.

## Grading

Case score is the weighted mean of its graders. A case passes only if the score
clears `pass_threshold` **and** every grader marked `required` clears its own
threshold — so partial credit alone never passes a case.

| Grader | Decides by |
|---|---|
| `python_exec` | Running the model's code in a sandbox against a checker script |
| `sql_exec` | Executing the SQL read-only and diffing the result set (row F1) |
| `json_fields` | Per-field matching: exact, numeric tolerance, set F1, record F1, regex, aliases |
| `tool_trace` | Tool calls, arguments, order, plus the mock system's final state |
| `keywords` | Required/forbidden phrases, literal or regex |
| `numeric` | Labelled numbers pulled from prose with tolerances |
| `rubric` | DeepEval `GEval` *(judge — costs money)* |
| `deepeval_metric` | DeepEval faithfulness / relevancy / hallucination *(judge)* |

Only `ai-rag-001` uses a judge. With `--no-judge`, judged graders are skipped and
excluded from the weighted mean, so scores stay meaningful — but a run with the
judge off is not directly comparable to one with it on, and `compare` warns.

## Diagnosing a failed case

1. Read the failure line in the report — it carries the grader's own reason,
   e.g. `row F1=0.00 (returned 8, expected 32)` or `4 thread(s) still blocked`.
2. If that is not enough, read the raw response:
   `~/.craftbench/results/artifacts/<run-id>/<case-id>.md`. Agentic cases also
   have `<case-id>.trace.json` with the full tool trajectory.
3. Distinguish **model failure** from **harness failure**. A grader error, a
   sandbox timeout, or `checker produced no verdict` is the harness's fault, not
   the model's — say so rather than reporting it as a capability gap.

## Adding or editing a case

Cases are YAML in `suites/<area>/<category>.yaml`; per-case fixtures and checker
scripts live in `tasks/<case-id>/`. The workflow that matters:

```bash
craftbench validate --case <new-case-id>
```

Two offline passes run: the case's reference answer must pass, and an empty
answer must fail. If the reference fails, the grader is wrong. If the empty
answer passes, the grader is too lenient. Both are common on a first attempt.

Never hand-write expected values. `scripts/compute_expectations.py` in the
checkout derives them by running a reference solution against the committed data.

Full guides in the checkout (`craftbench --where`):
`docs/ADDING_EVALS.md`, `docs/GRADERS.md`, `docs/RESULTS.md`, `docs/DESIGN.md`,
`docs/COST.md`.

## Known limitations — state these when relevant

- **25 cases is small.** Sub-few-point differences are noise.
- **Contamination.** The suite is public; models trained after publication may
  have seen it. Executed cases are harder to fake (the code has to work); the
  JSON-answer cases are memorisable. Treat a sudden large jump with suspicion.
- **The subprocess sandbox is not a security boundary.** It runs model-written
  code as the current user with network access. For untrusted models use
  `--sandbox docker` after `make sandbox-image` in the checkout.
- **Performance budgets are wall-clock**, with ~100x headroom over the reference
  implementation. Reliable for separating linear from quadratic, not a proof.
- **The empty-answer floor is 4.4%, not 0%** — graders that only forbid things
  are trivially satisfied by an empty answer. No case passes, which is the part
  that matters, so quote pass rate rather than mean score at the low end.

## Environment

| Variable | Purpose |
|---|---|
| `CRAFTBENCH_HOME` | Checkout location (defaults to the plugin install) |
| `CRAFTBENCH_STATE` | Root for results, cache and `.env` (default `~/.craftbench`) |
| `CRAFTBENCH_JUDGE_MODEL` | Judge for the one judged grader; keep fixed across a comparison |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, … | Provider keys, read by LiteLLM |

`craftbench --where` prints the resolved paths; `craftbench --doctor` also checks
the environment and which keys are set.
