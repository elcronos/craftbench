---
description: Benchmark a model on the CraftBench engineering suite and report the results
argument-hint: <model> [--scaffold blind|tools] [--area swe|ds|mle|ai] [--max-cost N]
---

Benchmark a model with CraftBench. Arguments: `$ARGUMENTS`

The first argument is the model (any LiteLLM string, e.g.
`anthropic/claude-opus-5`, `openai/gpt-5.6`, `ollama/qwen3:14b`). Anything else
is passed through to `craftbench run`.

Steps:

1. Run `craftbench --doctor`. If the provider key for the requested model is
   missing, stop and tell the user which key to set and where
   (`~/.craftbench/.env`). Do not substitute a different model.

2. Start the run in the background — a full sweep takes 3–6 minutes:

   ```
   craftbench run --model <model> --max-cost 3 <extra flags>
   ```

   Add `--max-cost 3` unless the user already specified a budget or the model is
   `mock:*` / `ollama/*` (both free). If no scope flags were given, run the full
   suite.

   On `--scaffold`: default is `blind` (one shot, no tools). If the user's
   question is about running the model inside an agent or Claude Code, `blind`
   answers the wrong question — offer `--scaffold tools`, and note it costs
   roughly 3–5x, so raise `--max-cost` with it. If they want the comparison, run
   both and report the delta from `craftbench leaderboard`.

3. When it finishes, report:
   - overall score **and** pass rate (`N/25`), plus actual cost;
   - the per-area table;
   - every failed case with the grader's reason, grouped by area.

4. Add a short read of what the failures have in common — a model failing both
   SQL cases is a different finding from one failing scattered cases. If a
   failure looks like a harness problem (grader error, sandbox timeout, no
   verdict) rather than a model problem, say so explicitly.

Quote only numbers the tool printed. Do not estimate scores for cases that did
not run, and if the run stopped early on `--max-cost`, say which cases were
skipped.
