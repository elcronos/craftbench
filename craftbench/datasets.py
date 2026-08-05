"""Deterministic generators for the local datasets.

Everything a case needs is produced here from a fixed seed with
``numpy.random.default_rng``, whose stream NumPy guarantees across versions. No
downloads, no API keys, no dataset that quietly changes under you - which is the
only way a benchmark score from six months ago still means something.

The generated CSVs are committed. ``craftbench data build`` rebuilds the SQLite
database from them and only regenerates the CSVs with ``--force``.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .paths import data_dir, repo_root, tasks_dir

SEED = 20260704
FX = {"USD": 1.0, "EUR": 1.10, "GBP": 1.27}


def _ds(name: str) -> Path:
    p = data_dir() / name
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


# ------------------------------------------------------------------ shop data


def gen_shop(rng: np.random.Generator) -> dict[str, pd.DataFrame]:
    """A small storefront: signups, sessions and orders over ten weeks.

    Shaped so cohort retention decays at different rates per acquisition channel
    and sessions have real inactivity gaps - otherwise the SQL cases collapse to
    "GROUP BY one column".
    """
    n_users = 300
    start = datetime(2026, 1, 5)  # a Monday, so cohort weeks are unambiguous
    channels = np.array(["organic", "paid_social", "referral"])
    channel_p = np.array([0.45, 0.35, 0.20])
    # Referral users stick around; paid social churns fast.
    retention_half_life = {"organic": 3.0, "paid_social": 1.4, "referral": 5.0}

    users, events, orders = [], [], []
    event_id = order_id = 0

    for uid in range(1, n_users + 1):
        cohort_week = int(rng.integers(0, 8))
        signup = start + timedelta(days=7 * cohort_week + int(rng.integers(0, 7)))
        channel = str(rng.choice(channels, p=channel_p))
        country = str(rng.choice(["US", "GB", "DE", "BR"], p=[0.45, 0.2, 0.2, 0.15]))
        users.append({
            "user_id": uid,
            "signup_date": signup.date().isoformat(),
            "channel": channel,
            "country": country,
        })

        hl = retention_half_life[channel]
        for week in range(0, 10):
            if signup + timedelta(days=7 * week) > start + timedelta(days=7 * 10):
                break
            active_p = 0.5 ** (week / hl)
            if rng.random() > active_p:
                continue
            n_sessions = 1 + int(rng.poisson(0.8))
            for _ in range(n_sessions):
                day = signup + timedelta(days=7 * week + int(rng.integers(0, 7)))
                # A session is a burst of events with short gaps, and users come
                # back later in the day after a long gap.
                cursor = day.replace(hour=int(rng.integers(7, 21)),
                                     minute=int(rng.integers(0, 60)), second=0)
                for _ in range(1 + int(rng.poisson(2.5))):
                    event_id += 1
                    kind = str(rng.choice(
                        ["view_item", "add_to_cart", "search", "checkout"],
                        p=[0.55, 0.2, 0.18, 0.07],
                    ))
                    events.append({
                        "event_id": event_id,
                        "user_id": uid,
                        "ts": cursor.strftime("%Y-%m-%d %H:%M:%S"),
                        "event_type": kind,
                    })
                    if kind == "checkout" and rng.random() < 0.75:
                        order_id += 1
                        orders.append({
                            "order_id": order_id,
                            "user_id": uid,
                            "ts": cursor.strftime("%Y-%m-%d %H:%M:%S"),
                            "amount_usd": round(float(rng.gamma(3.0, 14.0)) + 5, 2),
                        })
                    cursor += timedelta(minutes=int(rng.integers(1, 14)))
                if rng.random() < 0.25:  # a genuine 30min+ gap -> new session
                    cursor += timedelta(minutes=int(rng.integers(35, 240)))

    return {
        "users": pd.DataFrame(users),
        "events": pd.DataFrame(events).sort_values(["user_id", "ts"]).reset_index(drop=True),
        "orders": pd.DataFrame(orders),
    }


# ---------------------------------------------------------------- messy sales


RAW_REGIONS = ["north", "  North", "NORTH", "south", "South ", "east", "EAST", "west", " West"]
CANON_REGION = {"north": "North", "south": "South", "east": "East", "west": "West"}


def gen_messy_sales(rng: np.random.Generator) -> pd.DataFrame:
    """Sales export with the failure modes every real export has.

    Three date formats, two decimal conventions, prices as strings with currency
    symbols, whitespace-variant duplicates, refunds as negative quantities, and
    missing prices. Nothing exotic - just enough that a naive `read_csv` +
    `groupby` gives a confidently wrong number.
    """
    rows = []
    base = datetime(2026, 3, 1)
    customers = ["Acme Roasters", "Northwind Cafe", "Harborlight", "Blue Kettle", "Tin Pot Co"]
    for i in range(140):
        date = base + timedelta(days=int(rng.integers(0, 60)))
        fmt = int(rng.integers(0, 3))
        date_str = [
            date.strftime("%Y-%m-%d"),
            date.strftime("%d/%m/%Y"),
            date.strftime("%B %d, %Y"),
        ][fmt]

        currency = str(rng.choice(["USD", "EUR", "GBP"], p=[0.6, 0.25, 0.15]))
        price = round(float(rng.uniform(4, 90)), 2)
        if currency == "EUR" and rng.random() < 0.6:
            price_str = f"{price:.2f}".replace(".", ",")  # European decimal comma
        elif currency == "USD" and rng.random() < 0.5:
            price_str = f"${price:,.2f}"
        else:
            price_str = f"{price:.2f}"

        qty = int(rng.integers(1, 25))
        if rng.random() < 0.08:
            qty = -qty  # refund line

        if rng.random() < 0.06:
            price_str = str(rng.choice(["N/A", "", "null"]))

        rows.append({
            "order_ref": f"SO-{4000 + i}",
            "order_date": date_str,
            "customer": str(rng.choice(customers)),
            "region": str(rng.choice(RAW_REGIONS)),
            "qty": qty,
            "unit_price": price_str,
            "currency": currency,
            "status": str(rng.choice(["shipped", "Shipped", "SHIPPED", "pending", "Pending"])),
        })

    df = pd.DataFrame(rows)
    # Duplicates: some exact, some differing only by whitespace/casing.
    dup_idx = rng.choice(len(df), size=12, replace=False)
    dups = df.iloc[dup_idx].copy()
    dups.loc[dups.index[:6], "customer"] = dups.loc[dups.index[:6], "customer"] + "  "
    return pd.concat([df, dups], ignore_index=True).sample(
        frac=1.0, random_state=7
    ).reset_index(drop=True)


def clean_sales_reference(raw: pd.DataFrame) -> pd.DataFrame:
    """Ground truth for ds-wrangling-001. The checker diffs against this."""
    df = raw.copy()
    for col in ("order_ref", "customer", "region", "unit_price", "currency", "status"):
        df[col] = df[col].astype(str).str.strip()
    # The CSV round-trips as strings; coerce so this works on both paths.
    df["qty"] = pd.to_numeric(df["qty"], errors="coerce").astype("int64")
    df["customer"] = df["customer"].str.replace(r"\s+", " ", regex=True)
    df["region"] = df["region"].str.lower().map(CANON_REGION)
    df["status"] = df["status"].str.lower()

    df = df.drop_duplicates(
        subset=["order_ref", "order_date", "customer", "region", "qty", "unit_price",
                "currency", "status"]
    )

    df["order_date"] = df["order_date"].apply(_parse_date)

    price = (
        df["unit_price"].str.replace(r"[^\d.,\-]", "", regex=True)
        .replace({"": None, "N/A": None, "null": None})
    )
    price = price.apply(_parse_price)
    df["unit_price_usd"] = (price * df["currency"].map(FX)).round(4)
    df = df[df["unit_price_usd"].notna()].copy()

    df["is_return"] = df["qty"] < 0
    df["amount_usd"] = (df["qty"] * df["unit_price_usd"]).round(2)

    out = df[["order_ref", "order_date", "customer", "region", "qty", "unit_price_usd",
              "amount_usd", "is_return"]]
    return out.sort_values(["order_date", "order_ref"]).reset_index(drop=True)


def _parse_date(value: str):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%B %d, %Y"):
        try:
            return pd.Timestamp(datetime.strptime(str(value).strip(), fmt))
        except ValueError:
            continue
    return pd.NaT


def _parse_price(value):
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return np.nan
    s = str(value).strip()
    if not s:
        return np.nan
    if "," in s and "." not in s:  # European decimal comma
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return np.nan


# ------------------------------------------------------- stats / causal data


def gen_admissions(rng: np.random.Generator) -> pd.DataFrame:
    """Simpson's paradox, with departments as the confounder.

    Women apply disproportionately to the two selective departments, so the
    pooled rate favours men while every department-level rate favours women.
    """
    spec = [
        # dept, acceptance rate, n_male, n_female
        ("A", 0.72, 320, 60),
        ("B", 0.66, 280, 45),
        ("C", 0.34, 90, 300),
        ("D", 0.28, 70, 340),
    ]
    rows = []
    for dept, rate, n_m, n_f in spec:
        for gender, n in (("male", n_m), ("female", n_f)):
            # Within a department women are admitted slightly more often.
            p = rate * (1.06 if gender == "female" else 1.0)
            admits = rng.binomial(1, min(p, 0.97), size=n)
            for a in admits:
                rows.append({"department": dept, "gender": gender, "admitted": int(a)})
    df = pd.DataFrame(rows)
    return df.sample(frac=1.0, random_state=11).reset_index(drop=True)


def gen_trial_measurements(rng: np.random.Generator) -> pd.DataFrame:
    """Paired pre/post readings on 12 endpoints, heavy-tailed and mostly null.

    Tuned so the statistics matter rather than decorate: eight endpoints have
    non-normal paired differences, six clear p < 0.05 uncorrected, and only three
    survive Benjamini-Hochberg. One of the six (E04) has no effect at all - it is
    the false positive that twelve uncorrected comparisons are expected to
    produce, and the reason the correction is not optional.
    """
    n = 40
    rows = []
    for metric in range(1, 13):
        shift = {3: 0.85, 9: 0.70, 5: 0.33, 11: 0.30, 7: 0.26}.get(metric, 0.0)
        pre = rng.lognormal(mean=1.0, sigma=0.6, size=n)
        post = pre * np.exp(rng.normal(loc=shift * 0.35, scale=0.25, size=n))
        for i in range(n):
            rows.append({
                "subject_id": i + 1,
                "endpoint": f"E{metric:02d}",
                "pre": round(float(pre[i]), 4),
                "post": round(float(post[i]), 4),
            })
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ ML data


def gen_churn(rng: np.random.Generator) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Tabular churn with categoricals, missingness and one strong interaction.

    The interaction (tenure x contract type) is what separates a pipeline that
    handles categoricals properly from one that drops them.
    """
    def make(n: int, seed_shift: int) -> pd.DataFrame:
        r = np.random.default_rng(SEED + seed_shift)
        tenure = r.integers(1, 72, size=n)
        contract = r.choice(["month", "one_year", "two_year"], size=n, p=[0.55, 0.28, 0.17])
        monthly = np.round(r.normal(70, 25, size=n).clip(15, 160), 2)
        support = r.poisson(1.2, size=n)
        region = r.choice(["north", "south", "east", "west"], size=n)

        logit = (
            -0.9
            - 0.035 * tenure
            + 0.9 * (contract == "month")
            - 0.6 * (contract == "two_year")
            + 0.012 * (monthly - 70)
            + 0.28 * support
            + 0.9 * ((contract == "month") & (tenure < 12))
        )
        churn = r.binomial(1, 1 / (1 + np.exp(-logit)))

        df = pd.DataFrame({
            "tenure_months": tenure, "contract": contract, "monthly_charges": monthly,
            "support_tickets": support, "region": region, "churned": churn,
        })
        missing = r.random(n) < 0.07  # real exports have holes
        df.loc[missing, "monthly_charges"] = np.nan
        return df

    return make(1200, 1), make(400, 2)


