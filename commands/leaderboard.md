---
description: Show the CraftBench leaderboard across every model benchmarked so far
argument-hint: [--select best|latest] [--tag <label>]
---

Show the CraftBench leaderboard. Arguments: `$ARGUMENTS`

```
craftbench leaderboard $ARGUMENTS
```

Then present it with a recommendation rather than just the table:

- Name the strongest model overall, and the strongest **per area** — they are
  often different, and a team that mostly writes SQL should care about the data
  science column, not the mean.
- Use the `$/100 cases` column. When a model is a few points better and several
  times the price, put that trade-off in front of the user explicitly.
- Flag any model whose lead is within a few points of another: with 25 cases
  that is noise, not a ranking. Suggest `--repeat 3` before treating it as real.
- If the table is empty or has one row, say so and offer to benchmark a couple of
  models (`/craftbench:run <model>`).

If the tool warns that runs used different suite versions, repeat the warning —
those rows are not comparable and the older ones need re-running.
