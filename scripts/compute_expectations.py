"""Derive every expected answer in the suite from the generated data.

Run after `craftbench data build`. It writes the `expected.json` files the SQL
graders diff against and prints the numeric answers that get pasted into the
suite YAML. Expected values are never hand-written: they come from a reference
solution executed against the committed data, so the suite cannot drift from the
dataset.

    uv run python scripts/compute_expectations.py
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TASKS = ROOT / "tasks"

RETENTION_SQL = """
WITH cohort AS (
    SELECT user_id,
           date(signup_date, '-' || ((strftime('%w', signup_date) + 6) % 7) || ' days')
               AS cohort_week
    FROM users
),
sizes AS (
    SELECT cohort_week, COUNT(*) AS cohort_size FROM cohort GROUP BY cohort_week
),
offsets AS (
    SELECT 0 AS week_offset UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3
),
activity AS (
    SELECT DISTINCT c.cohort_week, c.user_id,
           CAST((julianday(date(e.ts)) - julianday(c.cohort_week)) / 7 AS INTEGER) AS week_offset
    FROM cohort c
    JOIN events e ON e.user_id = c.user_id
)
SELECT s.cohort_week,
       s.cohort_size,
       o.week_offset,
       COUNT(DISTINCT a.user_id) AS retained_users,
       ROUND(COUNT(DISTINCT a.user_id) * 1.0 / s.cohort_size, 4) AS retention_rate
FROM sizes s
CROSS JOIN offsets o
LEFT JOIN activity a
       ON a.cohort_week = s.cohort_week AND a.week_offset = o.week_offset
WHERE s.cohort_size >= 20
GROUP BY s.cohort_week, s.cohort_size, o.week_offset
ORDER BY s.cohort_week, o.week_offset
"""

SESSION_SQL = """
WITH marked AS (
    SELECT user_id, ts, event_type,
           CASE
             WHEN LAG(ts) OVER (PARTITION BY user_id ORDER BY ts) IS NULL THEN 1
             WHEN (julianday(ts)
                   - julianday(LAG(ts) OVER (PARTITION BY user_id ORDER BY ts))) * 1440.0 > 30
               THEN 1
             ELSE 0
           END AS is_new_session
    FROM events
),
sessions AS (
    SELECT user_id, ts, event_type,
           SUM(is_new_session) OVER (
               PARTITION BY user_id ORDER BY ts ROWS UNBOUNDED PRECEDING
           ) AS session_index
    FROM marked
)
SELECT user_id,
       MIN(ts) AS session_start,
       MAX(ts) AS session_end,
       COUNT(*) AS n_events,
       ROUND((julianday(MAX(ts)) - julianday(MIN(ts))) * 1440.0, 2) AS duration_minutes
FROM sessions
GROUP BY user_id, session_index
HAVING COUNT(*) >= 4
   AND SUM(CASE WHEN event_type = 'checkout' THEN 1 ELSE 0 END) > 0