def gen_scores(rng: np.random.Generator) -> pd.DataFrame:
    """Held-out fraud scores: 8% positives, imperfectly calibrated."""
    n = 2000
    y = rng.binomial(1, 0.08, size=n)
    score = np.where(
        y == 1,
        rng.beta(5.0, 2.6, size=n),
        rng.beta(1.8, 6.5, size=n),
    )
    return pd.DataFrame({"y_true": y, "y_score": np.round(score, 5)})


def gen_drift(rng: np.random.Generator) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reference vs production feature distributions, one per drift verdict.

    Tuned so each of the three policy bands is exercised: ``session_minutes``
    lands well past the retrain threshold, ``basket_size`` in the monitor band,
    and the other two below it. Eyeballing the histograms will not tell you which
    is which - you have to compute PSI.
    """
    n = 3000
    ref = pd.DataFrame({
        "session_minutes": rng.gamma(2.0, 4.0, size=n),
        "basket_size": rng.poisson(3.0, size=n).astype(float),
        "latency_ms": rng.normal(180, 30, size=n),
        "days_since_signup": rng.exponential(60, size=n),
    })
    prod = pd.DataFrame({
        "session_minutes": rng.gamma(2.0, 7.2, size=n),           # -> retrain
        "basket_size": rng.poisson(3.9, size=n).astype(float),    # -> monitor
        "latency_ms": rng.normal(190, 32, size=n),                # -> below threshold
        "days_since_signup": rng.exponential(66, size=n),         # -> below threshold
    })
    return ref.round(4), prod.round(4)


# ------------------------------------------------------------------- sqlite


def build_sqlite(tables: dict[str, pd.DataFrame], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    try:
        for name, df in tables.items():
            df.to_sql(name, conn, index=False)
        conn.execute("CREATE INDEX idx_events_user_ts ON events(user_id, ts)")
        conn.execute("CREATE INDEX idx_orders_user ON orders(user_id)")
        conn.commit()
    finally:
        conn.close()


# --------------------------------------------------------------------- build


def build_all(force: bool = False) -> list[str]:
    rng = np.random.default_rng(SEED)
    made: list[str] = []

    def write(df: pd.DataFrame, rel: str, **kw) -> pd.DataFrame:
        path = _ds(rel)
        if path.exists() and not force:
            made.append(f"kept     {rel}")
            return pd.read_csv(path, **kw)
        df.to_csv(path, index=False)
        made.append(f"wrote    {rel}  ({len(df)} rows)")
        return df

    shop = gen_shop(rng)
    users = write(shop["users"], "ds/users.csv")
    events = write(shop["events"], "ds/events.csv")
    orders = write(shop["orders"], "ds/orders.csv")

    raw_sales = write(gen_messy_sales(rng), "ds/messy_sales.csv", dtype=str)
    expected_clean = clean_sales_reference(raw_sales)
    exp_path = tasks_dir() / "ds-wrangling-001" / "expected_clean.csv"
    exp_path.parent.mkdir(parents=True, exist_ok=True)
    expected_clean.to_csv(exp_path, index=False)
    made.append(f"wrote    {exp_path.relative_to(repo_root())}  ({len(expected_clean)} rows)")

    write(gen_admissions(rng), "ds/admissions.csv")
    write(gen_trial_measurements(rng), "ds/trial_measurements.csv")

    train, test = gen_churn(rng)
    write(train, "mle/churn_train.csv")
    write(test, "mle/churn_test.csv")
    write(gen_scores(rng), "mle/fraud_scores.csv")

    ref, prod = gen_drift(rng)
    write(ref, "mle/drift_reference.csv")
    write(prod, "mle/drift_production.csv")

    db = _ds("ds/shop.sqlite")
    build_sqlite({"users": users, "events": events, "orders": orders}, db)
    made.append(f"built    ds/shop.sqlite  ({len(users)} users, {len(events)} events, "
                f"{len(orders)} orders)")
    return made
