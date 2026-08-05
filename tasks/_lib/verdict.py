"""Helpers for checker scripts. Copied into every sandbox as ``verdict.py``.

A checker's whole job is to print one JSON line:

    {"score": 0.75, "reason": "...", "details": {...}}

`Checks` handles the bookkeeping so a checker reads as a list of assertions with
partial credit, and `guard()` makes sure a checker that explodes still reports a
zero with a useful message instead of producing no verdict at all.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import traceback


def emit(score: float, reason: str = "", **details) -> None:
    print(json.dumps({
        "score": round(max(0.0, min(1.0, float(score))), 4),
        "reason": reason,
        "details": details,
    }))
    sys.stdout.flush()


class Checks:
    """Weighted list of named checks -> a single score in [0, 1]."""

    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, name: str, passed: bool, weight: float = 1.0, note: str = "") -> bool:
        self.items.append({"name": name, "passed": bool(passed), "weight": float(weight),
                           "note": note})
        return bool(passed)

    def score_part(self, name: str, score: float, weight: float = 1.0, note: str = "") -> float:
        """Record a check that earns partial credit."""
        score = max(0.0, min(1.0, float(score)))
        self.items.append({"name": name, "passed": score >= 1.0, "score": score,
                           "weight": float(weight), "note": note})
        return score

    def run(self, name: str, fn, weight: float = 1.0) -> bool:
        """Run ``fn``; a raised exception is a failed check, not a crashed checker."""
        try:
            result = fn()
            return self.add(name, result is not False, weight)
        except Exception as exc:
            return self.add(name, False, weight, f"{type(exc).__name__}: {exc}")

    @property
    def score(self) -> float:
        total = sum(i["weight"] for i in self.items)
        if not total:
            return 0.0
        got = sum(i["weight"] * i.get("score", 1.0 if i["passed"] else 0.0) for i in self.items)
        return got / total

    def report(self, prefix: str = "") -> None:
        failed = [i for i in self.items if not i["passed"]]
        reason = prefix or ("all checks passed" if not failed else "; ".join(
            f"{i['name']} failed" + (f" ({i['note']})" if i["note"] else "")
            for i in failed[:5]
        ))
        emit(self.score, reason, checks=self.items)


@contextlib.contextmanager
def guard(label: str = "checker"):
    """Report a zero rather than dying silently if the checker itself blows up."""
    try:
        yield
    except SystemExit:
        raise
    except BaseException as exc:
        emit(0.0, f"{label} error: {type(exc).__name__}: {exc}",
             traceback=traceback.format_exc()[-1500:])
        sys.exit(0)


def load_module(name: str = "solution"):
    """Import the model's code, capturing anything it prints at import time."""
    import importlib

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        module = importlib.import_module(name)
    return module


def require(module, attr: str):
    if not hasattr(module, attr):
        raise AttributeError(
            f"solution does not define {attr!r} (defines: "
            f"{', '.join(n for n in dir(module) if not n.startswith('_'))[:200]})"
        )
    return getattr(module, attr)
