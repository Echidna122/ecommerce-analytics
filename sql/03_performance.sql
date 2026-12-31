-- Multi-seller orders lack individual arrival dates. Never assign these to a single seller.
CREATE TABLE seller_rank AS
WITH volumes AS (
    SELECT seller, count(*) AS orders, sum(late) AS delays, sum(gmv) AS gmv,
           avg(late) AS late_rate, avg(review) AS rating
    FROM facts WHERE seller IS NOT NULL GROUP BY seller HAVING count(*) >= 100
)
SELECT *, dense_rank() OVER (ORDER BY late_rate DESC) AS rank_by_delay
FROM volumes;

CREATE TABLE monthly AS
WITH totals AS (
    SELECT CAST(date_trunc('month',purchased) AS DATE) AS month_start,
           count(*) AS orders, sum(gmv) AS gmv, sum(late) AS delays,
           sum(CASE WHEN late=1 THEN gmv ELSE 0 END) AS delayed_gmv,
           avg(late) AS late_rate, avg(transit_days) AS avg_days
    FROM facts GROUP BY 1
)
SELECT *, gmv / nullif(lag(gmv) OVER (ORDER BY month_start),0) - 1 AS growth
FROM totals;
