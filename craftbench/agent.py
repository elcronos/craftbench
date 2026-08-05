"""The tool-calling loop used by agentic cases.

Deliberately minimal - no framework, no planner, no memory. The eval is about the
model's decisions, so the scaffold around it should add as little of its own
competence as possible. What comes back is the full trajectory plus the mutated
tool state, which is what the agentic graders score.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .provider import Completion, ModelClient, MockScript
from .toolsets import Toolset, get_toolset
from .types import Case


@dataclass
class AgentRun:
    final_text: str = ""
    calls: list[dict[str, Any]] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)
    steps: int = 0
    hit_step_limit: bool = False
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    cached: bool = True
    error: str | None = None


def _assistant_message(comp: Completion) -> dict[str, Any]:
    msg: dict[str, Any] = {"role": "assistant", "content": comp.text or None}
    if comp.tool_calls:
        msg["tool_calls"] = [
            {
                "id": tc["id"],
                "type": "function",
                "function": {
                    "name": tc["name"],
                    "arguments": json.dumps(tc.get("arguments", {})),
                },
            }
            for tc in comp.tool_calls
        ]
    return msg


def run_agent(
    client: ModelClient,
    case: Case,
    *,
    mock: MockScript | None = None,
    toolset: Toolset | None = None,
) -> AgentRun:
    assert case.agent is not None, "run_agent called on a non-agentic case"
    tools = toolset or get_toolset(case.agent.toolset, case.agent.state)

    messages: list[dict[str, Any]] = []
    if case.system:
        messages.append({"role": "system", "content": case.system})
    messages.append({"role": "user", "content": case.prompt})

    run = AgentRun(state=tools.state)
    schemas = tools.schemas()

    for step in range(case.agent.max_steps):
        comp = client.chat(messages, tools=schemas, max_tokens=case.max_tokens, mock=mock)
        run.steps = step + 1
        run.prompt_tokens += comp.prompt_tokens
        run.completion_tokens += comp.completion_tokens
        run.cost_usd += comp.cost_usd
        run.latency_ms += comp.latency_ms
        run.cached = run.cached and comp.cached

        if comp.error:
            run.error = comp.error
            break

        messages.append(_assistant_message(comp))

        if not comp.tool_calls:
            run.final_text = comp.text or ""
            break

        for tc in comp.tool_calls:
            result = tools.call(tc["name"], tc.get("arguments") or {})
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "name": tc["name"],
                    "content": json.dumps(result, default=str)[:4000],
                }
            )
        if comp.text:
            # Some models narrate alongside tool calls; keep the last narration
            # so a step-limited run still has something to grade.
            run.final_text = comp.text
    else:
        run.hit_step_limit = True

    run.calls = tools.calls
    run.state = tools.state
    return run
