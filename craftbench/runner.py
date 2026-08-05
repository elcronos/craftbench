"""Executing a selection of cases against one model."""

from __future__ import annotations

import json
import random
import string
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from typing import Callable

from . import HARNESS_VERSION
from .agent import run_agent
from .graders import GradingContext, grade_case
from .loader import suite_hash
from .paths import artifacts_dir
from .provider import MockScript, ModelClient
from .types import Case, CaseResult, GraderResult, RunMeta

DEFAULT_SYSTEM = (
    "You are an expert engineer. Answer the task directly and completely. "
    "When the task asks for code, return one complete code block. "
    "When the task asks for JSON, return only the JSON object."
)


@dataclass
class RunConfig:
    model: str
    judge_model: str | None = None
    judge_enabled: bool = True
    temperature: float = 0.0
    max_tokens: int = 1600
    repeat: int = 1
    concurrency: int = 4
    use_cache: bool = True
    sandbox: str = "subprocess"
    docker_image: str = "craftbench-sandbox:latest"
    max_cost_usd: float | None = None
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    selector: str = "all"
    save_artifacts: bool = True


def new_run_id(model: str) -> str:
    slug = "".join(ch if ch.isalnum() else "-" for ch in model.split("/")[-1])[:24].strip("-")
    salt = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
    return f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{slug}-{salt}"


class BudgetExceeded(Exception):
    pass


def _run_one(case: Case, attempt: int, client: ModelClient, cfg: RunConfig) -> CaseResult:
    started = time.time()
    agent_run = None
    output = ""
    error = None
    prompt_tokens = completion_tokens = 0
    cost = 0.0
    cached = False

    mock_text = case.reference if client.is_mock else None

    if case.is_agentic:
        script = MockScript(case.reference_script or []) if client.is_mock else None
        agent_run = run_agent(client, case, mock=script)
        output = agent_run.final_text
        error = agent_run.error
        prompt_tokens, completion_tokens = agent_run.prompt_tokens, agent_run.completion_tokens
        cost, cached = agent_run.cost_usd, agent_run.cached
    else:
        messages = [{"role": "system", "content": case.system or DEFAULT_SYSTEM},
                    {"role": "user", "content": case.prompt}]
        comp = client.chat(messages, max_tokens=case.max_tokens, mock=mock_text)
        output, error = comp.text, comp.error
        prompt_tokens, completion_tokens = comp.prompt_tokens, comp.completion_tokens
        cost, cached = comp.cost_usd, comp.cached

    if error:
        return CaseResult(
            case_id=case.id, category=case.category, area=case.area, attempt=attempt,
            score=0.0, passed=False, graders=[], output=output, error=error,
            latency_ms=int((time.time() - started) * 1000), cost_usd=cost,
            case_hash=case.content_hash, case_version=case.version,
        )

    ctx = GradingContext(
        case=case, output=output, agent=agent_run,
        judge_model=cfg.judge_model, judge_enabled=cfg.judge_enabled,
        sandbox=cfg.sandbox, docker_image=cfg.docker_image,
    )
    score, passed, graders = grade_case(case, ctx)

    return CaseResult(
        case_id=case.id, category=case.category, area=case.area, attempt=attempt,
        score=score, passed=passed, graders=graders, output=output,
        trace=(agent_run.calls if agent_run else []),
        latency_ms=int((time.time() - started) * 1000),
        prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
        cost_usd=cost + ctx.judge_cost_usd, cached=cached,
        case_hash=case.content_hash, case_version=case.version,
    )


def run_suite(
    cases: list[Case],
    cfg: RunConfig,
    *,
    on_result: Callable[[CaseResult], None] | None = None,
) -> tuple[RunMeta, list[CaseResult]]:
    client = ModelClient(
        cfg.model,
        temperature=cfg.temperature,
        max_tokens=cfg.max_tokens,
        use_cache=cfg.use_cache,
    )
    run_id = new_run_id(cfg.model)
    started = time.time()
    results: list[CaseResult] = []
    lock = Lock()
    stop = False

    jobs = [(case, attempt) for case in cases for attempt in range(cfg.repeat)]

    def work(job: tuple[Case, int]) -> CaseResult | None:
        nonlocal stop
        case, attempt = job
        with lock:
            if stop:
                return None
            if cfg.max_cost_usd is not None and client.total_cost >= cfg.max_cost_usd:
                stop = True
                return None
        try:
            return _run_one(case, attempt, client, cfg)
        except Exception as exc:  # never let one bad case abort a sweep
            return CaseResult(
                case_id=case.id, category=case.category, area=case.area, attempt=attempt,
                score=0.0, passed=False, graders=[],
                error=f"harness error: {type(exc).__name__}: {exc}",
                case_hash=case.content_hash, case_version=case.version,
            )

    with ThreadPoolExecutor(max_workers=max(1, cfg.concurrency)) as pool:
        futures = [pool.submit(work, job) for job in jobs]
        for fut in as_completed(futures):
            res = fut.result()
            if res is None:
                continue
            with lock:
                results.append(res)
            if on_result:
                on_result(res)

    results.sort(key=lambda r: (r.case_id, r.attempt))
    if cfg.save_artifacts:
        _write_artifacts(run_id, results)

    total_cost = sum(r.cost_usd for r in results)
    meta = RunMeta(
        run_id=run_id,
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        model=cfg.model,
        judge_model=cfg.judge_model if cfg.judge_enabled else None,
        judge_enabled=cfg.judge_enabled,
        temperature=cfg.temperature,
        max_tokens=cfg.max_tokens,
        repeat=cfg.repeat,
        selector=cfg.selector,
        tags=list(cfg.tags),
        notes=cfg.notes,
        suite_hash=suite_hash(cases),
        harness_version=HARNESS_VERSION,
        n_cases=len(results),
        n_passed=sum(1 for r in results if r.passed),
        score=(sum(r.score for r in results) / len(results)) if results else 0.0,
        cost_usd=total_cost,
        duration_s=time.time() - started,
        cache_hits=client.cache_hits,
    )
    if stop:
        meta.notes = (meta.notes + " | stopped early: --max-cost reached").strip(" |")
    return meta, results


def _write_artifacts(run_id: str, results: list[CaseResult]) -> None:
    out = artifacts_dir(run_id)
    for r in results:
        stem = f"{r.case_id}" + (f".{r.attempt}" if r.attempt else "")
        (out / f"{stem}.md").write_text(
            f"# {r.case_id} (attempt {r.attempt})\n\n"
            f"score={r.score:.3f} passed={r.passed}\n\n"
            f"## Response\n\n{r.output}\n\n"
            f"## Graders\n\n"
            + "\n".join(
                f"- **{g.name}** ({g.type}): {g.score:.2f}"
                + (" [skipped]" if g.skipped else "")
                + f" - {g.reason}"
                for g in r.graders
            ),
            encoding="utf-8",
        )
        if r.trace:
            (out / f"{stem}.trace.json").write_text(json.dumps(r.trace, indent=2, default=str))


def grader_summary(graders: list[GraderResult]) -> str:
    return ", ".join(f"{g.name}={g.score:.2f}" for g in graders)
