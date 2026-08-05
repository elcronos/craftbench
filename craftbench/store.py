"""Result storage: one SQLite file plus a portable JSON bundle.

SQLite because comparing twelve runs across four models should be a query, not a
directory walk. JSON export because results are meant to be shared, checked into
a repo, or handed to someone on a different machine - `craftbench export` then
`craftbench import` round-trips a run with its per-grader detail intact.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable

from .paths import db_path
from .types import CaseResult, GraderResult, RunMeta

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id          TEXT PRIMARY KEY,
    created_at      TEXT NOT NULL,
    model           TEXT NOT NULL,
    scaffold        TEXT NOT NULL DEFAULT 'blind',
    judge_model     TEXT,
    judge_enabled   INTEGER NOT NULL DEFAULT 1,
    temperature     REAL,
    max_tokens      INTEGER,
    repeat          INTEGER DEFAULT 1,
    selector        TEXT,
    tags            TEXT,
    notes           TEXT,
    suite_hash      TEXT,
    harness_version TEXT,
    n_cases         INTEGER,
    n_passed        INTEGER,
    score           REAL,
    cost_usd        REAL,
    duration_s      REAL,
    cache_hits      INTEGER
);

CREATE TABLE IF NOT EXISTS results (
    run_id            TEXT NOT NULL,
    case_id           TEXT NOT NULL,
    attempt           INTEGER NOT NULL DEFAULT 0,
    category          TEXT NOT NULL,
    area              TEXT NOT NULL,
    score             REAL NOT NULL,
    passed            INTEGER NOT NULL,
    error             TEXT,
    latency_ms        INTEGER,
    prompt_tokens     INTEGER,
    completion_tokens INTEGER,
    cost_usd          REAL,
    cached            INTEGER,
    case_hash         TEXT,
    case_version      INTEGER,
    output            TEXT,
    graders           TEXT,
    trace             TEXT,
    PRIMARY KEY (run_id, case_id, attempt),
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_results_case ON results(case_id);
CREATE INDEX IF NOT EXISTS idx_runs_model ON runs(model);
"""

MAX_OUTPUT_CHARS = 40_000


#: Columns added after the first release. `CREATE TABLE IF NOT EXISTS` will not
#: add a column to a database that already exists, so they are applied here.
MIGRATIONS: list[tuple[str, str, str]] = [
    ("runs", "scaffold", "TEXT NOT NULL DEFAULT 'blind'"),
]


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, spec in MIGRATIONS:
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if existing and column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {spec}")
    conn.commit()


def connect(path: Path | None = None) -> sqlite3.Connection:
    p = Path(path or db_path())
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def save_run(meta: RunMeta, results: Iterable[CaseResult], conn: sqlite3.Connection | None = None):
    own = conn is None
    conn = conn or connect()
    try:
        conn.execute(
            """INSERT OR REPLACE INTO runs
               (run_id,created_at,model,scaffold,judge_model,judge_enabled,temperature,
                max_tokens,repeat,selector,tags,notes,suite_hash,harness_version,n_cases,
                n_passed,score,cost_usd,duration_s,cache_hits)
               VALUES
               (:run_id,:created_at,:model,:scaffold,:judge_model,:judge_enabled,:temperature,
                :max_tokens,:repeat,:selector,:tags,:notes,:suite_hash,:harness_version,
                :n_cases,:n_passed,:score,:cost_usd,:duration_s,:cache_hits)""",
            {**asdict(meta), "tags": json.dumps(meta.tags), "judge_enabled": int(meta.judge_enabled)},
        )
        conn.executemany(
            """INSERT OR REPLACE INTO results VALUES
               (:run_id,:case_id,:attempt,:category,:area,:score,:passed,:error,:latency_ms,
                :prompt_tokens,:completion_tokens,:cost_usd,:cached,:case_hash,:case_version,
                :output,:graders,:trace)""",
            [
                {
                    "run_id": meta.run_id,
                    "case_id": r.case_id,
                    "attempt": r.attempt,
                    "category": r.category,
                    "area": r.area,
                    "score": r.score,
                    "passed": int(r.passed),
                    "error": r.error,
                    "latency_ms": r.latency_ms,
                    "prompt_tokens": r.prompt_tokens,
                    "completion_tokens": r.completion_tokens,
                    "cost_usd": r.cost_usd,
                    "cached": int(r.cached),
                    "case_hash": r.case_hash,
                    "case_version": r.case_version,
                    "output": (r.output or "")[:MAX_OUTPUT_CHARS],
                    "graders": json.dumps([asdict(g) for g in r.graders], default=str),
                    "trace": json.dumps(r.trace, default=str) if r.trace else None,
                }
                for r in results
            ],
        )
        conn.commit()
    finally:
        if own:
            conn.close()


