"""The two graders that actually cost money, both backed by DeepEval.

Everything DeepEval-specific lives here and is imported lazily, so a run that
uses only deterministic graders never pays the import cost and never needs a
judge key. Judged graders are always paired with a deterministic grader on the
same case, which is why `--no-judge` still produces a meaningful score.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from ..paths import resolve
from . import GradingContext, register
from ..types import GraderSpec

DEFAULT_JUDGE = os.environ.get("CRAFTBENCH_JUDGE_MODEL", "openai/gpt-5.4-mini")


@lru_cache(maxsize=8)
def get_judge(model: str):
    """A DeepEval-compatible judge backed by LiteLLM, so any provider can judge."""
    from deepeval.models.base_model import DeepEvalBaseLLM

    from ..provider import _litellm

    class LiteLLMJudge(DeepEvalBaseLLM):
        def __init__(self, model_name: str):
            self.model_name = model_name
            self.cost_usd = 0.0
            super().__init__(model_name)

        def load_model(self):
            return self.model_name

        def get_model_name(self) -> str:
            return self.model_name

        def _call(self, prompt: str, schema=None) -> str:
            litellm = _litellm()
            kwargs: dict[str, Any] = {
                "model": self.model_name,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.0,
            }
            if schema is not None:
                kwargs["response_format"] = schema
            try:
                resp = litellm.completion(**kwargs)
            except Exception:
                kwargs.pop("response_format", None)
                if schema is not None:
                    kwargs["messages"][0]["content"] += (
                        "\n\nRespond with JSON matching this schema:\n"
                        + str(getattr(schema, "model_json_schema", lambda: schema)())
                    )
                resp = litellm.completion(**kwargs)
            try:
                self.cost_usd += float(litellm.completion_cost(completion_response=resp) or 0.0)
            except Exception:
                pass
            return resp.choices[0].message.content or ""

        def generate(self, prompt: str, schema=None):
            text = self._call(prompt, schema)
            if schema is None:
                return text
            from ..extract import extract_json

            return schema.model_validate(extract_json(text))

        async def a_generate(self, prompt: str, schema=None):
            return self.generate(prompt, schema)

    return LiteLLMJudge(model)


def _context_from_config(cfg: dict[str, Any]) -> list[str]:
    chunks = list(cfg.get("context") or [])
    for rel in cfg.get("context_files") or []:
        path = resolve(rel)
        if path.is_dir():
            chunks += [p.read_text(encoding="utf-8") for p in sorted(path.glob("*"))
                       if p.is_file()]
        elif path.exists():
            chunks.append(path.read_text(encoding="utf-8"))
    return chunks


@register("rubric")
def rubric(spec: GraderSpec, ctx: GradingContext) -> tuple[float, str, dict[str, Any]]:
    """DeepEval's GEval against a written rubric.

    config:
      name: "Diagnosis quality"
      criteria: "..."                  # or evaluation_steps: [...]
      threshold: 0.7
    """
    from deepeval.metrics import GEval
    from deepeval.test_case import LLMTestCase, LLMTestCaseParams

    cfg = spec.config
    judge = get_judge(ctx.judge_model or DEFAULT_JUDGE)
    before = judge.cost_usd

    params = [LLMTestCaseParams.INPUT, LLMTestCaseParams.ACTUAL_OUTPUT]
    metric_kwargs: dict[str, Any] = {
        "name": cfg.get("name", spec.label),
        "evaluation_params": params,
        "model": judge,
        "threshold": float(cfg.get("threshold", spec.threshold)),
        "async_mode": False,
    }
    if cfg.get("evaluation_steps"):
        metric_kwargs["evaluation_steps"] = list(cfg["evaluation_steps"])
    else:
        metric_kwargs["criteria"] = cfg.get("criteria", "Is the response correct and complete?")

    metric = GEval(**metric_kwargs)
    test_case = LLMTestCase(input=ctx.case.prompt, actual_output=ctx.output or "")
    metric.measure(test_case)
    ctx.judge_cost_usd += judge.cost_usd - before

    return float(metric.score or 0.0), (metric.reason or "")[:800], {
        "judge_model": judge.get_model_name(),
        "threshold": metric_kwargs["threshold"],
    }


_METRIC_FACTORIES = {
    "faithfulness": "FaithfulnessMetric",
    "answer_relevancy": "AnswerRelevancyMetric",
    "contextual_relevancy": "ContextualRelevancyMetric",
    "hallucination": "HallucinationMetric",
}


@register("deepeval_metric")
def deepeval_metric(spec: GraderSpec, ctx: GradingContext) -> tuple[float, str, dict[str, Any]]:
    """Run one of DeepEval's built-in RAG metrics.

    config:
      metric: faithfulness
      context_files: [data/ai/corpus]     # becomes retrieval_context / context
      threshold: 0.8
    """
    import deepeval.metrics as dm
    from deepeval.test_case import LLMTestCase

    cfg = spec.config
    name = cfg.get("metric", "faithfulness")
    if name not in _METRIC_FACTORIES:
        raise ValueError(f"unsupported deepeval metric {name!r}; "
                         f"expected one of {sorted(_METRIC_FACTORIES)}")

    judge = get_judge(ctx.judge_model or DEFAULT_JUDGE)
    before = judge.cost_usd
    chunks = _context_from_config(cfg)

    metric = getattr(dm, _METRIC_FACTORIES[name])(
        threshold=float(cfg.get("threshold", spec.threshold)),
        model=judge,
        async_mode=False,
    )
    test_case = LLMTestCase(
        input=ctx.case.prompt,
        actual_output=ctx.output or "",
        # HallucinationMetric reads `context`; the RAG metrics read `retrieval_context`.
        context=chunks if name == "hallucination" else None,
        retrieval_context=None if name == "hallucination" else chunks,
    )
    metric.measure(test_case)
    ctx.judge_cost_usd += judge.cost_usd - before

    return float(metric.score or 0.0), (metric.reason or "")[:800], {
        "metric": name,
        "judge_model": judge.get_model_name(),
    }
