"""Purchase-time prediction with time-separated model choice and holdout evaluation."""

import json
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBClassifier

from .analytics import save
from .warehouse import DB

NUMERIC = [
    "promise_days",
    "distance_km",
    "km_per_day",
    "freight",
    "gmv",
    "freight_share",
    "units",
    "seller_count",
    "grams",
    "volume",
    "interstate",
    "month",
    "weekday",
    "hour",
]
CATEGORICAL = ["state", "category"]
NAMES = NUMERIC + CATEGORICAL
SEED = 42


def features(frame):
    x = frame[
        [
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
    ].copy()
    when = pd.to_datetime(frame.purchased)
    x["month"] = when.dt.month
    x["weekday"] = when.dt.weekday
    x["hour"] = when.dt.hour
    x["km_per_day"] = x.distance_km / x.promise_days.clip(lower=1)
    x["freight_share"] = x.freight / (x.gmv + x.freight).clip(lower=0.01)
    return x[NAMES]


def partitions(frame):
    p = frame.purchased
    return {
        "train": (p < "2018-02-01") & (frame.arrived < "2018-03-01"),
        "validation": (p >= "2018-03-01") & (p < "2018-05-01") & (frame.arrived < "2018-06-01"),
        "test": (p >= "2018-06-01") & (p < "2018-09-01"),
    }


def rank(scores):
    return np.argsort(-np.asarray(scores), kind="stable")


def metrics(y, p):
    y = np.asarray(y)
    if not np.isfinite(p).all() or (p < 0).any() or (p > 1).any():
        raise ValueError("Expected finite probabilities")
    k = int(np.ceil(0.10 * len(y)))
    hits = int(y[rank(p)[:k]].sum())
    return {
        "orders": len(y),
        "delays": int(y.sum()),
        "base_rate": y.mean(),
        "average_precision": average_precision_score(y, p),
        "roc_auc": roc_auc_score(y, p),
        "brier": brier_score_loss(y, p),
        "flagged": k,
        "caught": hits,
        "precision10": hits / k,
        "recall10": hits / y.sum(),
        "lift10": hits / k / y.mean(),
    }


def explain(models, X, names, background):
    import shap

    sample = X[np.random.default_rng(SEED).choice(len(X), min(2000, len(X)), replace=False)]
    # Combine category dummy contributions BEFORE taking absolute magnitudes.
    groups = [
        next((key for key in CATEGORICAL if name.startswith(key + "_")), name) for name in names
    ]
    base = background[np.random.default_rng(SEED).choice(len(background), 100, replace=False)]
    rows = []
    for label, model in models.items():
        explainer = (
            shap.TreeExplainer(model) if label == "XGBoost" else shap.LinearExplainer(model, base)
        )
        values = explainer.shap_values(sample)
        logits = values.sum(axis=1) + explainer.expected_value
        np.testing.assert_allclose(
            1 / (1 + np.exp(-logits)), model.predict_proba(sample)[:, 1], atol=1e-5
        )
        totals = pd.DataFrame(values, columns=groups).T.groupby(level=0).sum().T
        table = (
            totals.abs().mean().sort_values(ascending=False).rename("mean_abs_shap").reset_index()
        )
        table.columns = ["feature", "mean_abs_shap"]
        rows.append(table.assign(model=label))
    save(pd.concat(rows), "explanations")


def main():
    with duckdb.connect(str(DB), read_only=True) as db:
        frame = db.sql("SELECT * FROM facts ORDER BY purchased, order_id").df()
    split = partitions(frame)
    raw = features(frame)
    encoder = ColumnTransformer(
        [
            ("num", make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), NUMERIC),
            (
                "cat",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False, dtype=np.float32),
                CATEGORICAL,
            ),
        ],
        verbose_feature_names_out=False,
    )
    encoder.fit(raw.loc[split["train"]])
    X = {s: encoder.transform(raw.loc[m]).astype("float32") for s, m in split.items()}
    y = {s: frame.loc[m, "late"].to_numpy() for s, m in split.items()}
    models = {
        "Logistic regression": LogisticRegression(max_iter=700, C=0.2, random_state=SEED),
        "XGBoost": XGBClassifier(
            n_estimators=200,
            max_depth=5,
            learning_rate=0.055,
            subsample=0.85,
            min_child_weight=8,
            colsample_bytree=0.85,
            reg_lambda=6,
            n_jobs=4,
            random_state=SEED,
        ),
    }
    for clf in models.values():
        clf.fit(X["train"], y["train"])
    rows = []
    for s in ("validation", "test"):
        scores = {name: clf.predict_proba(X[s])[:, 1] for name, clf in models.items()}
        scores["Constant"] = np.full(len(y[s]), y["train"].mean())
        for name, p in scores.items():
            result = metrics(y[s], p)
            if name == "Constant":
                # No meaningful ranking. Report expected precision and recall under random ties.
                result.update(
                    precision10=result["base_rate"],
                    lift10=1.0,
                    recall10=result["flagged"] / len(p),
                    caught=result["flagged"] * result["base_rate"],
                )
            rows.append(dict(split=s, model=name, **result))
        if s == "validation":
            winner = max(
                (r for r in rows if r["model"] in models), key=lambda r: r["average_precision"]
            )["model"]
    table = pd.DataFrame(rows)
    save(table, "metrics")
    p = scores[winner]
    holdout = frame.loc[split["test"], ["order_id", "state", "purchased", "gmv", "late"]].copy()
    holdout["risk"] = p
    holdout = holdout.iloc[rank(p)].reset_index(drop=True)
    holdout.to_csv("data/review_queue.csv", index=False)
    bands = []
    for pct in range(5, 101, 5):
        top = holdout.iloc[: int(np.ceil(len(p) * pct / 100))]
        caught = int(top.late.sum())
        bands.append(
            {
                "reach": pct,
                "flagged": len(top),
                "caught": caught,
                "precision": caught / len(top),
                "recall": caught / holdout.late.sum(),
                "gmv": top.gmv.sum(),
                "delayed_gmv": top.loc[top.late == 1, "gmv"].sum(),
            }
        )
    save(pd.DataFrame(bands), "capacity")
    explain(models, X["test"], encoder.get_feature_names_out(), X["train"])
    Path("models").mkdir(exist_ok=True)
    joblib.dump((encoder, models[winner]), "models/delay.joblib")
    metadata = {
        "selected": winner,
        "counts": {k: len(v) for k, v in y.items()},
        "excluded": len(frame) - sum(map(len, y.values())),
        "features": NAMES,
        "seed": SEED,
    }
    Path("reports/model.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print(metadata)
    print(table.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
