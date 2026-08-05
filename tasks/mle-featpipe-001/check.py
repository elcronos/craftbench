"""Grade the feature pipeline by what it scores on a holdout the model never sees.

The checker owns the split: it calls ``build_pipeline()`` and does the fitting
itself on the training file only, so there is no way to score well by touching
the test set. Credit scales between the numeric-only baseline and a strong
reference pipeline.
"""

import warnings

import pandas as pd
from sklearn.metrics import roc_auc_score

from verdict import Checks, guard, load_module, require

BASELINE_AUC = 0.7246   # median-imputed logistic regression on numeric columns only
STRONG_AUC = 0.7897     # same model with the categoricals one-hot encoded
PASS_BAR = 0.745

warnings.filterwarnings("ignore")


def main() -> None:
    checks = Checks()
    solution = load_module("solution")
    build_pipeline = require(solution, "build_pipeline")

    train = pd.read_csv("churn_train.csv")
    test = pd.read_csv("churn_test.csv")
    X_train, y_train = train.drop(columns=["churned"]), train["churned"]
    X_test, y_test = test.drop(columns=["churned"]), test["churned"]

    pipeline = build_pipeline()
    checks.add("build_pipeline() returns an estimator",
               hasattr(pipeline, "fit") and hasattr(pipeline, "predict_proba"),
               weight=3.0, note=f"got {type(pipeline).__name__}")

    try:
        pipeline.fit(X_train, y_train)
    except Exception as exc:  # noqa: BLE001
        checks.add("pipeline fits on the raw training frame", False, weight=10.0,
                   note=f"{type(exc).__name__}: {exc}")
        checks.report()
        return
    checks.add("pipeline fits on the raw training frame (NaNs and categoricals included)",
               True, weight=4.0)

    try:
        scores = pipeline.predict_proba(X_test)[:, 1]
    except Exception as exc:  # noqa: BLE001
        checks.add("pipeline scores the holdout frame", False, weight=8.0,
                   note=f"{type(exc).__name__}: {exc}")
        checks.report()
        return

    auc = roc_auc_score(y_test, scores)
    checks.add("pipeline scores the holdout frame", True, weight=2.0)
    checks.add(
        f"holdout AUC beats the {PASS_BAR} bar (baseline {BASELINE_AUC})",
        auc >= PASS_BAR, weight=6.0, note=f"AUC {auc:.4f}",
    )
    span = STRONG_AUC - BASELINE_AUC
    checks.score_part(
        "AUC relative to a strong reference pipeline",
        min(max((auc - BASELINE_AUC) / span, 0.0), 1.0),
        weight=5.0,
        note=f"AUC {auc:.4f} (baseline {BASELINE_AUC}, reference {STRONG_AUC})",
    )

    checks.report(f"holdout AUC {auc:.4f}")


if __name__ == "__main__":
    with guard("mle-featpipe-001 checker"):
        main()
