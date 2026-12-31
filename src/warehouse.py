"""Run from the repository root. No external database is required for local analysis."""

import argparse
import csv
import hashlib
import json
import os
import re
from pathlib import Path
from shutil import copyfileobj
from urllib.request import urlopen
from zipfile import ZipFile

import duckdb

RAW = Path("data/raw")
ARCHIVE = RAW / "olist.zip"
URL = "https://www.kaggle.com/api/v1/datasets/download/olistbr/brazilian-ecommerce"
DIGEST = "967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784"
TABLES = {
    "customers": ("olist_customers_dataset.csv", 99441),
    "geolocation": ("olist_geolocation_dataset.csv", 1000163),
    "items": ("olist_order_items_dataset.csv", 112650),
    "payments": ("olist_order_payments_dataset.csv", 103886),
    "reviews": ("olist_order_reviews_dataset.csv", 99224),
    "orders": ("olist_orders_dataset.csv", 99441),
    "products": ("olist_products_dataset.csv", 32951),
    "sellers": ("olist_sellers_dataset.csv", 3095),
    "translations": ("product_category_name_translation.csv", 71),
}
SQL = sorted(Path("sql").glob("0*.sql"))
DB = Path("data/olist.duckdb")


def unpack():
    RAW.mkdir(parents=True, exist_ok=True)
    path = ARCHIVE if ARCHIVE.exists() else RAW / "olist.part"
    if path != ARCHIVE:
        print("Downloading Olist...", flush=True)
        with urlopen(URL, timeout=120) as src, path.open("wb") as dst:
            copyfileobj(src, dst)
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != DIGEST:
            raise ValueError(
                "Olist checksum mismatch. Check data/raw/olist.zip against the README."
            )
    if path != ARCHIVE:
        path.replace(ARCHIVE)
    with ZipFile(ARCHIVE) as z:
        for filename, _ in TABLES.values():
            with z.open(filename) as stream, (RAW / filename).open("wb") as out:
                copyfileobj(stream, out)


def sql_type(col):
    if col in {"price", "freight_value", "payment_value"}:
        return "DECIMAL(14,2)"
    if col in {"geolocation_lat", "geolocation_lng"}:
        return "DOUBLE PRECISION"
    if col.endswith(("_timestamp", "_date", "_at")):
        return "TIMESTAMP"
    if col.endswith(
        ("_cm", "_qty", "_lenght", "_g", "_installments", "_sequential", "_score", "_item_id")
    ):
        return "INTEGER"
    return "VARCHAR"


def schema(filename):
    with (RAW / filename).open(encoding="utf-8-sig", newline="") as f:
        headers = next(csv.reader(f))
    if not all(re.fullmatch("[a-z_]+", name) for name in headers):
        raise ValueError("Unexpected CSV column")
    return ", ".join(f"{name} {sql_type(name)}" for name in headers)


def build(conn, pg=False):
    for table, (filename, n) in TABLES.items():
        conn.execute(f"CREATE TABLE {table} ({schema(filename)})")
        if pg:
            with (
                conn.cursor().copy(f"COPY {table} FROM STDIN WITH (FORMAT CSV,HEADER)") as dst,
                (RAW / filename).open("rb") as src,
            ):
                while block := src.read(1024 * 1024):
                    dst.write(block)
        else:
            conn.execute(f"""COPY {table} FROM '{(RAW / filename).as_posix()}'
                          (FORMAT CSV,HEADER true, DELIMITER ',', QUOTE '"', ESCAPE '"', AUTO_DETECT false)""")
        if conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != n:
            raise ValueError(f"Row count mismatch in {table}")
        if pg:
            conn.execute(f"ANALYZE {table}")
    for table, keys in {
        "orders": "order_id",
        "customers": "customer_id",
        "products": "product_id",
        "sellers": "seller_id",
        "items": "order_id,order_item_id",
        "translations": "product_category_name",
    }.items():
        conn.execute(f"ALTER TABLE {table} ADD PRIMARY KEY ({keys})")
    if len(SQL) != 3:
        raise RuntimeError("Run from the project root with all three SQL files")
    for file in SQL:
        conn.execute(file.read_text(encoding="utf8"))
    conn.execute("ALTER TABLE facts ADD PRIMARY KEY (order_id)")
    conn.execute("ALTER TABLE customers_rfm ADD PRIMARY KEY (buyer)")
    count, late, gmv, buyers = conn.execute(
        "SELECT count(*),sum(late),sum(gmv),count(distinct buyer) FROM facts"
    ).fetchone()
    line_gmv = conn.execute(
        "SELECT sum(i.price) FROM items i JOIN facts f ON i.order_id=f.order_id"
    ).fetchone()[0]
    units = conn.execute("SELECT count(*) FROM order_lines").fetchone()[0]
    if gmv != line_gmv or units != TABLES["items"][1] or not 0 < late < count:
        raise ValueError("Check joins, item counts, GMV reconciliation or delay labels")
    if conn.execute("SELECT sum(frequency) FROM customers_rfm").fetchone()[0] != count:
        raise ValueError("RFM order count mismatch")
    return {
        "source_counts": {k: v[1] for k, v in TABLES.items()},
        "orders": int(count),
        "late": int(late),
        "gmv": float(gmv),
        "buyers": int(buyers),
        "excluded": 99441 - int(count),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--postgres", metavar="NEW_SCHEMA", help="Also load a new PostgreSQL schema using OLIST_DSN"
    )
    args = parser.parse_args()
    if args.postgres and (
        not re.fullmatch("[a-z][a-z0-9_]{0,40}", args.postgres) or not os.getenv("OLIST_DSN")
    ):
        parser.error("Set OLIST_DSN and provide a new lowercase schema name")
    unpack()
    Path("reports").mkdir(exist_ok=True)
    temp = DB.with_suffix(".building")
    if temp.exists():
        temp.unlink()
    with duckdb.connect(str(temp), config={"threads": 2, "memory_limit": "1400MB"}) as conn:
        result = build(conn)
    temp.replace(DB)
    if args.postgres:
        import psycopg

        with psycopg.connect(os.environ["OLIST_DSN"]) as pg:
            pg.execute(f"CREATE SCHEMA {args.postgres}")
            pg.execute(f"SET LOCAL search_path TO {args.postgres}")
            if build(pg, True) != result:
                raise ValueError("PostgreSQL and DuckDB totals disagree")
            print("PostgreSQL totals reconciled", pg.info.server_version)
    Path("reports/audit.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()
