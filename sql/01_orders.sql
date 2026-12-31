-- Common SQL for PostgreSQL and DuckDB. Input tables use the original CSV field names.
-- Keep each one-to-many source separate until it has one row per order.
CREATE TABLE zip_points AS
SELECT geolocation_zip_code_prefix AS zip,
       avg(geolocation_lat) AS lat, avg(geolocation_lng) AS lon
FROM geolocation
WHERE geolocation_lat BETWEEN -34 AND 6 AND geolocation_lng BETWEEN -74 AND -34
GROUP BY geolocation_zip_code_prefix;
ANALYZE zip_points;

CREATE TABLE order_lines AS
SELECT i.order_id, i.order_item_id, i.seller_id, s.seller_state,
       c.customer_state AS state, c.customer_unique_id AS buyer,
       coalesce(t.product_category_name_english,p.product_category_name,'unknown') AS category,
       i.price, i.freight_value, p.product_weight_g,
       p.product_length_cm*p.product_height_cm*p.product_width_cm AS volume_cm3,
       CASE WHEN s.seller_state <> c.customer_state THEN 1 ELSE 0 END AS interstate,
       CASE WHEN a.lat IS NOT NULL AND b.lat IS NOT NULL THEN
           6371 * acos(least(1.0,greatest(-1.0,
             sin(radians(a.lat))*sin(radians(b.lat))+
             cos(radians(a.lat))*cos(radians(b.lat))*cos(radians(a.lon-b.lon)))))
       END AS distance_km
FROM items i
JOIN orders o ON o.order_id=i.order_id
JOIN customers c ON c.customer_id=o.customer_id
JOIN sellers s ON s.seller_id=i.seller_id
JOIN products p ON p.product_id=i.product_id
LEFT JOIN translations t ON t.product_category_name=p.product_category_name
LEFT JOIN zip_points a ON a.zip=s.seller_zip_code_prefix
LEFT JOIN zip_points b ON b.zip=c.customer_zip_code_prefix;
ANALYZE order_lines;

CREATE TABLE facts AS
WITH cart AS (
    SELECT order_id, min(buyer) AS buyer, min(state) AS state,
        count(*) AS units, count(DISTINCT seller_id) AS seller_count,
        CASE WHEN count(DISTINCT seller_id)=1 THEN min(seller_id) END AS seller,
        CASE WHEN count(DISTINCT category)=1 THEN min(category) ELSE 'mixed' END AS category,
        round(sum(price),2) AS gmv, round(sum(freight_value),2) AS freight,
        sum(product_weight_g) AS grams, sum(volume_cm3) AS volume,
        max(interstate) AS interstate, round(CAST(max(distance_km) AS DECIMAL(15,6)),1) AS distance_km
    FROM order_lines GROUP BY order_id
), paid AS (
    SELECT order_id, round(sum(payment_value),2) AS payments
    FROM payments GROUP BY order_id
), feedback AS (
    SELECT order_id, avg(review_score) AS review FROM reviews GROUP BY order_id
)
SELECT o.order_id, c.buyer, c.state, c.seller, c.category, c.units, c.seller_count,
       c.gmv, c.freight, c.grams, c.volume, c.interstate, c.distance_km, p.payments, r.review,
       o.order_purchase_timestamp AS purchased, o.order_estimated_delivery_date AS promised,
       o.order_delivered_customer_date AS arrived,
       CAST(o.order_estimated_delivery_date AS DATE) - CAST(o.order_purchase_timestamp AS DATE) AS promise_days,
       CAST(o.order_delivered_customer_date AS DATE) - CAST(o.order_purchase_timestamp AS DATE) AS transit_days,
       CASE WHEN CAST(o.order_delivered_customer_date AS DATE) > CAST(o.order_estimated_delivery_date AS DATE)
            THEN 1 ELSE 0 END AS late
FROM orders o JOIN cart c ON c.order_id=o.order_id
LEFT JOIN paid p ON p.order_id=o.order_id
LEFT JOIN feedback r ON r.order_id=o.order_id
WHERE o.order_status='delivered' AND o.order_delivered_customer_date >= o.order_purchase_timestamp
  AND o.order_estimated_delivery_date >= CAST(o.order_purchase_timestamp AS DATE)
  AND o.order_purchase_timestamp < TIMESTAMP '2018-09-01 00:00:00';
ANALYZE facts;
