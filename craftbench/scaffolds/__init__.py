"""Scaffolds: how a model is given the task.

A benchmark score is never a property of a model alone - it is a property of the
model *and* the harness around it. CraftBench makes that harness an explicit
dimension instead of an unstated constant, so you can ask the question that
actually decides what to ship: which **combination** of model and scaffold does
the work best.

* ``blind``  - one completion, no tools, no feedback. Measures what the model
  produces first try, which is the harder and more model-dominant signal.
* ``tools``  - the model can execute code and query the database before
  answering. Measures the same task with a feedback loop, which is much closer
  to how a model is actually deployed.

The interesting number is the **delta** between them for one model: how much that
model gains from being able to check its own work. Two models with the same
blind score and different deltas are very different products.

External agent CLIs (claude-code, codex, ...) are the intended next scaffold;
they plug in here as another registered function.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ..agent import AgentRun
from ..provider import ModelClient, MockScript
from ..types import Case

DEFAULT_SYSTEM = (
    "You are an expert engineer. Answer the task directly and completely. "
    "When the task asks for code, return one complete code block. "
    "When the task asks for JSON, return only the JSON object."
)


@dataclass
class ScaffoldContext:
    """Everything a scaffold needs that is not the model or the case."""

    sandbox: str = "subprocess"
    docker_image: str = "craftbench-sandbox:latest"
    #: Tool-calling turns a scaffold may spend before it must answer.
    max_tool_steps: int = 6
    #: Reference answer / scripted trajectory, for the offline `mock:` models.
    mock: str | MockScript | None = None


Scaffold = Callable[[ModelClient, Case, ScaffoldContext], AgentRun]

_REGISTRY: dict[str, Scaffold] = {}


def register(name: str) -> Callable[[Scaffold], Scaffold]:
    def deco(fn: Scaffold) -> Scaffold:
        _REGISTRY[name] = fn
        return fn

    return deco


def available() -> list[str]:
    return sorted(_REGISTRY)


def get(name: str) -> Scaffold:
    if name not in _REGISTRY:
        raise KeyError(f"unknown scaffold {name!r}; available: {available()}")
    return _REGISTRY[name]


def base_messages(case: Case, extra_system: str = "") -> list[dict[str, str]]:
    system = case.system or DEFAULT_SYSTEM
    if extra_system:
        system = f"{system}\n\n{extra_system}"
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": case.prompt},
    ]


# Registered eagerly for the same reason the graders are: the runner drives
# several cases concurrently, and a lazy loader can be observed half-populated.
from . import blind, tools  # noqa: E402,F401
