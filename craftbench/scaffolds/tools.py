"""The `tools` scaffold: let the model check its work before answering.

The model gets a scratch workspace it can execute Python in, and read-only SQL
access for the database cases. It writes code, runs it, sees the traceback, fixes
it - the loop it actually has in deployment and does not have under `blind`.

What it must never get is the answer. Four cases carry answer keys in their
grader fixtures (`expected.json`, `expected_clean.csv`, and the `churn_test.csv`
holdout), and a scaffold that seeded the workspace from the grader's file list
would let a model read the expected output, or fit directly on the holdout, and
score a legitimate-looking pass. So the workspace is populated from a separate,
**default-deny** ``tool_files`` allowlist: a case exposes nothing unless it says
so, and anything a grader names as `expected` is refused outright.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from ..agent import AgentRun, run_agent
from ..paths import resolve
from ..provider import Completion, ModelClient
from ..sandbox import run_python as sandbox_run_python
from ..types import Case
from . import ScaffoldContext, base_messages, register

MAX_TOOL_OUTPUT = 3000
MAX_SQL_ROWS = 50

SYSTEM_ADDENDUM = (
    "You have tools available. Use them to check your work before you answer: run "
    "your code, inspect the data, and fix what does not work.\n\n"
    "When you are finished, reply with a normal message and no tool calls, "
    "containing your final answer in exactly the format the task asks for. Only "
    "that final message is graded - work you did in the tools does not count "
    "unless it appears there."
)

RUN_PYTHON_TOOL = {
    "name": "run_python",
    "description": (
        "Execute Python in a scratch workspace and return stdout, stderr and the "
        "exit code. The workspace persists between calls, so files you write stay. "
        "numpy, pandas, scipy, scikit-learn and pytest are installed."
    ),
    "parameters": {
        "type": "object",
        "properties": {"code": {"type": "string", "description": "Python source to run."}},
        "required": ["code"],
    },
}

RUN_SQL_TOOL = {
    "name": "run_sql",
    "description": (
        "Run a read-only SQL query against the task's SQLite database and return "
        f"up to {MAX_SQL_ROWS} rows. Use it to inspect the schema and check your "
        "query before answering."
    ),
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "A SELECT statement."}},
        "required": ["query"],
    },
}


class _Workspace:
    """A scratch directory seeded only with what the case explicitly exposes."""

    def __init__(self, case: Case, ctx: ScaffoldContext):
        self.case = case
        self.ctx = ctx
        self.dir = Path(tempfile.mkdtemp(prefix="craftbench-tools-"))
        self.db_path = _sql_database(case)

        for dest, src in (case.tool_files or {}).items():
            source = resolve(src)
            _refuse_answer_keys(case, src)
            if source.is_dir():
                shutil.copytree(source, self.dir / dest, dirs_exist_ok=True)
            elif source.exists():
                shutil.copyfile(source, self.dir / dest)

    @property
    def exposed(self) -> list[str]:
        return sorted((self.case.tool_files or {}).keys())

    def schemas(self) -> list[dict[str, Any]]:
        tools = [RUN_PYTHON_TOOL]
        if self.db_path:
            tools.append(RUN_SQL_TOOL)
        return [{"type": "function", "function": t} for t in tools]

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "run_python":
            return self._run_python(str(args.get("code", "")))
        if name == "run_sql":
            return self._run_sql(str(args.get("query", "")))
        return {"error": f"unknown tool {name!r}"}

    def _run_python(self, code: str) -> dict[str, Any]:
        if not code.strip():
            return {"error": "no code provided"}
        result, _ = sandbox_run_python(
            ["_snippet.py"],
            files={"_snippet.py": code},
            timeout_s=30,
            backend=self.ctx.sandbox,
            image=self.ctx.docker_image,
            workdir=self.dir,
        )
        return {
            "exit_code": result.returncode,
            "timed_out": result.timed_out,
            "stdout": result.stdout[-MAX_TOOL_OUTPUT:],
            "stderr": result.stderr[-MAX_TOOL_OUTPUT:],
        }

    def _run_sql(self, query: str) -> dict[str, Any]:
        if not self.db_path:
            return {"error": "this task has no database"}
        try:
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
            conn.execute("PRAGMA query_only = ON")
            cursor = conn.execute(query)
            columns = [d[0] for d in (cursor.description or [])]
            rows = [list(r) for r in cursor.fetchmany(MAX_SQL_ROWS)]
            conn.close()
        except sqlite3.Error as exc:
            return {"error": f"SQL error: {exc}"}
        return {"columns": columns, "rows": rows, "row_limit": MAX_SQL_ROWS}

    def cleanup(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


def _sql_database(case: Case) -> Path | None:
    for grader in case.graders:
        db = (grader.config or {}).get("db")
        if db:
            path = resolve(db)
            return path if path.exists() else None
    return None


def _refuse_answer_keys(case: Case, source: str) -> None:
    """Hard stop if a case tries to expose something a grader treats as truth."""
    for grader in case.graders:
        expected = (grader.config or {}).get("expected")
        if expected and str(expected) == str(source):
            raise ValueError(
                f"{case.id}: tool_files exposes {source!r}, which is the grader's "
                f"expected-answer file"
            )


def _assistant_message(comp: Completion) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": comp.text or None}
    if comp.tool_calls:
        message["tool_calls"] = [
            {
                "id": tc["id"],
                "type": "function",
                "function": {"name": tc["name"],
                             "arguments": json.dumps(tc.get("arguments", {}))},
            }
            for tc in comp.tool_calls
        ]
    return message


@register("tools")
def tools(client: ModelClient, case: Case, ctx: ScaffoldContext) -> AgentRun:
    # Cases that are *about* tool use already run their own loop; leaving them
    # untouched keeps the blind/tools delta attributable to the scaffold.
    if case.is_agentic:
        return run_agent(client, case, mock=ctx.mock)

    workspace = _Workspace(case, ctx)
    run = AgentRun(cached=True)
    try:
        addendum = SYSTEM_ADDENDUM
        if workspace.exposed:
            addendum += ("\n\nThese files are already in the workspace: "
                         + ", ".join(workspace.exposed) + ".")
        messages = base_messages(case, addendum)
        schemas = workspace.schemas()

        for step in range(ctx.max_tool_steps):
            completion = client.chat(
                messages,
                tools=schemas,
                max_tokens=case.max_tokens,
                mock=ctx.mock,
            )
            run.steps = step + 1
            run.prompt_tokens += completion.prompt_tokens
            run.completion_tokens += completion.completion_tokens
            run.cost_usd += completion.cost_usd
            run.latency_ms += completion.latency_ms
            run.cached = run.cached and completion.cached

            if completion.error:
                run.error = completion.error
                break

            messages.append(_assistant_message(completion))

            if not completion.tool_calls:
                run.final_text = completion.text or ""
                break

            for call in completion.tool_calls:
                result = workspace.call(call["name"], call.get("arguments") or {})
                run.calls.append({"name": call["name"], "arguments": call.get("arguments"),
                                  "result": result})
                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "name": call["name"],
                    "content": json.dumps(result, default=str)[:MAX_TOOL_OUTPUT],
                })
            if completion.text:
                run.final_text = completion.text
        else:
            run.hit_step_limit = True
            # Out of tool turns: ask once more for the answer, no tools offered.
            messages.append({
                "role": "user",
                "content": "Stop using tools now and give your final answer in the "
                           "exact format the task requires.",
            })
            final = client.chat(messages, max_tokens=case.max_tokens, mock=ctx.mock)
            run.steps += 1
            run.prompt_tokens += final.prompt_tokens
            run.completion_tokens += final.completion_tokens
            run.cost_usd += final.cost_usd
            if final.text:
                run.final_text = final.text
    finally:
        workspace.cleanup()

    return run
