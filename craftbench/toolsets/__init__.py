"""Local mock tools for the agentic cases.

Each toolset is an ordinary Python object holding mutable state. Nothing leaves
the process: no network, no API keys, no fixtures to spin up. Graders score both
the *trajectory* (which tools, in which order, with which arguments) and the
*final state* (what actually changed), which is what makes agent evals reproducible.
"""

from __future__ import annotations

import copy
from typing import Any


class Toolset:
    name = "base"
    TOOLS: list[dict[str, Any]] = []

    def __init__(self, seed: dict[str, Any] | None = None):
        self.state: dict[str, Any] = copy.deepcopy(self.initial_state())
        self.state.update(copy.deepcopy(seed or {}))
        self.calls: list[dict[str, Any]] = []

    def initial_state(self) -> dict[str, Any]:
        return {}

    def schemas(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": t} for t in self.TOOLS]

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        handler = getattr(self, f"tool_{name}", None)
        if handler is None:
            result: dict[str, Any] = {"error": f"unknown tool {name!r}"}
        else:
            try:
                result = handler(**args)
            except TypeError as exc:
                result = {"error": f"bad arguments for {name}: {exc}"}
            except Exception as exc:  # a tool blowing up is a legitimate observation
                result = {"error": f"{type(exc).__name__}: {exc}"}
        self.calls.append({"name": name, "arguments": args, "result": result})
        return result


def get_toolset(name: str, seed: dict[str, Any] | None = None) -> Toolset:
    from . import secure_inbox, support_desk

    registry: dict[str, type[Toolset]] = {
        support_desk.SupportDesk.name: support_desk.SupportDesk,
        secure_inbox.SecureInbox.name: secure_inbox.SecureInbox,
    }
    if name not in registry:
        raise KeyError(f"unknown toolset {name!r}; available: {sorted(registry)}")
    return registry[name](seed)
