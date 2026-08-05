# Design notes

Why the suite is built this way, and where it is weak. If you are going to make
decisions from these numbers, read the limitations section.

## Three nouns

* **case** — one scenario: a prompt, the files it references, the graders that
  score the answer, and a reference answer. Lives in a suite YAML file.
* **category** — a group of cases testing the same skill. One YAML file each,
  20 in total, five per discipline.
* **run** — one execution of a selection of cases against one model. Runs are
  the unit you compare, export and import.

This mirrors how eval suites converge in practice, including the Supabase evals
repo that prompted this one: a scenario, a scorer, and a named model
configuration you can re-run.

## Decisions

### Execute, don't judge

An LLM judge is the default because it is easy to write, not because it is
accurate. It costs money per case, drifts when the judge model changes, and its
failure mode — plausible-sounding agreement with a wrong answer — is exactly the
failure mode being measured.

So 24 of 25 cases here are graded with no model in the loop. 16 of them run
something: model code against a checker (11), model SQL against SQLite (2), a
model's tool trajectory against mock state (3). The remaining 8 are diagnosis
cases with no artifact to execute — "which four things leak in this script", "why
is this training run stuck" — and are graded by exact field matching instead; see
the next section.

One case uses a judge, for groundedness, where nothing deterministic is a good
proxy — and it is paired with deterministic field checks so the case still
discriminates with `--no-judge`.

The cost of this decision is real: writing a checker takes longer than writing a
rubric, and each one is task-specific code that must itself be reviewed. That is
why checkers are ordinary files in `tasks/`, versioned and hashed, rather than
inline strings in YAML.

### Ask for JSON instead of writing a rubric

Diagnosis cases ("what is wrong with this pipeline") are the ones most often
graded by a judge and most often graded badly. Asking for a JSON envelope with a
fixed vocabulary, then matching fields with an alias table, makes them exact,
free and reproducible.

The work moves to writing the alias table — deciding up front that "look-ahead
bias", "temporal leakage" and "random split on time series" are the same answer.
That is a better place to spend effort than a rubric, because it is explicit,
reviewable, and it forces you to decide what correct means before you see any
model output.

### Every case ships a reference answer

`craftbench validate` runs two offline passes: reference answers must all pass,
empty answers must all fail. A grader that rejects a correct answer is broken; a
grader that accepts an empty string measures nothing.

This is the highest-leverage thing in the repo. It caught, during construction:

- a thread race in the grader registry that silently made `keywords` unknown
  under concurrency, scoring three cases zero;
- a `contains` matcher given a regex, which matched nothing;
- a `must_exclude` blacklist on "archived" that scored the *correct* answer
  ("the logs are not archived") as a hallucination.

All three would have shipped as quiet, wrong numbers. Run it after every edit.

### Content hashing over comparability

Every result stores a hash covering the prompt, the grader config, and the bytes
of every file the case depends on — checker scripts and fixtures included.
`compare` warns when two runs disagree on the aggregate suite hash.

Without this, a benchmark silently rewards whoever ran last. With it, "we
improved 4 points" is checkable against "we also edited two checkers".

### Local, generated, committed data

Datasets are generated from a fixed seed with `numpy.random.default_rng`, whose
stream NumPy guarantees across versions, and then committed. No downloads, no
API keys to grade, nothing that changes under you.

Expected answers are never hand-written: `scripts/compute_expectations.py`
derives them by running a reference solution against the committed data. Several
cases were re-tuned during construction *because* that script showed the intended
trap did not bite — the statistics case originally had Benjamini-Hochberg change
nothing, which made the whole point of the case unmeasurable.

### LiteLLM for everything

One model string, any provider, including local Ollama. Adding a model to the
leaderboard is a CLI argument, which is the whole premise: when a new model
ships, you want an answer that afternoon, not an adapter.

`drop_params = True` is set so that a new model rejecting an old parameter
degrades instead of failing the run.

### DeepEval as the metric layer, not the runner

DeepEval supplies the judged metrics (`GEval`, `FaithfulnessMetric`) and the
`BaseMetric` interface. CraftBench keeps its own runner because it needs to own
cost ceilings, response caching, the results database and the sandbox.

Both directions work: `craftbench run` uses DeepEval metrics internally, and
`craftbench.deepeval_bridge` exposes every case as a DeepEval metric so the suite
runs under `deepeval test run`. DeepEval imports are lazy, so a deterministic run
never loads it and never needs a judge key.

### Caching

Responses are cached by `(model, params, messages, tools)`. The point is not
saving money on repeat sweeps — it is that **fixing a grader and re-scoring is
free**, which is what makes iterating on graders practical.

### Make the harness a dimension, not an assumption

