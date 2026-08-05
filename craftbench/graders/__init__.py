"""Grader registry and case scoring.

A grader turns a model response into a score in [0, 1] plus a human-readable
reason. Most of them never call an LLM: code runs in a sandbox, SQL runs against
the local database, JSON answers are matched field by field. That is what keeps a
full sweep of the suite down to roughly one model call per case.

Scoring a case:

    score  = sum(weight_i * score_i) / sum(weight_i)   over non-skipped graders
    passed = score >= case.pass_threshold  AND  every *required* grader cleared
             its own threshold

A required grader is the "did it actually work" gate - tests pass, secret not
leaked - so a case cannot scrape a pass on partial credit alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..agent import AgentRun
from ..types import Case, GraderResult, GraderSpec


@dataclass
class GradingContext:
    case: Case
    output: str
    agent: AgentRun | None = None
    judge_model: str | None = None
    judge_enabled: bool = True
    sandbox: str = "subprocess"
    docker_image: str = "craftbench-sandbox:latest"
    #: Judge calls are billed to the run too; graders add to this.
    judge_cost_usd: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)


#: A grader returns (score, reason, details).
GraderFn = Callable[[GraderSpec, GradingContext], tuple[float, str, dict[str, Any]]]

_REGISTRY: dict[str, GraderFn] = {}


def register(name: str) -> Callable[[GraderFn], GraderFn]:
    def deco(fn: GraderFn) -> GraderFn:
        _REGISTRY[name] = fn
        return fn

    return deco


def available() -> list[str]:
    return sorted(_REGISTRY)


def run_grader(spec: GraderSpec, ctx: GradingContext) -> GraderResult:
    if spec.uses_judge and not ctx.judge_enabled:
        return GraderResult(
            name=spec.label, type=spec.type, score=0.0, passed=False,
            weight=spec.weight, required=spec.required, skipped=True,
            reason="skipped: judge disabled (--no-judge)",
        )

    fn = _REGISTRY.get(spec.type)
    if fn is None:
        return GraderResult(
            name=spec.label, type=spec.type, score=0.0, passed=False,
            weight=spec.weight, required=spec.required,
            reason=f"unknown grader type {spec.type!r}; known: {', '.join(available())}",
        )

    try:
        score, reason, details = fn(spec, ctx)
    except Exception as exc:  # a broken grader must not take the whole run down
        return GraderResult(
            name=spec.label, type=spec.type, score=0.0, passed=False,
            weight=spec.weight, required=spec.required,
            reason=f"grader error: {type(exc).__name__}: {exc}",
        )

    score = max(0.0, min(1.0, float(score)))
    return GraderResult(
        name=spec.label,
        type=spec.type,
        score=score,
        passed=score >= spec.threshold,
        weight=spec.weight,
        required=spec.required,
        reason=reason,
        details=details or {},
    )


def grade_case(case: Case, ctx: GradingContext) -> tuple[float, bool, list[GraderResult]]:
    results = [run_grader(spec, ctx) for spec in case.graders]
    scored = [r for r in results if not r.skipped]
    total_weight = sum(r.weight for r in scored)
    score = sum(r.score * r.weight for r in scored) / total_weight if total_weight else 0.0
    required_ok = all(r.passed for r in scored if r.required)
    passed = required_ok and score >= case.pass_threshold
    return score, passed, results


# Registration happens at import time, not on first use: the runner grades cases
# from several threads at once, and a lazy loader guarded by "is the registry
# non-empty" lets one thread observe a half-populated registry. These modules are
# cheap to import - the DeepEval-backed ones defer their heavy imports into the
# grader functions themselves.
from . import agentic, code, judge, sql, structured, text  # noqa: E402,F401
