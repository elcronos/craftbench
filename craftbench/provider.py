"""Model access.

Every call goes through LiteLLM, so "add a new model to the leaderboard" means
passing a new ``provider/model`` string - no adapter to write. Two things matter
for cost:

* responses are cached on disk keyed by (model, params, messages, tools), so
  re-grading a run after fixing a grader costs nothing;
* ``mock:`` models let you exercise the whole harness offline for free.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .paths import cache_dir

_LITELLM_READY = False


def _litellm():
    global _LITELLM_READY
    import litellm

    if not _LITELLM_READY:
        litellm.drop_params = True  # new models reject old params; don't hard-fail
        litellm.suppress_debug_info = True
        litellm.telemetry = False
        os.environ.setdefault("LITELLM_LOG", "ERROR")
        _LITELLM_READY = True
    return litellm


@dataclass
class Completion:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    cached: bool = False
    error: str | None = None


class MockScript:
    """Replays a scripted agent trajectory for ``mock:reference`` agent cases."""

    def __init__(self, steps: list[dict[str, Any]]):
        self.steps = list(steps or [])
        self.cursor = 0

    def next(self) -> Completion:
        if self.cursor >= len(self.steps):
            return Completion(text="")
        step = self.steps[self.cursor]
        self.cursor += 1
        if "tool" in step:
            return Completion(
                tool_calls=[
                    {
                        "id": f"call_{self.cursor}",
                        "name": step["tool"],
                        "arguments": step.get("args", {}),
                    }
                ]
            )
        return Completion(text=step.get("final", step.get("text", "")))


def _cache_key(payload: dict[str, Any]) -> str:
    blob = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()[:40]


class ModelClient:
    def __init__(
        self,
        model: str,
        *,
        temperature: float = 0.0,
        max_tokens: int = 1600,
        use_cache: bool = True,
        timeout: float = 300.0,
        max_retries: int = 3,
        extra_params: dict[str, Any] | None = None,
    ):
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.use_cache = use_cache and not self.is_mock
        self.timeout = timeout
        self.max_retries = max_retries
        self.extra_params = extra_params or {}
        self.cache_hits = 0
        self.total_cost = 0.0

    @property
    def is_mock(self) -> bool:
        return self.model.startswith("mock:")

    # ------------------------------------------------------------------ cache

    def _cache_path(self, key: str) -> Path:
        return cache_dir() / f"{key}.json"

    def _read_cache(self, key: str) -> Completion | None:
        p = self._cache_path(key)
        if not p.exists():
            return None
        try:
            raw = json.loads(p.read_text())
        except (json.JSONDecodeError, OSError):
            return None
        return Completion(
            text=raw.get("text", ""),
            tool_calls=raw.get("tool_calls", []),
            prompt_tokens=raw.get("prompt_tokens", 0),
            completion_tokens=raw.get("completion_tokens", 0),
            cost_usd=0.0,  # already paid for; don't double-count in run totals
            latency_ms=raw.get("latency_ms", 0),
            cached=True,
        )

    def _write_cache(self, key: str, c: Completion) -> None:
        try:
            self._cache_path(key).write_text(
                json.dumps(
                    {
                        "text": c.text,
                        "tool_calls": c.tool_calls,
                        "prompt_tokens": c.prompt_tokens,
                        "completion_tokens": c.completion_tokens,
                        "latency_ms": c.latency_ms,
                        "model": self.model,
                    },
                    indent=2,
                )
            )
        except OSError:
            pass

    # ------------------------------------------------------------------- call

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
        mock: str | MockScript | None = None,
    ) -> Completion:
        if self.is_mock:
            return self._mock_completion(mock)

        params: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens or self.max_tokens,
            "temperature": self.temperature,
            **self.extra_params,
        }
        if tools:
            params["tools"] = tools
            params["tool_choice"] = "auto"

        key = _cache_key({k: v for k, v in params.items() if k != "timeout"})
        if self.use_cache:
            hit = self._read_cache(key)
            if hit is not None:
                self.cache_hits += 1
                return hit

        litellm = _litellm()
        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            started = time.time()
            try:
                resp = litellm.completion(timeout=self.timeout, **params)
            except Exception as exc:  # provider errors, rate limits, timeouts
                last_err = exc
                if attempt == self.max_retries - 1:
                    break
                time.sleep(min(2**attempt * 2, 20))
                continue

            latency_ms = int((time.time() - started) * 1000)
            msg = resp.choices[0].message
            calls = []
            for tc in getattr(msg, "tool_calls", None) or []:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except (json.JSONDecodeError, TypeError):
                    args = {"__raw__": tc.function.arguments}
                calls.append({"id": tc.id, "name": tc.function.name, "arguments": args})

            usage = getattr(resp, "usage", None)
            try:
                cost = float(litellm.completion_cost(completion_response=resp) or 0.0)
            except Exception:
                cost = 0.0  # unknown pricing for a brand-new model: report 0, don't crash

            completion = Completion(
                text=(msg.content or ""),
                tool_calls=calls,
                prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
                cost_usd=cost,
                latency_ms=latency_ms,
            )
            self.total_cost += cost
            if self.use_cache:
                self._write_cache(key, completion)
            return completion

        return Completion(error=f"{type(last_err).__name__}: {last_err}")

    def _mock_completion(self, mock: str | MockScript | None) -> Completion:
        kind = self.model.split(":", 1)[1] if ":" in self.model else "null"
        if kind == "null" or mock is None:
            return Completion(text="")
        if isinstance(mock, MockScript):
            return mock.next()
        return Completion(text=str(mock), completion_tokens=len(str(mock)) // 4)
