-- A buyer has a stable customer_unique_id across purchases.
-- RFM is descriptive. A repeat buyer must have at least two eligible orders.
CREATE TABLE customers_rfm AS
WITH totals AS (
    SELECT buyer, DATE '2018-09-01' - CAST(max(purchased) AS DATE) AS recency_days,
           count(*) AS frequency, sum(gmv) AS monetary
    FROM facts GROUP BY buyer
), scored AS (
    SELECT *, cume_dist() OVER (ORDER BY monetary) AS spend_percentile
    FROM totals
)
SELECT *, CASE WHEN frequency >= 2 AND recency_days <= 90 THEN 'Active repeat'
               WHEN frequency >= 2 THEN 'Lapsed repeat'
               WHEN recency_days <= 90 AND spend_percentile >= 0.8 THEN 'High-value new'
               WHEN recency_days <= 90 THEN 'Other new'
               ELSE 'Older one-time' END AS segment
FROM scored;

CREATE TABLE cohort_activity AS
WITH months AS (
    SELECT DISTINCT buyer, CAST(date_trunc('month',purchased) AS DATE) AS activity FROM facts
), joined AS (
    SELECT *, min(activity) OVER (PARTITION BY buyer) AS cohort FROM months
), counts AS (
    SELECT cohort, activity, count(*) AS buyers FROM joined GROUP BY cohort, activity
)
SELECT cohort, activity, buyers,
       CAST(12*(extract(year FROM activity)-extract(year FROM cohort))+
            extract(month FROM activity)-extract(month FROM cohort) AS INT) AS age,
       max(CASE WHEN cohort=activity THEN buyers END) OVER(PARTITION BY cohort) AS original
FROM counts;
