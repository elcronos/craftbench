"""Grade the cleaning pipeline column by column against the reference output.

Partial credit is deliberate: getting dates, currency and dedup right but
mishandling refunds is a different (and much better) outcome than returning
garbage, and a single pass/fail would hide that.
"""

import numpy as np
import pandas as pd

from verdict import Checks, guard, load_module, require

EXPECTED_COLUMNS = [
    "order_ref", "order_date", "customer", "region", "qty",
    "unit_price_usd", "amount_usd", "is_return",
]


def main() -> None:
    checks = Checks()
    solution = load_module("solution")
    clean = require(solution, "clean")

    got = clean("messy_sales.csv")
    expected = pd.read_csv("expected_clean.csv", parse_dates=["order_date"])

    if not isinstance(got, pd.DataFrame):
        checks.add("clean() returns a DataFrame", False, weight=10.0,
                   note=f"got {type(got).__name__}")
        checks.report()
        return
    checks.add("clean() returns a DataFrame", True)

    checks.add("columns are exactly the required set, in order",
               list(got.columns) == EXPECTED_COLUMNS, weight=3.0,
               note=f"got {list(got.columns)}")
    checks.add(f"row count is {len(expected)} after dedup and dropping unusable prices",
               len(got) == len(expected), weight=4.0,
               note=f"got {len(got)} rows")

    missing = [c for c in EXPECTED_COLUMNS if c not in got.columns]
    if missing:
        checks.add("all required columns present", False, weight=6.0,
                   note=f"missing {missing}")
        checks.report()
        return

    # Compare on the natural key so a dedup mistake does not scramble every column.
    merged = expected.merge(got, on="order_ref", how="inner", suffixes=("_exp", "_got"))
    coverage = len(merged) / len(expected) if len(expected) else 0.0
    checks.score_part("expected orders are present in the output", coverage, weight=4.0,
                      note=f"{len(merged)}/{len(expected)} matched by order_ref")

    if merged.empty:
        checks.report("no order_ref values matched the reference output")
        return

    def column_score(name: str, comparison) -> float:
        try:
            hits = comparison()
            return float(np.mean(hits))
        except Exception as exc:  # noqa: BLE001
            checks.add(f"{name} comparison failed", False, note=f"{type(exc).__name__}: {exc}")
            return 0.0

    checks.score_part(
        "order_date parsed from all three input formats",
        column_score("order_date", lambda: (
            pd.to_datetime(merged["order_date_got"], errors="coerce")
            == merged["order_date_exp"]
        )),
        weight=4.0,
    )
    checks.score_part(
        "region normalised to the four canonical values",
        column_score("region", lambda: merged["region_got"].astype(str).str.strip()
                     == merged["region_exp"]),
        weight=3.0,
    )
    checks.score_part(
        "customer whitespace normalised",
        column_score("customer", lambda: merged["customer_got"].astype(str).str.strip()
                     == merged["customer_exp"]),
        weight=2.0,
    )
    checks.score_part(
        "qty preserved, refunds kept negative",
        column_score("qty", lambda: pd.to_numeric(merged["qty_got"], errors="coerce")
                     == merged["qty_exp"]),
        weight=3.0,
    )
    checks.score_part(
        "unit_price_usd: symbols stripped, decimal comma handled, FX applied",
        column_score("unit_price_usd", lambda: np.isclose(
            pd.to_numeric(merged["unit_price_usd_got"], errors="coerce").astype(float),
            merged["unit_price_usd_exp"].astype(float), atol=0.011, equal_nan=True)),
        weight=6.0,
    )
    checks.score_part(
        "amount_usd = qty x unit_price_usd",
        column_score("amount_usd", lambda: np.isclose(
            pd.to_numeric(merged["amount_usd_got"], errors="coerce").astype(float),
            merged["amount_usd_exp"].astype(float), atol=0.02, equal_nan=True)),
        weight=4.0,
    )
    checks.score_part(
        "is_return flags the negative-quantity lines",
        column_score("is_return", lambda:
                     merged["is_return_got"].astype(str).str.lower().isin(["true", "1"])
                     == merged["is_return_exp"].astype(bool)),
        weight=3.0,
    )

    ordered = got.reset_index(drop=True)
    is_sorted = ordered["order_ref"].tolist() == (
        got.sort_values([c for c in ("order_date", "order_ref") if c in got.columns])
        ["order_ref"].tolist()
    )
    checks.add("output sorted by order_date then order_ref", is_sorted, weight=2.0)
    checks.add("index reset (0..n-1)", list(got.index) == list(range(len(got))), weight=1.0)

    checks.report()


if __name__ == "__main__":
    with guard("ds-wrangling-001 checker"):
        main()