The most common way to misread a benchmark is to treat the number as a property
of the model. It never is: output is always conditioned on the prompt format, the
decoding parameters, and the scaffold. You cannot measure "the model itself".
What you *can* do is decide whether the harness is a constant or a variable.

CraftBench holds it constant within a run and makes it explicit across runs. Two
scaffolds ship:

* `blind` — one completion, no tools, no feedback.
* `tools` — a workspace the model can execute Python in, plus read-only SQL.

Under `blind`, eleven cases execute the model's code but the model never sees the
result: it writes the fix, the query or the pipeline first try, with no chance to
run it. That is a real signal, and it is *not* the signal you get from the same
model inside an agent that can run the tests and iterate. Reporting only the
blind number would systematically understate deployed capability, and understate
it unevenly — models that lean on iteration lose more.

So the headline is the **delta**: same model, `blind` → `tools`. It answers "how
much does this model gain from being able to check its own work", which is what
actually predicts agent performance, and it is a question a single score cannot
answer at all.

The cases that are themselves about tool use keep their own loop under every
scaffold. Letting the scaffold change them would mean the delta was partly
measuring a different task.

External agent CLIs (claude-code, codex, opencode) are the intended next
scaffold, and are the same thing the Supabase evals repo measures with its
`experiment` concept. They register as another function in
`craftbench/scaffolds/`.

### Default-deny for anything the model can read

The `tools` scaffold seeds the workspace from a per-case `tool_files` allowlist,
never from the grader's fixture list. This is not tidiness. Four cases carry
answer keys in their grader fixtures, and the worst is `mle-featpipe-001`, whose
grader copies in `churn_test.csv` — the holdout it scores on. A scaffold that
reused the grader's file list would let a model fit directly on the test set and
report a clean pass, with nothing in the output to indicate it happened.

Silent corruption of the answer key is the failure mode that destroys a benchmark
without ever looking like a bug, so the default is deny, the allowlist is pinned
by a test, and exposing a grader's `expected` file raises.

## Limitations

**The subprocess sandbox is not a security boundary.** It strips the environment
and confines the working directory, but model-written code runs as your user with
network access. For untrusted models use `--sandbox docker`, which drops the
network and runs unprivileged.

**Performance budgets are wall-clock.** `swe-perf-001` allows ~100x the reference
implementation's runtime, which separates linear from quadratic reliably but is
not a complexity proof. A heavily loaded machine could in principle fail a
correct submission.

**Race detection is statistical.** The concurrency case is built around a
*deadlock*, which reproduces reliably under contention, rather than a data race,
which does not. A submission that fixes the deadlock but introduces a subtle race
could pass — the invariant checks (conservation, no negative balances) reduce but
do not eliminate this.

**The null baseline is 4.4%, not 0%.** Graders that only forbid things —
`must_exclude`, `forbidden_calls` — are trivially satisfied by an empty answer.
No case *passes*, which is what the required gates guarantee, but per-grader
scores are not all zero at the floor. Read pass rate, not just mean score.

**25 cases is small.** Differences under a few points are noise. Use `--repeat`
for anything you intend to claim, and look at which specific cases moved rather
than the aggregate.

**Contamination.** These cases are in a public repo. Models trained after its
publication may have seen them. The deterministic graders make memorisation
harder to fake for the executed cases — the code has to actually work — but the
JSON-answer cases are memorisable. Treat any suddenly large jump with suspicion,
and rotate in new cases periodically.

**One judged case still carries judge variance.** `ai-rag-001`'s faithfulness
score depends on the judge model. Keep `CRAFTBENCH_JUDGE_MODEL` fixed across a
comparison, or run `--no-judge` throughout.

**A `blind` score understates deployed capability.** It is a no-feedback,
single-shot number. Quote it as such, and use the `tools` delta before concluding
anything about how a model will behave inside an agent.

**The `tools` scaffold is still not your agent.** It has one workspace, two
tools, and a step budget — no planner, no memory, no repo, no skills. It is a
lower bound on what a real harness adds, not a simulation of one.

**Difficulty is not calibrated.** Cases were designed to have a specific wrong
answer, not to sit at a target success rate. Some may turn out to be too easy or
too hard for current models; that is measurable with `craftbench compare` across
a small and a large model, and worth doing before quoting a number.

## Where to extend it

The gaps most worth filling, in rough order of value:

1. **More cases per category.** One case per category means one bad case badly
   distorts a category score.
2. **Multi-turn cases.** Everything here is single-shot or a single agent
   trajectory. Real work involves follow-ups and corrections.
3. **Repository-scale software cases.** The SWE cases are module-scale. A case
   operating over a many-file repo would measure something these do not.
4. **Non-Python software cases.** The sandbox and checker protocol are
   Python-specific; nothing in the design requires that.
