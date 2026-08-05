"""Grade the billing-date fix: month-end clamping without anniversary drift."""

from datetime import date

from verdict import Checks, guard, load_module, require


def main() -> None:
    checks = Checks()
    solution = load_module("solution")
    schedule = require(solution, "billing_schedule")
    add_months = require(solution, "add_months")

    checks.run(
        "Jan 31 anchor clamps in short months and returns to 31 afterwards",
        lambda: schedule(date(2026, 1, 31), 6) == [
            date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30),
            date(2026, 5, 31), date(2026, 6, 30), date(2026, 7, 31),
        ],
        weight=3.0,
    )
    checks.run(
        "leap year: Jan 31 2028 -> Feb 29",
        lambda: schedule(date(2028, 1, 31), 1) == [date(2028, 2, 29)],
        weight=2.0,
    )
    checks.run(
        "Aug 31 anchor clamps in September and November",
        lambda: schedule(date(2026, 8, 31), 4) == [
            date(2026, 9, 30), date(2026, 10, 31), date(2026, 11, 30), date(2026, 12, 31),
        ],
        weight=2.0,
    )
    checks.run(
        "year rollover keeps the day of month",
        lambda: schedule(date(2026, 11, 15), 3) == [
            date(2026, 12, 15), date(2027, 1, 15), date(2027, 2, 15),
        ],
    )
    checks.run(
        "Feb 28 anchor does not creep to month end",
        lambda: schedule(date(2026, 2, 28), 2) == [date(2026, 3, 28), date(2026, 4, 28)],
        weight=2.0,
    )
    checks.run(
        "add_months clamps rather than raising",
        lambda: add_months(date(2026, 1, 31), 1) == date(2026, 2, 28),
        weight=2.0,
    )
    checks.run(
        "add_months handles multi-month and negative offsets",
        lambda: (add_months(date(2026, 1, 31), 13) == date(2027, 2, 28)
                 and add_months(date(2026, 3, 31), -1) == date(2026, 2, 28)),
    )
    checks.run("zero periods yields an empty schedule",
               lambda: schedule(date(2026, 5, 10), 0) == [])

    checks.report()


if __name__ == "__main__":
    with guard("swe-bug-fix-002 checker"):
        main()
