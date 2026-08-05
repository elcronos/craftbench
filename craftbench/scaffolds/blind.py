"""The `blind` scaffold: one completion, no tools, no feedback.

This is the original CraftBench behaviour and the more model-dominant signal -
the model writes the fix, the query or the diagnosis first try, with no chance to
run it and see what happens. Harder than deployment, and closer to a measure of
the model itself.
"""

from __future__ import annotations

from ..agent import AgentRun, run_agent
from ..provider import ModelClient
from ..types import Case
from . import ScaffoldContext, base_messages, register


@register("blind")
def blind(client: ModelClient, case: Case, ctx: ScaffoldContext) -> AgentRun:
    # Cases that are *about* tool use keep their own loop under every scaffold,
    # so the scaffold comparison is not confounded by changing what they measure.
    if case.is_agentic:
        return run_agent(client, case, mock=ctx.mock)

    completion = client.chat(
        base_messages(case),
        max_tokens=case.max_tokens,
        mock=ctx.mock,
    )
    return AgentRun(
        final_text=completion.text,
        steps=1,
        prompt_tokens=completion.prompt_tokens,
        completion_tokens=completion.completion_tokens,
        cost_usd=completion.cost_usd,
        latency_ms=completion.latency_ms,
        cached=completion.cached,
        error=completion.error,
    )
