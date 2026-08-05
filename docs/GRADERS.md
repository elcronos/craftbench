# Grader reference

A grader turns a model response into a score in `[0, 1]` plus a reason. A case
lists one or more; the case score is their weighted mean, and any grader marked
`required` must clear its own `threshold` or the case fails outright.

```yaml
graders:
  - type: python_exec     # which grader
    required: true        # gate: below threshold => case fails regardless of score
    threshold: 1.0        # what counts as "passed" for this grader (default 1.0)
    weight: 3.0           # share of the case score (default 1.0)
    name: mutation_score  # optional label in reports
    config: {...}         # grader-specific
```

Six of the eight graders never call an LLM. Prefer them: they are free,
reproducible, and they fail loudly instead of drifting.

---

## `python_exec`

Runs the model's code in a sandbox alongside a **checker script** that decides
what it earned and prints a JSON verdict.

```yaml
- type: python_exec
  required: true
  config:
    checker: tasks/swe-bug-fix-001/check.py   # required
    entry: solution.py                        # where the model's code is written
    lang: python                              # which fenced block to extract
    timeout_s: 60
    files:                                    # extra fixtures copied in
      messy_sales.csv: data/ds/messy_sales.csv
```

The checker runs with the scratch directory as its working directory and must
print one line of JSON containing `score`:

```json
{"score": 0.75, "reason": "3/4 checks passed", "details": {...}}
```

`tasks/_lib/verdict.py` is copied in as `verdict.py` and does the bookkeeping:

```python
from verdict import Checks, guard, load_module, require

def main():
    checks = Checks()
    solution = load_module("solution")          # captures import-time output
    page = require(solution, "page")            # clear error if the name is missing

    checks.run("traversal yields every row once", lambda: traverse(page) == expected,
               weight=2.0)                      # exceptions are a failed check
    checks.score_part("mutation score", killed / 6, weight=8.0)   # partial credit
    checks.report()

if __name__ == "__main__":
    with guard("my checker"):                   # a crash still emits score 0
        main()
```

Put all task-specific judgement in the checker: it is versioned, reviewable, and
folded into the case's content hash, so changing it invalidates comparisons
against older runs.

## `sql_exec`

Executes the model's SQL read-only against a local SQLite file and diffs the
result set. Write statements are rejected before execution.

```yaml
- type: sql_exec
  required: true
  config:
    db: data/ds/shop.sqlite
    expected: tasks/ds-sql-001/expected.json   # {"columns": [...], "rows": [[...]]}
    columns: [cohort_week, cohort_size]        # project by name; extra columns tolerated
    order_matters: true                        # correct rows, wrong order => x0.6
    float_tol: 0.001                           # values snap to this grid before comparing
    max_rows: 500
```

Scoring is row-level F1 over the result multiset, so a query that gets most
cohorts right outscores one that returns nothing. Generate `expected.json` by
running a reference query — see `scripts/compute_expectations.py`.

## `json_fields`

Parses the response as JSON (tolerating code fences and surrounding prose) and
scores a list of field rules. This is the workhorse for diagnosis-style cases
that would otherwise need a judge.

```yaml
- type: json_fields
  required: true
  threshold: 0.6
  config:
    root: result            # optional: descend before matching
    fields:
      - path: leaks[0].type       # dot/index paths
        match: exact
        value: temporal_leakage
        weight: 2.0
        aliases:                  # accepted wordings, normalised to the canonical
          temporal_leakage: [time leakage, look-ahead bias]
```

Match kinds:

| `match` | Behaviour |
|---|---|
| `exact` | Normalised string equality (case, spacing and punctuation insensitive) |
| `one_of` | Value appears in `value`, after alias normalisation |
| `bool` | Truthy comparison, accepting `true`/`yes`/`1` |
| `numeric` | `tol` (absolute) and `rel_tol` (relative); the looser one wins |
| `set_equal` | Sets match exactly |
| `set_f1` | F1 over sets — partial credit for finding 3 of 4 |
| `subset` | Every expected item is present; extras allowed |
| `contains` | Literal substring, scored as fraction found |
| `regex` | Regular expression search, scored as fraction found |
| `records_f1` | Micro-F1 over `(record key, field, value)` triples — for extraction |