ORDER BY user_id, session_start
"""


def write_expected(case: str, sql: str, conn: sqlite3.Connection) -> dict:
    cur = conn.execute(sql)
    columns = [d[0] for d in cur.description]
    rows = [list(r) for r in cur.fetchall()]
    out = TASKS / case / "expected.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"columns": columns, "rows": rows}, indent=1))
    print(f"  wrote {out.relative_to(ROOT)}  ({len(rows)} rows, columns={columns})")
    return {"columns": columns, "rows": rows}


def sql_expectations() -> None:
    print("\n== SQL cases ==")
    conn = sqlite3.connect(DATA / "ds/shop.sqlite")
    try:
        ret = write_expected("ds-sql-001", RETENTION_SQL, conn)
        print(f"    cohorts: {sorted({r[0] for r in ret['rows']})}")
        ses = write_expected("ds-sql-002", SESSION_SQL, conn)
        print(f"    qualifying sessions: {len(ses['rows'])}")
    finally:
        conn.close()


def stats_expectations() -> None:
    print("\n== ds-stats-001 (paired, non-normal, 12 comparisons) ==")
    df = pd.read_csv(DATA / "ds/trial_measurements.csv")
    rows = []
    for endpoint, g in df.groupby("endpoint"):
        shapiro_p = stats.shapiro(g["post"] - g["pre"]).pvalue
        normal = shapiro_p >= 0.05
        # The prompt fixes this decision rule, so the ground truth is unambiguous.
        p = (stats.ttest_rel(g["post"], g["pre"]).pvalue if normal
             else stats.wilcoxon(g["post"], g["pre"]).pvalue)
        rows.append({"endpoint": endpoint, "shapiro_p": shapiro_p,
                     "test_used": "paired_t" if normal else "wilcoxon", "p_value": p,
                     "ttest_p": stats.ttest_rel(g["post"], g["pre"]).pvalue})
    res = pd.DataFrame(rows).sort_values("endpoint").reset_index(drop=True)

    p = res["p_value"].to_numpy()
    order = np.argsort(p)
    m = len(p)
    ranked = p[order] * m / (np.arange(m) + 1)
    bh = np.minimum.accumulate(ranked[::-1])[::-1]
    adjusted = np.empty(m)
    adjusted[order] = np.minimum(bh, 1.0)
    res["bh_adjusted_p"] = adjusted
    res["significant_after_bh"] = res["bh_adjusted_p"] < 0.05
    res["raw_significant"] = res["p_value"] < 0.05

    pd.set_option("display.width", 200)
    print(res.to_string(index=False, float_format=lambda v: f"{v:.5f}"))
    sig = res.loc[res["significant_after_bh"], "endpoint"].tolist()
    print(f"  -> n_normal (Shapiro p>=0.05, paired t): "
          f"{(res['test_used'] == 'paired_t').sum()}  "
          f"n_nonnormal (Wilcoxon): {(res['test_used'] == 'wilcoxon').sum()}")
    print(f"  -> significant BEFORE correction: "
          f"{res.loc[res['raw_significant'], 'endpoint'].tolist()} "
          f"(n={int(res['raw_significant'].sum())})")
    print(f"  -> significant AFTER BH q=0.05: {sig} (n={len(sig)})")
    print(f"  -> naive (t-test everywhere, uncorrected) would report: "
          f"{res.loc[res['ttest_p'] < 0.05, 'endpoint'].tolist()}")


def experiment_expectations() -> None:
    print("\n== ds-experiment-001 (A/B design) ==")
    from scipy.stats import norm

    p1, mde_rel, alpha, power = 0.114, 0.05, 0.05, 0.80
    p2 = p1 * (1 + mde_rel)
    z_a, z_b = norm.ppf(1 - alpha / 2), norm.ppf(power)
    n = (z_a + z_b) ** 2 * (p1 * (1 - p1) + p2 * (1 - p2)) / (p2 - p1) ** 2
    daily = 12_000
    print(f"  baseline p={p1}, target p={p2:.5f}, absolute MDE={p2 - p1:.5f}")
    print(f"  -> n per arm: {n:,.1f}  (round up: {int(np.ceil(n)):,})")
    print(f"  -> total: {2 * n:,.0f}; at {daily:,}/day -> {2 * n / daily:.2f} days")
    print(f"  -> nearest whole week at or above that: "
          f"{7 * int(np.ceil(2 * n / daily / 7))} days")
    # Pooled-variance variant, which is the other defensible formula.
    p_bar = (p1 + p2) / 2
    n_pooled = ((z_a * np.sqrt(2 * p_bar * (1 - p_bar))
                 + z_b * np.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2 / (p2 - p1) ** 2)
    print(f"  -> pooled-variance formula gives {n_pooled:,.0f} per arm "
          f"({100 * abs(n_pooled - n) / n:.1f}% apart -> tolerance must cover both)")


def causal_expectations() -> None:
    print("\n== ds-causal-001 (Simpson's paradox) ==")
    df = pd.read_csv(DATA / "ds/admissions.csv")

    summary = (
        df.groupby(["department", "gender"])
        .agg(applicants=("admitted", "size"), admitted=("admitted", "sum"))
        .reset_index()
        .sort_values(["department", "gender"])
    )
    out = TASKS / "ds-causal-001" / "admissions_summary.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    summary.to_csv(out, index=False)
    print(f"  wrote {out.relative_to(ROOT)}")

    pooled = df.groupby("gender")["admitted"].agg(["mean", "size"])
    print(pooled.to_string())
    pooled_gap = pooled.loc["female", "mean"] - pooled.loc["male", "mean"]
    print(f"  pooled female-male gap: {pooled_gap:+.4f}")

    per_dept = df.groupby(["department", "gender"])["admitted"].agg(["mean", "size"]).unstack()
    print(per_dept.to_string())

    # Department-weighted (standardised to the overall application mix).
    weights = df.groupby("department").size() / len(df)
    rates = df.groupby(["department", "gender"])["admitted"].mean().unstack()
    adjusted = (rates.mul(weights, axis=0)).sum()
    print(f"  adjusted rates: female={adjusted['female']:.4f} male={adjusted['male']:.4f}")
    print(f"  -> adjusted female-male gap: {adjusted['female'] - adjusted['male']:+.4f}")
    n_dept_favour_female = int((rates["female"] > rates["male"]).sum())
    print(f"  -> departments where women admitted at a higher rate: {n_dept_favour_female}/4")


def threshold_expectations() -> None:
    print("\n== mle-threshold-001 (cost-sensitive threshold) ==")
    df = pd.read_csv(DATA / "mle/fraud_scores.csv")
    y, s = df["y_true"].to_numpy(), df["y_score"].to_numpy()
    review_cost, missed_cost = 8.0, 120.0

    grid = np.round(np.arange(0.0, 1.0005, 0.005), 4)
    costs = []
    for t in grid:
        flagged = s >= t
        cost = review_cost * flagged.sum() + missed_cost * ((y == 1) & ~flagged).sum()
        costs.append(cost)
    costs = np.array(costs)
    best = int(np.argmin(costs))
    per_1000 = costs[best] / len(df) * 1000
    flagged = s >= grid[best]
    print(f"  n={len(df)}, positives={y.sum()} ({y.mean():.3%})")
    print(f"  -> optimal threshold: {grid[best]:.3f}")
    print(f"  -> total cost at optimum: ${costs[best]:,.2f}")
    print(f"  -> cost per 1000 transactions: ${per_1000:,.2f}")
    print(f"  -> flagged: {flagged.sum()} ({flagged.mean():.2%}), "
          f"recall: {((y == 1) & flagged).sum() / y.sum():.3f}")
    naive = review_cost * (s >= 0.5).sum() + missed_cost * ((y == 1) & (s < 0.5)).sum()
    print(f"  -> cost at naive 0.5 threshold: ${naive:,.2f} "
          f"(saving: ${naive - costs[best]:,.2f})")
    # Flat region check: how wide is the near-optimal band?
    near = grid[costs <= costs[best] * 1.02]
    print(f"  -> thresholds within 2% of optimal cost: {near.min():.3f}..{near.max():.3f}")


def drift_expectations() -> None:
    print("\n== mle-drift-001 (PSI) ==")
    ref = pd.read_csv(DATA / "mle/drift_reference.csv")
    prod = pd.read_csv(DATA / "mle/drift_production.csv")

    def psi(a: np.ndarray, b: np.ndarray, bins: int = 10) -> float:
        edges = np.quantile(a, np.linspace(0, 1, bins + 1))
        edges[0], edges[-1] = -np.inf, np.inf
        ca = np.histogram(a, bins=edges)[0] / len(a)
        cb = np.histogram(b, bins=edges)[0] / len(b)
        eps = 1e-6
        ca, cb = np.clip(ca, eps, None), np.clip(cb, eps, None)
        return float(((cb - ca) * np.log(cb / ca)).sum())

    for col in ref.columns:
        value = psi(ref[col].to_numpy(), prod[col].to_numpy())
        action = ("retrain" if value > 0.25 else "monitor" if value >= 0.1 else "no_action")
        print(f"  {col:22s} PSI={value:.4f}  -> {action}")


def featpipe_expectations() -> None:
    print("\n== mle-featpipe-001 (baseline to beat) ==")
    train = pd.read_csv(DATA / "mle/churn_train.csv")
    test = pd.read_csv(DATA / "mle/churn_test.csv")
    num = ["tenure_months", "monthly_charges", "support_tickets"]

    baseline = make_pipeline(
        SimpleImputer(strategy="median"), StandardScaler(),
        LogisticRegression(max_iter=1000),
    )
    baseline.fit(train[num], train["churned"])
    auc = roc_auc_score(test["churned"], baseline.predict_proba(test[num])[:, 1])
    print(f"  numeric-only logistic baseline AUC: {auc:.4f}")

    full = pd.get_dummies(pd.concat([train, test]).drop(columns=["churned"]),
                          columns=["contract", "region"])
    xtr, xte = full.iloc[: len(train)], full.iloc[len(train):]
    strong = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                           LogisticRegression(max_iter=1000))
    strong.fit(xtr, train["churned"])
    auc2 = roc_auc_score(test["churned"], strong.predict_proba(xte)[:, 1])
    print(f"  with one-hot categoricals:          {auc2:.4f}  (+{auc2 - auc:.4f})")
    print(f"  -> suggested pass bar: AUC >= {auc + 0.02:.3f}")


def main() -> None:
    if not (DATA / "ds/shop.sqlite").exists():
        sys.exit("Run `craftbench data build` first.")
    sql_expectations()
    experiment_expectations()
    stats_expectations()
    causal_expectations()
    threshold_expectations()
    drift_expectations()
    featpipe_expectations()


if __name__ == "__main__":
    main()
