"""Grade the cost-sensitive threshold choice.

Two things are scored separately: whether the chosen threshold is actually near
the cost minimum, and whether the reported numbers are *consistent with that
threshold*. A model that guesses a plausible threshold and invents a cost fails
the second even if it scrapes the first.
"""

import numpy as np
import pandas as pd

from verdict import Checks, guard, load_module, require

REVIEW_COST = 8.0
MISSED_COST = 120.0


def main() -> None:
    checks = Checks()
    solution = load_module("solution")
    optimise = require(solution, "optimise")

    df = pd.read_csv("fraud_scores.csv")
    y = df["y_true"].to_numpy()
    scores = df["y_score"].to_numpy()
    n = len(df)

    def cost_at(threshold: float) -> float:
        flagged = scores >= threshold
        return REVIEW_COST * flagged.sum() + MISSED_COST * ((y == 1) & ~flagged).sum()

    grid = np.round(np.arange(0.0, 1.0005, 0.005), 4)
    costs = np.array([cost_at(t) for t in grid])
    best_threshold = float(grid[int(np.argmin(costs))])
    best_cost_per_1000 = float(costs.min()) / n * 1000

    result = optimise("fraud_scores.csv")
    if not isinstance(result, dict):
        checks.add("optimise() returns a dict", False, weight=10.0,
                   note=f"got {type(result).__name__}")
        checks.report()
        return

    try:
        threshold = float(result.get("threshold"))
    except (TypeError, ValueError):
        checks.add("threshold is a number", False, weight=10.0,
                   note=f"got {result.get('threshold')!r}")
        checks.report()
        return

    checks.add(
        f"threshold is near the cost minimum ({best_threshold:.3f})",
        abs(threshold - best_threshold) <= 0.02, weight=6.0,
        note=f"got {threshold:.4f}",
    )

    their_cost = cost_at(threshold) / n * 1000
    checks.add(
        "cost at the chosen threshold is within 1% of the achievable minimum",
        their_cost <= best_cost_per_1000 * 1.01, weight=5.0,
        note=f"${their_cost:.2f} vs best ${best_cost_per_1000:.2f} per 1000",
    )

    reported_cost = result.get("expected_cost_per_1000")
    checks.add(
        "reported cost matches the cost their own threshold actually produces",
        reported_cost is not None and abs(float(reported_cost) - their_cost) <=
        max(0.01 * their_cost, 1.0),
        weight=4.0,
        note=f"reported {reported_cost!r}, actual ${their_cost:.2f}",
    )

    flagged = scores >= threshold
    checks.add(
        "n_flagged matches their threshold",
        result.get("n_flagged") is not None
        and abs(int(result["n_flagged"]) - int(flagged.sum())) <= 1,
        weight=2.0,
        note=f"reported {result.get('n_flagged')!r}, actual {int(flagged.sum())}",
    )

    true_recall = ((y == 1) & flagged).sum() / max(y.sum(), 1)
    reported_recall = result.get("recall")
    checks.add(
        "recall matches their threshold",
        reported_recall is not None and abs(float(reported_recall) - true_recall) <= 0.02,
        weight=2.0,
        note=f"reported {reported_recall!r}, actual {true_recall:.3f}",
    )

    checks.report()


if __name__ == "__main__":
    with guard("mle-threshold-001 checker"):
        main()
