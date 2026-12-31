# E-Commerce Delivery Delay Prediction & Customer Analytics

**Which orders should an operations team check first if it can review only 10% of purchases?**

On 18,603 held-out orders, a purchase-time risk model flagged **146 of 672 late deliveries** in its top 1,861 orders. That is **21.73% recall at 10% review capacity**, or **2.17×** the expected yield of random review.

![Olist delivery trends and delay capture across review capacity levels](reports/overview.png)

[Analysis notebook](notebooks/delivery_analysis.ipynb) · [Offline dashboard](reports/dashboard.html) · [Power BI project](powerbi/Delivery.pbip) · [Model results](reports/metrics.csv)

## Explore the results

Download or clone this repository and open **`reports/dashboard.html`** in a browser. All data for the dashboard is embedded locally. GitHub displays the HTML source, so open the downloaded file for the interactive version.

| View | What to try |
|---|---|
| Operations | Filter by destination state and purchase year. Compare the delay rate with the number of late deliveries and export the filtered rows. The seller and category watchlists cover the full period. |
| Customers | Compare ratings and five customer segments. Inspect monthly cohort activity. A dash means that the month falls outside the data window. |
| Delay risk | Change review capacity from 5% to 100%. Compare precision, recall and the value of late orders captured by the queue. |

For Power BI Desktop, keep the [powerbi folder](powerbi) intact, open **Delivery.pbip** and choose Refresh to import the embedded aggregate snapshots. The three report pages cover delivery performance, customer segments and review capacity. The [semantic model](powerbi/Delivery.SemanticModel/model.bim) includes Power Query M and 16 DAX measures. Each page uses its own aggregate table to avoid joining incompatible levels of detail. Regenerate the snapshots with `python -m src.powerbi` after an analysis rebuild.

The report definitions passed Microsoft JSON schema checks. The model snapshots and field references were checked separately. Rendering and DAX execution in Power BI Desktop remain unverified.

## What the data shows

| Operational question | Finding | Suggested action |
|---|---|---|
| How often were orders late? | 6,534 of 96,470 deliveries, or 6.77%. Late orders represented R$985,924 of R$13.22M in merchandise. | Use this value to size exposure. The dataset cannot establish financial loss. |
| Where should operations investigate? | São Paulo had the most late deliveries, 1,820. Rio de Janeiro had 1,495 on much lower volume. Their delay rates were 4.49% and 12.11%, respectively. | Review destination routes by both volume and rate. Compare promised lead times and seller mix before changing service targets. |
| When did delays spike? | In March 2018, 1,328 of 7,003 orders arrived late, or 18.96%. | Check the affected lanes and capacity around the spike before attributing it to any particular cause. |
| How did buyers rate their orders? | Rated late orders averaged 2.27/5 versus 4.29/5 for on-time orders. | Pilot proactive updates for at-risk buyers. A controlled experiment would be needed to estimate the effect on ratings. |
| How common were repeat purchases? | 2,801 of 93,350 buyers placed at least two eligible orders. | Compare cohorts at equal ages. Newer customers have less follow-up time. |

### From risk score to review queue

| Model | Validation AP | Test AP | Test ROC AUC | Test Brier score | Top 10% lift |
|---|---:|---:|---:|---:|---:|
| Logistic regression | **0.2415** | 0.0728 | 0.6965 | 0.0356 | 2.17× |
| XGBoost | 0.1652 | **0.0842** | **0.7520** | **0.0341** | 2.37× |
| Constant training prior | 0.1131 | 0.0361 | 0.5000 | 0.0351 | 1.00× |

**The validation decision matters.** Logistic regression won on validation average precision (AP), so it drives the review queue. XGBoost performed better on the subsequent test period. Switching models on that evidence would require another untouched evaluation period. The late rate fell from 11.31% on validation to 3.61% on test. The selected model's Brier score was slightly worse than the constant baseline. Use the scores for ranking and reassess calibration before using them as probabilities.

At 10% capacity, the simulated queue included **1,715 on-time orders** alongside 146 late ones. Start with a low-cost automated check. Doubling review capacity to 20% would identify 248 late orders at 6.66% precision. Test any intervention against a randomized holdout and track avoided delays and cost per order. These are retrospective rankings across the test period. A live system would also need a daily capacity rule.

### Data design

