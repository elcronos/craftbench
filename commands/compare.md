---
description: Compare two CraftBench runs and explain what actually changed
argument-hint: [run-a] [run-b]  (defaults to the two most recent runs)
---

Compare CraftBench runs. Arguments: `$ARGUMENTS`

1. Resolve the runs. If two run ids were given, use them. If none were, take the
   two most recent from `craftbench runs`. If the user named models rather than
   run ids, find each model's latest run in that listing — and if a named model
   has no run yet, say so instead of comparing something else.

2. ```
   craftbench compare <run-a> <run-b>
   ```

3. Report in this order:
   - **newly failing cases first** — these are the regressions, and an aggregate
     score hides them;
   - newly passing cases;
   - the per-category table, with the largest movements called out;
   - cost difference, and cost per point of score if the user is choosing what
     to ship.

4. Surface any warning the tool prints about differing suite versions, harness
   versions or judge settings. A suite-hash mismatch means a case changed between
   the runs, so part of the difference may be the eval moving rather than the
   model — do not paper over it.

5. Read the raw responses in `~/.craftbench/results/artifacts/<run-id>/` for any
   regression the reason line does not explain, before offering a theory about
   why the model got worse.

With 25 cases, differences of one or two cases are within noise. Say that rather
than narrating a story about a small delta.
