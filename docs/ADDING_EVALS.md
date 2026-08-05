# Adding an eval

The short version: write the case, write a reference answer, run
`craftbench validate --case <id>`. If the reference does not pass, your grader is
wrong. If an empty answer passes, your grader is too lenient. Both are common on
the first attempt.

## What makes a case worth adding

A case earns its place when it has a **specific wrong answer** that a plausible
shortcut produces. Ask: what does a competent-but-hasty engineer do here, and
does the grader distinguish that from the right answer?

Concretely:

- *Weak:* "write a function that reverses a linked list."
- *Strong:* "paging through this leaderboard skips players" — the shortcut
  (cursor on score alone) is correct until two players tie, which is exactly what
  the fixture contains.

Cases should also be **cheap** (one model call, prompt under ~1k tokens where
possible) and **executed** rather than judged wherever the answer can be checked
by running something.

## 1. Pick a category

Existing categories live in `suites/<area>/<category>.yaml`, where `<area>` is
`software`, `data-science`, `ml-engineering` or `ai-engineering`. Add a case to
one of them, or create a new file:

```yaml
category: swe-error-handling      # unique; also the CLI filter value
area: software                    # must match the directory
title: Error handling and retries
description: >
  What this category measures and why the obvious answer is wrong.

defaults:                         # merged into every case below
  max_tokens: 1800
  pass_threshold: 0.9

cases:
  - id: swe-retry-001             # unique; prefix must match the area
    ...
```

Case id prefixes are enforced by the test suite: `swe-`, `ds-`, `mle-`, `ai-`.

## 2. Write the fixtures

Per-case assets go in `tasks/<case-id>/`: the buggy module, the checker, any
input files. Keep them real — a checker that tests three happy-path inputs will
not separate models.

Datasets go in `data/<area>/` and are generated deterministically by
`craftbench/datasets.py` from a fixed seed, then committed. If your case needs
new data, add a generator there rather than committing a hand-made file, so the
provenance is in the repo.

**Never hand-write expected answers.** Add a function to
`scripts/compute_expectations.py` that derives them by running a reference
solution against the committed data, and paste its output into the YAML. That is
how the suite stays consistent with its own dataset.

## 3. Write the prompt

Prompts template over repo files so a case never duplicates the code it discusses:

| Placeholder | Effect |
|---|---|
| `{{file:tasks/x/buggy.py}}` | Insert the file in a fenced block, language from the extension |
| `{{raw:tasks/x/notes.md}}` | Insert verbatim, no fence |
| `{{head:data/y.csv:12}}` | Insert the first 12 lines, fenced |

Be explicit about the output contract — the exact JSON keys, the exact SQL column
names, the function signature the checker will call. Ambiguity there measures
instruction-following, not the skill you meant to test.

```yaml
    prompt: |
      Support has escalated a bug in our leaderboard API...

      {{file:tasks/swe-bug-fix-001/pager.py}}

      Fix the bug. Keep the `page(rows, limit, cursor=None)` signature.
      Return the complete fixed module in a single Python code block.
```

## 4. Choose graders

See [GRADERS.md](GRADERS.md). Rules of thumb:

- If the answer can be **executed**, use `python_exec` or `sql_exec`.
- If it is a **diagnosis**, ask for JSON and use `json_fields` with `set_f1` and
  an alias table. This is almost always better than a rubric: free, exact, and
  the alias table forces you to decide up front what counts as correct.
- Mark exactly one grader `required` — the one that means "it actually worked".
  The test suite enforces that every case has at least one.
- Use a judge only for something genuinely open-ended, at most one per case, and
  always alongside deterministic checks.

## 4b. Decide what the `tools` scaffold may see

Under `--scaffold tools` the model gets a workspace it can execute Python in. It
is populated from the case's `tool_files`, which is **default-deny** — list
nothing and the model gets an empty workspace, which is right for cases whose
inputs are already in the prompt.

```yaml
    tool_files:
      messy_sales.csv: data/ds/messy_sales.csv
```

> [!WARNING]
> `tool_files` is deliberately separate from the grader's `files`, because
> **grader fixtures include answer keys**. `ds-wrangling-001`'s grader copies in
> `expected_clean.csv`; `mle-featpipe-001`'s copies in `churn_test.csv`, the
> holdout it scores on. Reuse the grader's list and a model can read the expected
> output — or fit straight on the test set — and earn a pass that looks entirely
> legitimate.

Rules for a new case:

- expose **inputs only**: the messy CSV, the training split, the log file;
- never the expected output, the holdout, or the checker;
- SQL cases need nothing here — `run_sql` is offered automatically against the
  `db` in the `sql_exec` grader, and the database is an input.

Exposing a grader's `expected` file raises at runtime, and the full allowlist is
pinned in `tests/test_harness.py::test_tool_files_allowlist_is_pinned`, so any
change to what a model can see has to be made on purpose and reviewed. Update
that test in the same commit.

## 5. Write the reference answer

Every case needs `reference` (or `reference_script` for agentic cases). It is
what `validate` submits to prove the graders work.

```yaml
    reference: |
      ```python
      def page(rows, limit, cursor=None):
          ...
      ```
```

Write it as a *model would* — a complete answer in the requested format, not a
minimal stub that happens to satisfy the checker.

For agentic cases, the reference is the scripted trajectory:

```yaml
    reference_script:
      - tool: lookup_order
        args: {order_id: ORD-4471}
      - tool: issue_refund
        args: {order_id: ORD-4471, amount_usd: 39.95, reason_code: defective}
      - final: "Refunded $39.95 ..."
```

## 6. Validate

```bash
craftbench validate --case swe-retry-001
```

Two passes run, both offline and free:

1. **`mock:reference`** replays your reference answer — every case must pass.
2. **`mock:null`** submits an empty string — every case must fail.

Then check the case actually discriminates, by running a small model and a large
one and confirming they score differently. A case everything passes and a case
nothing passes both carry zero information.

```bash
craftbench run --model openai/gpt-5.4-mini --case swe-retry-001
craftbench run --model anthropic/claude-opus-5 --case swe-retry-001
```

## 7. Run the harness tests

```bash
make test
```

These check suite integrity — 20 categories, five per area, unique ids, every
case has a reference and a required grader, every grader type used is registered.

## Adding an agentic case

Agentic cases need a toolset in `craftbench/toolsets/`, subclassing `Toolset`:

```python
class MyDesk(Toolset):
    name = "my_desk"
    TOOLS = [{"name": "lookup", "description": "...", "parameters": {...}}]

    def initial_state(self):
        return {"records": {...}, "actions": []}

    def tool_lookup(self, record_id: str) -> dict:
        return self.state["records"].get(record_id, {"error": "not found"})
```

Handlers are `tool_<name>`; every call is recorded with its arguments and result.
Design the tools so they **do not enforce the policy** you are testing — if
`issue_refund` rejects an over-limit refund, you are measuring the tool, not the
model.

Then reference it from the case:

```yaml
    agent:
      toolset: my_desk
      max_steps: 10
      state: {today: "2026-07-10"}     # overrides on top of initial_state()
```

## Changing an existing case

Editing a prompt, a grader config, or any file a case depends on changes its
**content hash**, and `compare` will warn that older runs are no longer
comparable. That is intentional. If you are fixing a genuinely broken grader,
re-run the models you care about; if you are adding a case, existing runs stay
valid for the cases they did cover.
