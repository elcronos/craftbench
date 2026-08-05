"""Grade the pagination fix: full traversal must yield every row exactly once."""

import random

from verdict import Checks, guard, load_module, require

EXPECTED_ORDER = lambda rows: sorted(rows, key=lambda r: (-r.score, r.id))  # noqa: E731


def traverse(page, rows, limit, max_pages=500):
    """Page all the way through, returning the concatenated rows."""
    seen, cursor, pages = [], None, 0
    while pages < max_pages:
        window, cursor = page(rows, limit, cursor)
        pages += 1
        seen.extend(window)
        if cursor is None:
            break
    else:
        raise RuntimeError("pagination did not terminate within 500 pages")
    return seen


def main() -> None:
    checks = Checks()
    solution = load_module("solution")
    page = require(solution, "page")
    Row = require(solution, "Row")

    # Heavy ties: 40 rows across only 6 distinct scores.
    rng = random.Random(4242)
    tied = [Row(id=i, name=f"p{i}", score=rng.choice([10, 10, 10, 7, 7, 5, 5, 5, 3, 1]))
            for i in range(1, 41)]

    for limit in (1, 3, 7, 40, 100):
        expected = EXPECTED_ORDER(tied)
        checks.run(
            f"traversal with ties, limit={limit} yields every row exactly once",
            lambda limit=limit, expected=expected: traverse(page, tied, limit) == expected,
            weight=2.0,
        )

    distinct = [Row(id=i, name=f"d{i}", score=100 - i) for i in range(1, 26)]
    checks.run(
        "traversal with distinct scores is unchanged",
        lambda: traverse(page, distinct, 4) == EXPECTED_ORDER(distinct),
    )

    checks.run("empty input returns no rows and a None cursor",
               lambda: page([], 5, None) == ([], None))
    checks.run("first page respects the limit",
               lambda: len(page(tied, 6, None)[0]) == 6)
    checks.run("final page reports a None cursor",
               lambda: page(distinct, 100, None)[1] is None)

    def no_duplicates_across_pages():
        seen = traverse(page, tied, 3)
        ids = [r.id for r in seen]
        return len(ids) == len(set(ids)) == len(tied)

    checks.run("no row is skipped or repeated across page boundaries",
               no_duplicates_across_pages, weight=2.0)

    checks.report()


if __name__ == "__main__":
    with guard("swe-bug-fix-001 checker"):
        main()
