# Open work

Known gaps, in priority order. Rationale for most of these is in
[docs/DESIGN.md](docs/DESIGN.md); this file is the actionable list.

---

## 1. The suite has never been run against a real model

**Status: blocking any claim about the numbers.**

Everything to date is verified against the offline `mock:` models. That proves
the graders accept a correct answer and reject an empty one — it does **not**
prove the cases discriminate between a strong model and a weak one. A case every
model passes and a case no model passes both carry zero information, and right
now we cannot tell which cases are which.

The demo `blind` → `tools` delta reads +0.0pp because `mock:reference` replays
the same answer under both scaffolds. That is correct plumbing, not a finding.

**Do:**

```bash
# One cheap model and one strong model over the same slice.
craftbench run --model gemini/gemini-3-pro   --area ds --area mle --max-cost 1
craftbench run --model <a weaker model>      --area ds --area mle --max-cost 1
craftbench compare <run-a> <run-b>
```

Then the scaffold delta on one model:

```bash
craftbench run --model X --scaffold blind --max-cost 3
craftbench run --model X --scaffold tools --max-cost 8
craftbench leaderboard          # "Scaffold effect" table
```

**Done when:** every case has been observed passing for at least one model and
failing for at least one other, and the blind→tools delta is a real measured
number rather than a plumbing check.

**Watch for:** failures that are *harness* problems rather than model problems —
grader errors, sandbox timeouts, `checker produced no verdict`. Those are bugs to
fix, not capability findings.

---

## 2. Difficulty is uncalibrated

Cases were designed to have a specific wrong answer, not to sit at a target
success rate. Falls out of item 1: once two models have run, any case at 0% or
100% for both is carrying no signal and should be retuned or replaced.

**Done when:** each category has at least one case that separates the models
tried.

---

## 3. Contamination baseline

The suite went public on **2026-08-05**. Models trained after that date may have
seen these cases. The executed cases are harder to fake — the code has to
actually run — but the nine JSON-answer cases are memorisable.

**Do:** record a scores snapshot for the current model generation now, so a later
jump can be compared against a pre-publication baseline. Re-check periodically
and treat any sudden large gain on the JSON cases with suspicion.

**Done when:** a baseline export exists in `results/` and is committed.

---

## 4. Phase 2 — external agent CLI scaffolds

`craftbench/scaffolds/` was built as the seam for this. Today's `tools` scaffold
is a **lower bound** on what a real harness adds: one workspace, two tools, a step
budget, no planner, no memory, no repo, no skills.

Driving `claude-code`, `codex` or `opencode` as scaffolds would measure the
products actually shipped — the same thing `elcronos/evals` does with its
`experiment` concept.

**Needs:** a per-CLI driver, a temp workspace per case, output harvesting, and
looser sandboxing (the CLI runs its own commands). Cost per run rises a lot.

**Done when:** `craftbench run --scaffold claude-code --model X` works and the
leaderboard compares it against `tools` and `blind`.

---

## 5. One case per category is thin

15 of 20 categories have a single case, so one badly-tuned case distorts a whole
category score. Second cases matter most where the single case is doing a lot of
work: `swe-performance`, `swe-concurrency`, `mle-leakage-detection`,
`ai-inference-economics`.

---

## 6. Coverage gaps

- **Multi-turn.** Everything is single-shot or one agent trajectory. Real work
  involves follow-ups and corrections.
- **Repository-scale software cases.** The SWE cases are module-scale; a case
  spanning many files would measure something these do not.
- **Non-Python.** The sandbox and checker protocol are Python-specific. Nothing
  in the design requires that.

---

## 7. Smaller items

- The empty-answer floor is 4.4%, not 0% — graders that only *forbid* things are
  trivially satisfied by an empty answer. No case passes, so the gates work, but
  per-grader scores are not all zero at the floor. Consider scoring
  forbid-only graders as `skipped` on an empty response.
- `swe-perf-001` budgets are wall-clock with ~100x headroom. Reliable for
  separating linear from quadratic, not a complexity proof.
- Race detection is statistical. `swe-concurrency-001` is built around a
  *deadlock* (reproduces reliably); a submission that fixes the deadlock but
  introduces a subtle race could still pass.
- The `numeric` grader is implemented and tested but unused by any case — either
  find a case that wants it or drop it.
