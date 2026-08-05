"""Grade the span rewrite: identical output, and fast enough to rule out O(n^2).

The budgets are ~100x the reference implementation's runtime, so they separate
linear from quadratic without being sensitive to how loaded the machine is.
"""

import random
import time

from verdict import Checks, guard, load_module, require


def reference(prices):
    spans, stack = [], []
    for i, price in enumerate(prices):
        while stack and prices[stack[-1]] <= price:
            stack.pop()
        spans.append(i - stack[-1] if stack else i + 1)
        stack.append(i)
    return spans


def main() -> None:
    checks = Checks()
    solution = load_module("solution")
    stock_spans = require(solution, "stock_spans")

    edge_cases = [
        [], [5], [1, 2, 3, 4, 5], [5, 4, 3, 2, 1], [3, 3, 3, 3],
        [10, 4, 5, 90, 120, 80], [2, 1, 2, 1, 2], [-3, -1, -7, -1, 0],
    ]
    for case in edge_cases:
        checks.run(
            f"matches reference on {case[:6]}{'...' if len(case) > 6 else ''}",
            lambda case=case: stock_spans(list(case)) == reference(case),
        )

    rng = random.Random(99)
    randomised = [
        [rng.randint(0, 30) for _ in range(rng.randint(1, 200))] for _ in range(40)
    ]
    checks.run(
        "matches reference on 40 randomised inputs (heavy ties)",
        lambda: all(stock_spans(list(p)) == reference(p) for p in randomised),
        weight=3.0,
    )

    for n, budget in ((6_000, 0.6), (12_000, 1.2)):
        worst_case = list(range(n))  # strictly increasing: the quadratic worst case
        started = time.perf_counter()
        result = stock_spans(worst_case)
        elapsed = time.perf_counter() - started
        checks.add(
            f"n={n} worst case finishes in {budget}s (took {elapsed:.3f}s)",
            elapsed <= budget and result == reference(worst_case),
            weight=4.0,
            note=f"{elapsed:.3f}s vs budget {budget}s",
        )

    checks.run("does not mutate the caller's list",
               lambda: (lambda p: (stock_spans(p), p == [4, 2, 9, 1])[1])([4, 2, 9, 1]))

    checks.report()


if __name__ == "__main__":
    with guard("swe-perf-001 checker"):
        main()
