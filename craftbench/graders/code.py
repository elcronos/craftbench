"""Run the model's code and let a checker script decide what it earned.

Every executable case ships a ``check.py`` next to its fixtures. The grader only
knows how to: extract the code, drop it in a scratch directory, run the checker,
and read a JSON verdict off stdout. All task-specific judgement - do the tests
pass, is it actually O(n), did the exploit stop working, how many mutants died -
lives in the checker, in the repo, under review, where it belongs.
"""

from __future__ import annotations

import json
from typing import Any

from ..extract import extract_code
from ..paths import repo_root, resolve
from ..sandbox import run_python
from . import GradingContext, register
from ..types import GraderSpec

VERDICT_LIB = "tasks/_lib/verdict.py"


def parse_verdict(stdout: str) -> dict[str, Any] | None:
    """Checkers print one JSON object per run; take the last valid one."""
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "score" in obj:
            return obj
    return None


@register("python_exec")
def python_exec(spec: GraderSpec, ctx: GradingContext) -> tuple[float, str, dict[str, Any]]:
    """Execute the model's Python against a checker script.

    config:
      checker: tasks/<case>/check.py     # required
      entry:   solution.py               # filename the model's code is written to
      files:   {dest_name: repo/path}    # extra fixtures copied into the sandbox
      timeout_s: 60
      lang: python                       # which fenced block to extract
    """
    cfg = spec.config
    code = extract_code(ctx.output, cfg.get("lang", "python"))
    if not code.strip():
        return 0.0, "no code found in response", {"empty": True}

    copy_files = {
        "check.py": resolve(cfg["checker"]),
        "verdict.py": repo_root() / VERDICT_LIB,
    }
    for dest, src in (cfg.get("files") or {}).items():
        copy_files[dest] = resolve(src)

    timeout = float(cfg.get("timeout_s", 60))
    result, _ = run_python(
        ["check.py"],
        files={cfg.get("entry", "solution.py"): code},
        copy_files=copy_files,
        timeout_s=timeout,
        backend=ctx.sandbox,
        image=ctx.docker_image,
    )

    if result.timed_out:
        return 0.0, f"checker timed out after {timeout:.0f}s", {"timed_out": True}

    verdict = parse_verdict(result.stdout)
    if verdict is None:
        return 0.0, f"checker produced no verdict (exit {result.returncode}): " \
                    f"{result.tail(600)}", {"stderr": result.stderr[-2000:]}

    score = float(verdict.get("score", 0.0))
    reason = verdict.get("reason") or ("passed" if score >= 1.0 else "partial")
    details = verdict.get("details") or {}
    if isinstance(details, dict):
        details.setdefault("duration_s", round(result.duration_s, 2))
    return score, reason, details
