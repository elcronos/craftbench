"""Expose CraftBench cases as DeepEval metrics and test cases.

CraftBench runs its own loop by default because it needs to own cost control,
caching and the results database. But every case is also a perfectly ordinary
DeepEval metric, which matters if you already have DeepEval in CI or want
`deepeval test run` / Confident AI dashboards:

    from craftbench.deepeval_bridge import case_metric, build_test_case

    metric = case_metric(case)
    assert_test(build_test_case(case, model_output), [metric])

See ``integrations/test_deepeval_suite.py`` for a runnable pytest example.
"""

from __future__ import annotations

from typing import Any

from .agent import AgentRun
from .graders import GradingContext, grade_case
from .types import Case


def _base_metric_cls():
    from deepeval.metrics import BaseMetric

    return BaseMetric


def case_metric(
    case: Case,
    *,
    judge_model: str | None = None,
    judge_enabled: bool = True,
    sandbox: str = "subprocess",
    threshold: float | None = None,
):
    """Wrap one CraftBench case's graders as a single DeepEval metric."""
    BaseMetric = _base_metric_cls()

    class CraftBenchCaseMetric(BaseMetric):
        def __init__(self) -> None:
            self.case = case
            self.threshold = threshold if threshold is not None else case.pass_threshold
            self.judge_model = judge_model
            self.judge_enabled = judge_enabled
            self.sandbox = sandbox
            self.score = 0.0
            self.success = False
            self.reason = ""
            self.error: str | None = None
            self.evaluation_cost = 0.0
            self.async_mode = False
            self.strict_mode = False
            self.verbose_mode = False
            self.include_reason = True

        def measure(self, test_case, *args, **kwargs) -> float:
            agent_run = None
            tools_called = getattr(test_case, "tools_called", None)
            if tools_called:
                agent_run = AgentRun(
                    final_text=test_case.actual_output or "",
                    calls=[
                        {"name": getattr(t, "name", str(t)),
                         "arguments": getattr(t, "input_parameters", {}) or {},
                         "result": getattr(t, "output", None)}
                        for t in tools_called
                    ],
                )
            ctx = GradingContext(
                case=self.case,
                output=test_case.actual_output or "",
                agent=agent_run,
                judge_model=self.judge_model,
                judge_enabled=self.judge_enabled,
                sandbox=self.sandbox,
            )
            score, passed, graders = grade_case(self.case, ctx)
            self.score = score
            self.success = passed
            self.evaluation_cost = ctx.judge_cost_usd
            self.reason = " | ".join(
                f"{g.name}={g.score:.2f} ({g.reason[:120]})" for g in graders
            )
            return self.score

        async def a_measure(self, test_case, *args, **kwargs) -> float:
            return self.measure(test_case, *args, **kwargs)

        def is_successful(self) -> bool:
            return False if self.error else self.success

        @property
        def __name__(self) -> str:  # shown in DeepEval's output
            return f"CraftBench[{self.case.id}]"

    return CraftBenchCaseMetric()


def build_test_case(case: Case, actual_output: str, **kwargs: Any):
    """An ``LLMTestCase`` carrying the case prompt and the model's answer."""
    from deepeval.test_case import LLMTestCase

    return LLMTestCase(
        input=case.prompt,
        actual_output=actual_output,
        expected_output=case.reference,
        additional_metadata={
            "case_id": case.id,
            "category": case.category,
            "area": case.area,
            "content_hash": case.content_hash,
        },
        **kwargs,
    )


def build_dataset(cases: list[Case], outputs: dict[str, str]):
    """An ``EvaluationDataset`` of the cases you already have answers for."""
    from deepeval.dataset import EvaluationDataset

    return EvaluationDataset(
        test_cases=[build_test_case(c, outputs.get(c.id, "")) for c in cases]
    )
