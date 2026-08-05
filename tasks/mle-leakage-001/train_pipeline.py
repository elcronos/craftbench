"""Card-fraud model. Ships nightly; offline AUC 0.981, production AUC 0.62."""

import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

FEATURES = [
    "amount",
    "hour_of_day",
    "n_txns_last_24h",
    "merchant_fraud_rate",
    "chargeback_amount",
    "card_age_days",
]


def load() -> pd.DataFrame:
    df = pd.read_csv("transactions.csv", parse_dates=["booked_at"])
    return df.sort_values("booked_at").reset_index(drop=True)


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    # chargeback_amount is populated by the disputes team once a case is settled.
    df["chargeback_amount"] = df["chargeback_amount"].fillna(0.0)

    # Historical fraud rate for the merchant.
    df["merchant_fraud_rate"] = df.groupby("merchant_id")["is_fraud"].transform("mean")

    df["hour_of_day"] = df["booked_at"].dt.hour
    return df


def main() -> None:
    df = add_features(load())

    X = df[FEATURES]
    y = df["is_fraud"]

    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    X_train, X_test, y_train, y_test = train_test_split(
        X_scaled, y, test_size=0.2, random_state=42, shuffle=True
    )

    model = GradientBoostingClassifier(random_state=0)
    model.fit(X_train, y_train)

    auc = roc_auc_score(y_test, model.predict_proba(X_test)[:, 1])
    print(f"holdout AUC: {auc:.3f}")


if __name__ == "__main__":
    main()
