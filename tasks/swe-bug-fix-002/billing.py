"""Subscription billing dates."""

from datetime import date


def add_months(anchor: date, months: int) -> date:
    month_index = anchor.month - 1 + months
    year = anchor.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, anchor.day)


def billing_schedule(anchor: date, periods: int) -> list[date]:
    """Return the next ``periods`` billing dates after ``anchor``."""
    dates = []
    current = anchor
    for _ in range(periods):
        current = add_months(current, 1)
        dates.append(current)
    return dates
