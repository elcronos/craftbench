# Results: storage, comparison, export

## Where things land

| Path | What |
|---|---|
| `results/craftbench.db` | SQLite: one row per run, one row per case result |
| `results/artifacts/<run-id>/<case-id>.md` | The raw response and per-grader reasons |
| `results/artifacts/<run-id>/<case-id>.trace.json` | Tool trajectory, for agentic cases |
| `.cache/responses/*.json` | Cached model responses, keyed by model + params + messages |

SQLite because comparing a dozen runs across four models should be a query, not
a directory walk. Override the location with `CRAFTBENCH_DB`.

## Schema

```sql
runs(run_id PK, created_at, model, judge_model, judge_enabled, temperature,
     max_tokens, repeat, selector, tags, notes, suite_hash, harness_version,
     n_cases, n_passed, score, cost_usd, duration_s, cache_hits)

results(run_id, case_id, attempt, category, area, score, passed, error,
        latency_ms, prompt_tokens, completion_tokens, cost_usd, cached,
        case_hash, case_version, output, graders, trace,
        PRIMARY KEY (run_id, case_id, attempt))
```

`graders` and `trace` are JSON. Ad-hoc analysis is a query away:

```sql
SELECT category, AVG(score) FROM results
WHERE run_id = '20260805-012856-...' GROUP BY category ORDER BY 2;
```

## Reading a run

```bash
craftbench runs                        # list runs, newest first
craftbench report                      # the latest run
craftbench report 20260805-0128 -v     # id prefixes work; -v adds per-case detail
craftbench report <id> -f html -o report.html
craftbench report <id> -f csv  -o run.csv
craftbench report <id> -f json         # the full export bundle
```

A report gives the headline, a breakdown by area and by category, and every
failure with the grader reason that produced it:

```
### Failures (3)

- **swe-concurrency-001** (0.32) — python_exec=0.32 (4 thread(s) still blocked
  after 20.0s; money is conserved under concurrency failed)
- **ds-sql-001** (0.00) — sql_exec=0.00 (row F1=0.00 (returned 8, expected 32))
```

That is usually enough to know what happened. When it is not, the artifact
directory has the raw response.

## Comparing

```bash
craftbench compare <run-a> <run-b>              # per category, with deltas
craftbench compare <a> <b> --level area
craftbench compare <a> <b> <c>                  # more than two: no delta column
```

Two-run comparisons also list case-level movement:

```
## Case-level movement

- **Newly passing** (4): `swe-perf-001`, `ds-sql-002`, ...
- **Newly failing** (1): `ai-agent-002`
```

Newly-failing cases are the ones to look at: a model that gains three cases and
loses one has a specific regression, which an aggregate score hides.

### When runs are not comparable

Every result stores a `case_hash` covering the prompt, the grader configuration
and the **bytes of every file the case depends on** — checker scripts, fixtures,
prompt includes. The run stores `suite_hash` over all selected cases. `compare`
warns when two runs disagree on the suite hash, the harness version, or whether
the judge was enabled.

Treat that warning seriously: it means part of the difference may be the eval
moving rather than the model.

## Leaderboard

```bash
craftbench leaderboard                 # best run per model
craftbench leaderboard --select latest
craftbench leaderboard --tag baseline  # only runs tagged with --tag-run baseline
craftbench leaderboard -f html -o leaderboard.html
```

Columns: overall mean score, pass rate, a column per area, case count, total
cost, and **cost per 100 cases** — which is the number that decides whether the
best model is the right model.

## Export and import

Results are meant to travel: check a bundle into a repo, attach it to a PR, hand
it to someone on another machine.

```bash
craftbench export <run-id> -o results/opus5.json
craftbench export --all -o results/everything.json
craftbench import results/opus5.json
craftbench import results/opus5.json --prefix theirs-   # avoid id collisions
```

The bundle is plain JSON — run metadata plus every case result with its
per-grader breakdown and trace:

```json
{
  "craftbench_export": 1,
  "runs": [{
    "run_id": "20260805-012856-mock-reference-0xk1",
    "model": "mock:reference",
    "suite_hash": "45b4986508779739",
    "score": 1.0,
    "results": [{"case_id": "swe-perf-001", "score": 1.0, "passed": 1,
                 "graders": [...], "output": "..."}]
  }]
}
```

Import is idempotent by `run_id`, so re-importing updates in place rather than
duplicating.

## Variance

Single runs of a stochastic model are noisy. For a claim you intend to defend:

```bash
craftbench run --model X --repeat 5
```

Attempts are stored separately (`attempt` column), and the run score is the mean
over all attempts. Temperature defaults to 0, which reduces but does not
eliminate variance — provider-side nondeterminism is real.

## Housekeeping

```bash
craftbench delete <run-id>     # drops the run and its results
make clean                     # clears cache, artifacts and the database
```
