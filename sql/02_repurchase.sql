-- 2018 年上半年期间复购。区域由每笔订单的客户地址决定。
WITH regions(region, state_filter) AS (
    VALUES ('BR', NULL::text), ('SP', 'SP')
),
eligible_orders AS (
    -- 按下单时间取半开区间，只纳入数据快照中最终已送达的订单。
    SELECT o.order_id, c.customer_unique_id, c.customer_state
    FROM olist.orders AS o
    JOIN olist.customers AS c ON c.customer_id = o.customer_id
    WHERE o.order_purchase_timestamp >= DATE '2018-01-01'
      AND o.order_purchase_timestamp <  DATE '2018-07-01'
      AND o.order_status = 'delivered'
),
per_buyer AS (
    -- 全国计入全部订单，SP 只计该州订单。每个区域内同一位买家占一行。
    SELECT r.region, o.customer_unique_id, COUNT(DISTINCT o.order_id) AS n_orders
    FROM regions AS r
    JOIN eligible_orders AS o ON r.state_filter IS NULL OR o.customer_state = r.state_filter
    GROUP BY r.region, o.customer_unique_id
),
totals AS (
    SELECT r.region,
           COALESCE(SUM(b.n_orders), 0)::bigint AS delivered_orders,
           COUNT(b.customer_unique_id) AS buyers,
           COUNT(*) FILTER (WHERE b.n_orders >= 2) AS repeat_buyers
    FROM regions AS r
    LEFT JOIN per_buyer AS b ON b.region = r.region
    GROUP BY r.region
)
SELECT region, delivered_orders, buyers, repeat_buyers,
       ROUND(100.0 * repeat_buyers / NULLIF(buyers, 0), 4) AS repurchase_pct
FROM totals
ORDER BY region;
