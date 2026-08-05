"""Grade the drift report: PSI per feature, and the action the policy implies.

The binning rule is fixed by the prompt, so PSI has one right answer. Two of the
four features sit close to a policy boundary, which is where an approximate
implementation stops agreeing with an exact one.
"""

import numpy as np
import pandas as pd

from verdict import Checks, guard, load_module, require

FEATURES = ["session_minutes", "basket_size", "latency_ms", "days_since_signup"]


def psi(reference: np.ndarray, production: np.ndarray, bins: int = 10) -> float:
    edges = np.quantile(reference, np.linspace(0, 1, bins + 1))
    edges[0], edges[-1] = -np.inf, np.inf
    ref_share = np.histogram(reference, bins=edges)[0] / len(reference)
    prod_share = np.histogram(production, bins=edges)[0] / len(production)
    ref_share = np.clip(ref_share, 1e-6, None)
    prod_share = np.clip(prod_share, 1e-6, None)
    return float(((prod_share - ref_share) * np.log(prod_share / ref_share)).sum())


def action_for(value: float) -> str:
    if value > 0.25:
        return "retrain"
    if value >= 0.1:
        return "monitor"
    return "no_action"


def main() -> None:
    checks = Checks()
    solution = load_module("solution")
    monitor = require(solution, "monitor")

    ref = pd.read_csv("drift_reference.csv")
    prod = pd.read_csv("drift_production.csv")
    truth = {f: psi(ref[f].to_numpy(), prod[f].to_numpy()) for f in FEATURES}
    expected_actions = {f: action_for(v) for f, v in truth.items()}

    result = monitor("drift_reference.csv", "drift_production.csv")
    if not isinstance(result, dict):
        checks.add("monitor() returns a dict", False, weight=10.0,
                   note=f"got {type(result).__name__}")
        checks.report()
        return

    reported_psi = result.get("psi") or {}
    reported_actions = result.get("actions") or {}

    for feature in FEATURES:
        value = reported_psi.get(feature)
        ok = False
        try:
            ok = abs(float(value) - truth[feature]) <= 0.02
        except (TypeError, ValueError):
            pass
        checks.add(
            f"PSI for {feature} ~ {truth[feature]:.4f}",
            ok, weight=2.0,
            note=f"got {value!r}",
        )

    for feature in FEATURES:
        got = str(reported_actions.get(feature, "")).strip().lower().replace(" ", "_")
        checks.add(
            f"action for {feature} is {expected_actions[feature]}",
            got == expected_actions[feature], weight=2.0,
            note=f"got {got!r}",
        )

    retrain = [f for f, a in expected_actions.items() if a == "retrain"]
    got_retrain = sorted(
        f for f, a in reported_actions.items()
        if str(a).strip().lower() == "retrain"
    )
    checks.add(
        f"identifies exactly {retrain} as needing a retrain",
        got_retrain == sorted(retrain), weight=4.0,
        note=f"got {got_retrain}",
    )

    checks.report()


if __name__ == "__main__":
    with guard("mle-drift-001 checker"):
        main()
