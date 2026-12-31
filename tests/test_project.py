import base64
import gzip
import json
import unittest
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from src.model import NAMES, features, metrics, partitions
from src.score import score
from src.warehouse import DB

R = Path("reports")


def report(name):
    return pd.read_csv(R / (name + ".csv"))


class AggregateTests(unittest.TestCase):
    def test_order_grain(self):
        for key in ("operations", "monthly", "states", "categories"):
            data = report(key)
            self.assertEqual(data.orders.sum(), 96470)
            self.assertEqual(data.delays.sum(), 6534)
            self.assertAlmostEqual(data.gmv.sum(), 13220248.93, places=2)
            self.assertAlmostEqual(data.delayed_gmv.sum(), 985924.34, places=2)

    def test_rfm(self):
        s = report("segments")
        self.assertEqual(s.buyers.sum(), 93350)
        self.assertEqual(s.orders.sum(), 96470)
        self.assertEqual(s[s.segment.str.endswith("repeat")].buyers.sum(), 2801)

    def test_cohort_zeros_and_censoring(self):
        cohorts = report("cohorts")
        self.assertTrue(cohorts.retention.between(0, 1).all())
        self.assertEqual(cohorts[cohorts.age == 0].buyers.sum(), 93350)
        for month, g in cohorts.groupby("cohort"):
            self.assertEqual(
                g.age.tolist(), list(range((pd.Period("2018-08") - pd.Period(month)).n + 1))
            )
            self.assertEqual(g.iloc[0].retention, 1)
            np.testing.assert_allclose(g.buyers / g.original, g.retention)

    def test_seller_threshold(self):
        sellers = report("sellers")
        self.assertTrue(sellers.orders.ge(100).all())
        self.assertTrue(sellers.late_rate.is_monotonic_decreasing)
        self.assertTrue(sellers.seller.is_unique)

    def test_policy_lock(self):
        all_models = report("metrics")
        choice = json.loads((R / "model.json").read_text())["selected"]
        winner = all_models.query("split=='validation'").nlargest(1, "average_precision").iloc[0]
        self.assertEqual(choice, winner.model)
        selected = all_models[(all_models.split == "test") & (all_models.model == choice)].iloc[0]
        row = report("capacity").query("reach==10").iloc[0]
        self.assertEqual(row.caught, selected.caught)
        self.assertAlmostEqual(row.precision / selected.base_rate, selected.lift10)

    def test_capacity(self):
        c = report("capacity")
        self.assertTrue(c.flagged.is_monotonic_increasing)
        self.assertTrue(c.caught.is_monotonic_increasing)
        self.assertEqual(c.iloc[-1].flagged, 18603)
        self.assertEqual(c.iloc[-1].caught, 672)
        self.assertAlmostEqual(c.iloc[-1].recall, 1.0)
        np.testing.assert_allclose(c.precision, c.caught / c.flagged)

    def test_explanations(self):
        ex = report("explanations")
        self.assertTrue(ex.mean_abs_shap.ge(0).all())
        for _, g in ex.groupby("model"):
            self.assertEqual(set(g.feature), set(NAMES))

    def test_dashboard_is_portable(self):
        html = (R / "dashboard.html").read_text(encoding="utf8")
        for token in (
            "__DATA__",
            "<script src=",
            "customer_unique_id",
            "order_id",
            "review_comment_message",
        ):
            self.assertNotIn(token, html)

    def test_embedded_snapshot(self):
        tables = json.loads(next(Path("powerbi").rglob("model.bim")).read_text())["model"]["tables"]
        for table, name in zip(tables, ["operations", "segments", "capacity"], strict=True):
            token = table["partitions"][0]["source"]["expression"][1].split('"')[1]
            data = json.loads(gzip.decompress(base64.b64decode(token)))
            self.assertEqual(len(data), len(report(name)))
            self.assertEqual(set(data[0]), {c["name"] for c in table["columns"]})
            if name == "operations":
                self.assertEqual(sum(row["orders"] for row in data), 96470)

    def test_metrics_example(self):
        y = np.array([1, 0] * 5)
        p = np.linspace(0.95, 0.05, 10)
        self.assertEqual(metrics(y, p)["lift10"], 2)
        with self.assertRaises(ValueError):
            metrics(y, p * 2)

    def test_schema_rejects_outcome(self):
        raw = pd.read_csv("examples/orders.csv")
        with self.assertRaises(ValueError):
            score(raw.assign(late=1))
        self.assertEqual(features(raw).columns.tolist(), NAMES)
        pd.testing.assert_frame_equal(
            features(raw), features(raw.assign(late=1, arrived="2018-02-01", review=1))
        )

    def test_time_boundaries(self):
        dates = pd.to_datetime(
            ["2018-01-31", "2018-02-01", "2018-03-01", "2018-04-30", "2018-05-01", "2018-06-01"]
        )
        data = pd.DataFrame({"purchased": dates, "arrived": dates + pd.Timedelta(days=1)})
        data.loc[3, "arrived"] = pd.Timestamp("2018-06-02")
        splits = partitions(data)
        self.assertEqual([list(data.index[v]) for v in splits.values()], [[0], [2], [5]])


@unittest.skipUnless(DB.exists(), "Rebuild local warehouse first")
class WarehouseTests(unittest.TestCase):
    def test_labels(self):
        with duckdb.connect(str(DB), read_only=True) as db:
            self.assertEqual(
                db.sql(
                    "SELECT count(*) FROM facts WHERE late <> CAST(CAST(arrived AS DATE)>CAST(promised AS DATE) AS INT)"
                ).fetchone()[0],
                0,
            )
            self.assertGreater(
                db.sql(
                    "SELECT count(*) FROM facts WHERE CAST(arrived AS DATE)=CAST(promised AS DATE) AND late=0"
                ).fetchone()[0],
                0,
            )

    def test_join(self):
        with duckdb.connect(str(DB), read_only=True) as db:
            self.assertEqual(
                db.sql("SELECT count(distinct order_id) FROM facts").fetchone()[0], 96470
            )
            self.assertEqual(db.sql("SELECT count(*) FROM order_lines").fetchone()[0], 112650)
            self.assertEqual(
                db.sql(
                    "SELECT count(*) FROM facts WHERE seller_count>1 AND seller IS NOT NULL"
                ).fetchone()[0],
                0,
            )

    @unittest.skipUnless(Path("models/delay.joblib").exists(), "Train first")
    def test_scoring(self):
        result = score(pd.read_csv("examples/orders.csv"))
        self.assertTrue(result.risk_score.between(0, 1).all())
        self.assertTrue(result.risk_score.is_monotonic_decreasing)


if __name__ == "__main__":
    unittest.main()
