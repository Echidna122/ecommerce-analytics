"""Export aggregate views. Restrict buyer and order IDs to the local warehouse."""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from .warehouse import DB

OUT = Path("reports")


def save(df, name):
    df.to_csv(OUT / f"{name}.csv", index=False, float_format="%.14g", lineterminator="\n")


def cohort_grid(active):
    """Fill elapsed empty months with zero. Never invent future exposure."""
    active = active.copy()
    active["cohort"] = pd.to_datetime(active.cohort).dt.to_period("M")
    end = pd.Period("2018-08", freq="M")
    rows = []
    for cohort, group in active.groupby("cohort"):
        sizes = group.set_index("age").buyers
        original = int(sizes[0])
        for age in range((end - cohort).n + 1):
            buyers = int(sizes.get(age, 0))
            rows.append((str(cohort), age, original, buyers, buyers / original))
    return pd.DataFrame(rows, columns=["cohort", "age", "original", "buyers", "retention"])


def main():
    with duckdb.connect(str(DB), read_only=True) as db:

        def query(sql):
            return db.sql(sql).df()

        monthly = query("SELECT * FROM monthly ORDER BY month_start")
        monthly.month_start = monthly.month_start.dt.strftime("%Y-%m")
        monthly.loc[
            monthly.month_start.map(lambda x: pd.Period(x, freq="M").ordinal).diff() != 1, "growth"
        ] = np.nan
        save(monthly, "monthly")
        save(
            query("""SELECT segment,count(*) AS buyers,sum(frequency) AS orders,
                         sum(monetary) AS gmv,avg(recency_days) AS recency_days
                      FROM customers_rfm GROUP BY segment ORDER BY buyers DESC"""),
            "segments",
        )
        save(cohort_grid(query("SELECT * FROM cohort_activity")), "cohorts")
        sellers = query("SELECT * FROM seller_rank ORDER BY late_rate DESC,seller")
        sellers["seller"] = "Seller " + sellers.seller.str[:7]
        save(sellers, "sellers")
        save(
            query("""SELECT late,count(*) AS orders,count(review) AS reviewed,
                         avg(review) AS rating,avg(CASE WHEN review<=2 THEN 1.0 WHEN review IS NOT NULL THEN 0 END) AS low_rating
                      FROM facts GROUP BY late ORDER BY late"""),
            "experience",
        )
        for key, filename in [("state", "states"), ("category", "categories")]:
            save(
                query(f"""SELECT {key},count(*) AS orders,sum(gmv) AS gmv,sum(late) AS delays,
                avg(late) AS late_rate,avg(review) AS rating,avg(transit_days) AS avg_days,
                sum(CASE WHEN late=1 THEN gmv ELSE 0 END) AS delayed_gmv
                FROM facts GROUP BY {key} ORDER BY orders DESC,{key}"""),
                filename,
            )
        # Only additive fields in the report cube. Rates are recomputed for each selection.
        cube = query("""SELECT strftime(purchased,'%Y-%m') AS period,state,count(*) AS orders,
            sum(gmv) AS gmv,sum(late) AS delays,
            sum(CASE WHEN late=1 THEN gmv ELSE 0 END) AS delayed_gmv,
            sum(transit_days) AS days,sum(review) AS stars,count(review) AS reviewed
            FROM facts GROUP BY 1,2 ORDER BY 1,2""").fillna(0)
        save(cube, "operations")
        print(query("SELECT count(*),sum(late), min(purchased), max(purchased) FROM facts"))
        print(query("SELECT count(*) AS repeat_buyers FROM customers_rfm WHERE frequency>=2"))
        print(monthly.tail(7).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