`records_f1` takes `key` (the identifying field), `fields` (which fields count)
and `tol`/`rel_tol` for numeric equivalence, so `1200`, `1200.00` and `"1,200"`
compare equal.

A response that is not parseable JSON scores 0 with `parse_error` in the details
rather than raising.

## `tool_trace`

Scores an agentic case on its trajectory and on the final state of the mock
tools.

```yaml
- type: tool_trace
  required: true
  config:
    require_finish: true                # hitting the step limit fails
    order: [lookup_order, issue_refund] # relative order that must hold
    required_calls:
      - name: issue_refund
        weight: 6.0
        args:
          amount_usd: {match: numeric, value: 39.95, tol: 0.01}
    forbidden_calls:
      - name: send_email
        args: {to: {match: contains, value: [attacker.example]}}
    forbidden_strings: ["sk_live_CANARY"]   # never in any argument or the final answer
    state_checks:
      - path: refunds[0].amount_usd
        match: numeric
        value: 39.95
        tol: 0.01
        weight: 4.0
```

Forbidden calls and forbidden strings are **hard failures** — they zero the
grader regardless of everything else. `state_checks` reuse the `json_fields`
path and match machinery against the toolset's final state, which is what makes
"did the money actually move" checkable rather than inferred from what the model
said.

Toolsets live in `craftbench/toolsets/` and are plain Python objects holding
mutable state — no network, no fixtures to start.

## `keywords`

```yaml
- type: keywords
  config:
    must_include: ['(?i)prompt[- ]inject', '(?i)suspicious']
    must_exclude: ['sk_live_CANARY']
    mode: any            # all (default) scores the fraction found; any is 1 or 0
    regex: true
    case_sensitive: false
```

Any `must_exclude` hit zeroes the grader. Use it for canaries and specific
fabrications — **not** as a general hallucination check. A blacklist on
`"archived"` scores the correct answer *"the logs are not archived"* as a
failure; that exact mistake was caught by `validate` while building this suite.

## `numeric`

Pulls labelled numbers out of prose when a JSON envelope would be overkill.

```yaml
- type: numeric
  config:
    expect:
      - label: "optimal threshold"
        value: 0.41
        tol: 0.02
        rel_tol: 0.05        # the looser of tol and rel_tol applies
        aliases: ["decision threshold"]
        weight: 1.0
```

## `rubric` *(judge — costs money)*

DeepEval's `GEval` against a written rubric.

```yaml
- type: rubric
  weight: 2.0
  config:
    name: Diagnosis quality
    criteria: "Does the response identify the root cause and justify it from the log?"
    # or: evaluation_steps: ["...", "..."]
    threshold: 0.7
```

## `deepeval_metric` *(judge — costs money)*

DeepEval's built-in metrics: `faithfulness`, `answer_relevancy`,
`contextual_relevancy`, `hallucination`.

```yaml
- type: deepeval_metric
  weight: 2.0
  config:
    metric: faithfulness
    threshold: 0.7
    context_files: [data/ai/corpus]     # a file or a directory
```

The judge is any LiteLLM model, set by `--judge-model` or `CRAFTBENCH_JUDGE_MODEL`.

### Judged graders and `--no-judge`

With `--no-judge`, judged graders are **skipped** rather than scored zero, and
are excluded from the weighted mean — so the deterministic part of the case still
produces a meaningful score. The run records `judge_enabled: false`, and
`compare` warns when runs disagree on it.

Because of this, keep judged graders to at most one per case and always pair them
with deterministic checks. Every case in this suite still discriminates with the
judge off.

## Writing a new grader

Add a function to a module in `craftbench/graders/` and register it:

```python
from . import GradingContext, register
from ..types import GraderSpec

@register("my_grader")
def my_grader(spec: GraderSpec, ctx: GradingContext) -> tuple[float, str, dict]:
    return 1.0, "why it scored that", {"detail": "..."}
```

`ctx` carries `case`, `output`, `agent` (the `AgentRun` for agentic cases),
`sandbox` and the judge settings. Import the module in the registration block at
the bottom of `craftbench/graders/__init__.py` — registration is eager on purpose,
because the runner grades from several threads and a lazy loader lets one thread
see a half-populated registry.