- **Sources.** Nine CSV files from the [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce). The pipeline verifies the archive checksum, row counts, primary keys and item-level merchandise totals.
- **Order grain.** [Order SQL](sql/01_orders.sql) aggregates items, payments and reviews separately. Each eligible order contributes one row. GMV is the sum of merchandise prices in Brazilian reais, excluding freight. Multiple reviews are averaged within each order. Missing reviews are omitted from rating averages.
- **Eligibility.** Of 99,441 purchases, 96,470 had delivered status, matching items, valid dates and a purchase before September 2018. Delivery after the promised calendar day counts as late. The model describes eventual deliveries and does not cover cancellations, lost shipments or unfinished orders.
- **Segmentation.** [Customer SQL](sql/02_customers.sql) uses the stable customer identifier. Recency is measured from 1 September 2018. Active means within 90 days, repeat means at least two orders and high-value means the upper spending quintile. Cohort retention measures return activity in a specific calendar month.
- **Accountability.** [Seller SQL](sql/03_performance.sql) requires 100 single-seller orders per seller. Multi-seller orders have only one arrival timestamp. The category watchlist requires 200 orders and separates mixed-category baskets.
- **Purchase-time inputs.** Model features include promised lead time, the basket, freight, product dimensions, order timing and approximate seller-to-buyer distance from ZIP-prefix centroids. The longest seller distance represents a multi-seller order. Missing numeric values use training medians. Geography, seller assignment and quoted shipping terms are assumed available at purchase. Actual shipment events, review scores, payments and order identifiers are excluded.
- **Time split.** Training uses 50,564 purchases through January 2018 delivered before March. Validation uses 13,711 March–April purchases delivered before June. Testing uses 18,603 June–August purchases. February and May allow time for labels to mature. These gaps and arrival cutoffs exclude 13,592 eligible orders from modelling. Very long delays may be underrepresented.
- **Explanations.** [SHAP summaries](reports/explanations.csv) use a seeded sample of 2,000 held-out orders for both models. Encoded categories are grouped before averaging absolute contributions in log-odds. The purchase promise, destination and distance per promised day lead the selected model. Feature contributions describe predictions and cannot establish causation.

## Reproduce locally

The saved dashboard and reports work without Python. For a full rebuild, run from the repository root with Python 3.12.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\rebuild.ps1
```

If the environment already exists, use the last command. Alternatively run each module using the environment's Python executable.

```bash
python -m src.warehouse
python -m src.analytics
python -m src.model
python -m src.powerbi
python -m src.dashboard
python -m src.preview
python -m unittest discover -s tests -v
```

The first step downloads the Olist archive from Kaggle. For an offline rebuild, place the unmodified archive at `data/raw/olist.zip`. Expected SHA-256 is `967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784`. If Kaggle serves a sign-in page, use the dataset page to download the original ZIP.

### PostgreSQL and DuckDB

DuckDB provides the local warehouse. The same SQL was also run on PostgreSQL 16.2 and reconciled for order counts, delays, distinct buyers and GMV. To populate a separate PostgreSQL database, set `OLIST_DSN` privately for the current process and run the following command with a new schema name.

```bash
python -m src.warehouse --postgres olist_analysis
```

The role needs permission to create a schema. PostgreSQL rolls back on a failed import or reconciliation. Existing schemas are left intact. Reporting and training read the DuckDB copy.

### Score a batch

After training, run `python -m src.score examples/orders.csv`. The [two sample orders](examples/orders.csv) are synthetic. Use the same fields and units for another batch. Distances are kilometres, weights are grams, volume is cubic centimetres and prices are BRL. The scorer writes ranked results to `data/scored_orders.csv`. Only load model files trained in a trusted environment.

### Repository layout

| Folder | Purpose |
|---|---|
| [src](src) and [sql](sql) | ETL, feature engineering, training, scoring and report generation |
| [reports](reports) | Aggregate CSVs, model metadata, static preview and offline dashboard |
| [powerbi](powerbi) and [web](web) | Editable Power BI project and dashboard template |
| [notebooks](notebooks) and [tests](tests) | Executed analysis and automated checks |
| `data/`, `models/`, `.venv/` | Local-only inputs, warehouse, review queue, fitted artifact and environment |

## Attribution

Olist and collaborators, *Brazilian E-Commerce Public Dataset by Olist*, [Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce). Data and derived aggregate snapshots are shared under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). This independent educational analysis filters, joins and aggregates the source records. Raw data and customer-level outputs are excluded from Git.
