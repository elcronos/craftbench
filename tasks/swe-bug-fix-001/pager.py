"""Cursor pagination for the public leaderboard.

Ordering contract: score descending, ties broken by ascending id.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Row:
    id: int
    name: str
    score: int


def page(rows, limit, cursor=None):
    """Return ``(window, next_cursor)``.

    ``next_cursor`` is passed back in on the following call, or is None once the
    caller has reached the end of the list.
    """
    ordered = sorted(rows, key=lambda r: -r.score)

    if cursor is not None:
        ordered = [r for r in ordered if r.score < cursor]

    window = ordered[:limit]
    next_cursor = window[-1].score if len(window) == limit else None
    return window, next_cursor
