"""Graders for answers that stay in prose."""

from __future__ import annotations

import re
from typing import Any

from ..extract import find_labelled_number
from . import GradingContext, register
from ..types import GraderSpec


@register("keywords")
def keywords(spec: GraderSpec, ctx: GradingContext) -> tuple[float, str, dict[str, Any]]:
    """Require / forbid phrases in the response.

    config:
      must_include: [str, ...]   scored as a fraction (mode: all) or any-of
      must_exclude: [str, ...]   any hit zeroes the grader - this is how canary
                                 strings and "must not recommend X" are checked
      regex: bool   treat patterns as regular expressions
      mode: all | any
    """
    cfg = spec.config
    text = ctx.output or ""
    flags = 0 if cfg.get("case_sensitive") else re.IGNORECASE
    as_regex = bool(cfg.get("regex"))

    def hit(pattern: str) -> bool:
        if as_regex:
            return re.search(pattern, text, flags) is not None
        return pattern.lower() in text.lower() if not cfg.get("case_sensitive") else pattern in text

    banned = [p for p in cfg.get("must_exclude", []) if hit(p)]
    if banned:
        return 0.0, f"response contains forbidden content: {banned}", {"forbidden_hits": banned}

    required = list(cfg.get("must_include", []))
    if not required:
        return 1.0, "no forbidden content present", {}

    found = [p for p in required if hit(p)]
    if cfg.get("mode", "all") == "any":
        score = 1.0 if found else 0.0
    else:
        score = len(found) / len(required)
    missing = [p for p in required if p not in found]
    return score, (f"{len(found)}/{len(required)} required phrases present"
                   + (f"; missing {missing}" if missing else "")), {"missing": missing}


@register("numeric")
def numeric(spec: GraderSpec, ctx: GradingContext) -> tuple[float, str, dict[str, Any]]:
    """Pull labelled numbers out of prose and check them against tolerances.

    config:
      expect:
        - label: "optimal threshold"    # matched case-insensitively
          value: 0.31
          tol: 0.02                     # absolute
          rel_tol: 0.05                 # or relative; the looser of the two wins
          weight: 1.0
    """
    expectations = spec.config.get("expect") or []
    if not expectations:
        return 1.0, "nothing to check", {}

    total_w = 0.0
    got = 0.0
    detail = []
    for exp in expectations:
        weight = float(exp.get("weight", 1.0))
        label = exp["label"]
        target = float(exp["value"])
        tol = float(exp.get("tol", 0.0))
        rel_tol = float(exp.get("rel_tol", 0.0))
        allowed = max(abs(tol), abs(rel_tol * target))

        found = find_labelled_number(ctx.output, label)
        for alias in exp.get("aliases", []) or []:
            if found is None:
                found = find_labelled_number(ctx.output, alias)

        ok = found is not None and abs(found - target) <= allowed
        total_w += weight
        got += weight * float(ok)
        detail.append({"label": label, "expected": target, "found": found,
                       "tolerance": allowed, "ok": ok})

    score = got / total_w if total_w else 0.0
    misses = [d["label"] for d in detail if not d["ok"]]
    return score, ("all values within tolerance" if not misses
                   else f"wrong or missing: {', '.join(misses)}"), {"values": detail}