def list_runs(conn: sqlite3.Connection | None = None, *, model: str | None = None,
              limit: int = 50) -> list[dict[str, Any]]:
    own = conn is None
    conn = conn or connect()
    try:
        sql = "SELECT * FROM runs"
        params: list[Any] = []
        if model:
            sql += " WHERE model = ?"
            params.append(model)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        if own:
            conn.close()


def get_run(run_id: str, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            # allow unambiguous prefixes, which is how people actually type run ids
            rows = conn.execute(
                "SELECT * FROM runs WHERE run_id LIKE ? ORDER BY created_at DESC",
                (run_id + "%",),
            ).fetchall()
            if len(rows) == 1:
                row = rows[0]
        return dict(row) if row else None
    finally:
        if own:
            conn.close()


def latest_run_id(conn: sqlite3.Connection | None = None) -> str | None:
    runs = list_runs(conn, limit=1)
    return runs[0]["run_id"] if runs else None


def get_results(run_id: str, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    own = conn is None
    conn = conn or connect()
    try:
        rows = conn.execute(
            "SELECT * FROM results WHERE run_id = ? ORDER BY area, category, case_id, attempt",
            (run_id,),
        )
        out = []
        for row in rows:
            rec = dict(row)
            rec["graders"] = json.loads(rec["graders"] or "[]")
            rec["trace"] = json.loads(rec["trace"]) if rec["trace"] else []
            out.append(rec)
        return out
    finally:
        if own:
            conn.close()


def delete_run(run_id: str, conn: sqlite3.Connection | None = None) -> bool:
    own = conn is None
    conn = conn or connect()
    try:
        cur = conn.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM results WHERE run_id = ?", (run_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        if own:
            conn.close()


# --------------------------------------------------------------------- export

EXPORT_FORMAT = 1


def export_runs(run_ids: list[str], conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    own = conn is None
    conn = conn or connect()
    try:
        bundle: dict[str, Any] = {"craftbench_export": EXPORT_FORMAT, "runs": []}
        for rid in run_ids:
            meta = get_run(rid, conn)
            if not meta:
                raise KeyError(f"no such run: {rid}")
            meta["tags"] = json.loads(meta.get("tags") or "[]")
            bundle["runs"].append({**meta, "results": get_results(meta["run_id"], conn)})
        return bundle
    finally:
        if own:
            conn.close()


def import_bundle(bundle: dict[str, Any], conn: sqlite3.Connection | None = None,
                  *, prefix: str = "") -> list[str]:
    if bundle.get("craftbench_export") != EXPORT_FORMAT:
        raise ValueError("not a CraftBench export bundle (or unsupported format version)")
    own = conn is None
    conn = conn or connect()
    imported = []
    try:
        for run in bundle["runs"]:
            results = run.get("results", [])
            run_id = f"{prefix}{run['run_id']}" if prefix else run["run_id"]
            meta = RunMeta(
                run_id=run_id,
                created_at=run["created_at"],
                model=run["model"],
                scaffold=run.get("scaffold") or "blind",
                judge_model=run.get("judge_model"),
                judge_enabled=bool(run.get("judge_enabled", 1)),
                temperature=run.get("temperature") or 0.0,
                max_tokens=run.get("max_tokens") or 0,
                repeat=run.get("repeat") or 1,
                selector=run.get("selector") or "",
                tags=run.get("tags") or [],
                notes=run.get("notes") or "",
                suite_hash=run.get("suite_hash") or "",
                harness_version=run.get("harness_version") or "?",
                n_cases=run.get("n_cases") or len(results),
                n_passed=run.get("n_passed") or 0,
                score=run.get("score") or 0.0,
                cost_usd=run.get("cost_usd") or 0.0,
                duration_s=run.get("duration_s") or 0.0,
                cache_hits=run.get("cache_hits") or 0,
            )
            case_results = [
                CaseResult(
                    case_id=r["case_id"], category=r["category"], area=r["area"],
                    attempt=r.get("attempt", 0), score=r["score"], passed=bool(r["passed"]),
                    graders=[GraderResult(**g) for g in r.get("graders", [])],
                    output=r.get("output") or "", trace=r.get("trace") or [],
                    error=r.get("error"), latency_ms=r.get("latency_ms") or 0,
                    prompt_tokens=r.get("prompt_tokens") or 0,
                    completion_tokens=r.get("completion_tokens") or 0,
                    cost_usd=r.get("cost_usd") or 0.0, cached=bool(r.get("cached")),
                    case_hash=r.get("case_hash") or "", case_version=r.get("case_version") or 1,
                )
                for r in results
            ]
            save_run(meta, case_results, conn)
            imported.append(run_id)
        return imported
    finally:
        if own:
            conn.close()
