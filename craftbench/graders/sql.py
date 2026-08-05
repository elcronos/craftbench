"""Execute the model's SQL against the local SQLite database and diff the result.

There is no partial credit for "looks about right": the query either produces the
expected rows or it does not. Row-level F1 gives a gradient so a query that gets
9 of 12 cohorts right scores better than one that returns nothing.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from typing import Any

from ..extract import extract_sql
from ..paths import resolve
from . import GradingContext, register
from ..types import GraderSpec

_WRITE_RE = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|vacuum|pragma)\b",
    re.IGNORECASE,
)


def _norm_cell(value: Any, float_tol: float) -> Any:
    if isinstance(value, float):
        if float_tol > 0:
            # Snap to the tolerance grid so 0.4166666 and 0.41667 compare equal.
            return round(value / float_tol) * float_tol
        return round(value, 6)
    if isinstance(value, int):
        return float(value)
    if value is None:
        return None
    return str(value).strip().lower()


def _norm_row(row: Any, float_tol: float) -> tuple:
    return tuple(_norm_cell(c, float_tol) for c in row)


@register("sql_exec")
def sql_exec(spec: GraderSpec, ctx: GradingContext) -> tuple[float, str, dict[str, Any]]:
    """
    config:
      db: data/ds/shop.sqlite
      expected: tasks/<case>/expected.json   # {"columns": [...], "rows": [[...]]}
      columns: [cohort_week, week_offset, retention]   # optional projection by name
      order_matters: true
      float_tol: 0.001
      max_rows: 500
    """
    cfg = spec.config
    sql = extract_sql(ctx.output)
    if not sql:
        return 0.0, "no SQL found in response", {}
    if _WRITE_RE.search(sql):
        return 0.0, "query contains a write/DDL statement; read-only SELECT expected", {}

    db_path = resolve(cfg["db"])
    if not db_path.exists():
        return 0.0, f"database missing: {db_path} (run `craftbench data build`)", {}

    expected_blob = json.loads(resolve(cfg["expected"]).read_text())
    expected_cols = [c.lower() for c in expected_blob["columns"]]
    float_tol = float(cfg.get("float_tol", 0.001))

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.execute("PRAGMA query_only = ON")
        cur = conn.execute(sql)
        actual_cols = [d[0].lower() for d in (cur.description or [])]
        actual_rows = cur.fetchmany(int(cfg.get("max_rows", 500)) + 1)
        conn.close()
    except sqlite3.Error as exc:
        return 0.0, f"SQL error: {exc}", {"sql": sql[:500]}

    projection = [c.lower() for c in (cfg.get("columns") or [])]
    if projection and set(projection) <= set(actual_cols):
        idx = [actual_cols.index(c) for c in projection]
        actual_rows = [tuple(r[i] for i in idx) for r in actual_rows]
    elif len(actual_cols) != len(expected_cols):
        return 0.0, (f"returned {len(actual_cols)} columns {actual_cols}, "
                     f"expected {len(expected_cols)} {expected_cols}"), {}

    act = [_norm_row(r, float_tol) for r in actual_rows]
    exp = [_norm_row(r, float_tol) for r in expected_blob["rows"]]

    act_counts, exp_counts = Counter(act), Counter(exp)
    tp = sum((act_counts & exp_counts).values())
    precision = tp / len(act) if act else 0.0
    recall = tp / len(exp) if exp else 1.0
    score = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)

    order_ok = True
    if cfg.get("order_matters") and score >= 1.0:
        order_ok = act == exp
        if not order_ok:
            score *= 0.6

    missing = list((exp_counts - act_counts).elements())[:5]
    spurious = list((act_counts - exp_counts).elements())[:5]
    reason = (
        f"exact match ({len(exp)} rows)" if score >= 1.0 and order_ok
        else f"row F1={score:.2f} (returned {len(act)}, expected {len(exp)})"
             + ("" if order_ok else "; correct rows in the wrong order")
    )
    return score, reason, {
        "returned_rows": len(act),
        "expected_rows": len(exp),
        "missing_examples": [list(m) for m in missing],
        "spurious_examples": [list(s) for s in spurious],
        "order_ok": order_ok,
    }
