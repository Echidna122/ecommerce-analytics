"""Rank a local batch from its purchase-time fields. Use only your own fitted artifact."""

import argparse
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .model import features

REQUIRED = [
    "order_id",
    "purchased",
    "promise_days",
    "distance_km",
    "freight",
    "gmv",
    "units",
    "seller_count",
    "grams",
    "volume",
    "interstate",
    "state",
    "category",
]


def score(frame):
    if set(frame.columns) != set(REQUIRED):
        raise ValueError("Use the purchase-time schema in examples/orders.csv")
    if frame.empty or not frame.order_id.is_unique or frame.order_id.isna().any():
        raise ValueError("Provide distinct, nonempty order IDs")
    if frame.drop(columns=["distance_km", "grams", "volume"]).isna().any().any():
        raise ValueError("Missing required purchase fields")
    if (
        not frame.interstate.isin([0, 1]).all()
        or (frame.seller_count > frame.units).any()
        or (frame.seller_count < 1).any()
    ):
        raise ValueError("Invalid seller count or interstate flag")
    for k in REQUIRED[2:-2]:
        values = frame[k].dropna()
        if not np.isfinite(values).all() or (values < 0).any():
            raise ValueError(f"Invalid {k}")
    path = Path("models/delay.joblib")
    if not path.exists():
        raise FileNotFoundError("Run python -m src.model first")
    encoder, model = joblib.load(path)
    X = encoder.transform(features(frame)).astype("float32")
    out = frame[["order_id"]].copy()
    out["risk_score"] = model.predict_proba(X)[:, 1]
    return out.sort_values("risk_score", ascending=False, kind="stable")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("csv", nargs="?", default="examples/orders.csv")
    args = parser.parse_args()
    out = score(pd.read_csv(args.csv, dtype={"order_id": str}))
    out.to_csv("data/scored_orders.csv", index=False)
    print(out.head(10).to_string(index=False))
