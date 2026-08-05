"""Run CraftBench cases through DeepEval's own test runner.

CraftBench has its own loop because it needs to own cost control, response
caching and the results database. This file is the escape hatch for teams who
already have DeepEval wired into CI or use Confident AI dashboards: every case is
also a plain DeepEval metric.

    uv run deepeval test run integrations/test_deepeval_suite.py
    CRAFTBENCH_MODEL=anthropic/claude-opus-5 uv run pytest integrations/ -q

Defaults to `mock:reference`, so it passes offline at no cost. Agentic cases are
excluded here because they need the tool-calling loop; run those through
`craftbench run --category ai-agentic-tool-use`.
"""

from __future__ import annotations

import os

import pytest

from craftbench.deepeval_bridge import build_test_case, case_metric
from craftbench.loader import all_cases
from craftbench.provider import ModelClient
from craftbench.runner import DEFAULT_SYSTEM

MODEL = os.environ.get("CRAFTBENCH_MODEL", "mock:reference")
JUDGE_ENABLED = os.environ.get("CRAFTBENCH_JUDGE", "0") == "1"

CASES = [c for c in all_cases() if not c.is_agentic]


@pytest.fixture(scope="session")
def client() -> ModelClient:
    return ModelClient(MODEL, temperature=0.0)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_case(case, client):
    from deepeval import assert_test

    completion = client.chat(
        [
            {"role": "system", "content": case.system or DEFAULT_SYSTEM},
            {"role": "user", "content": case.prompt},
        ],
        max_tokens=case.max_tokens,
        mock=case.reference if client.is_mock else None,
    )
    if completion.error:
        pytest.skip(f"model call failed: {completion.error}")

    assert_test(
        build_test_case(case, completion.text),
        [case_metric(case, judge_enabled=JUDGE_ENABLED)],
    )
