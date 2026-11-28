-- 每个地区独立计算期间复购，跨订单按 customer_unique_id 识别同一位买家。
WITH per_buyer AS (
    SELECT c.customer_unique_id, COUNT(DISTINCT o.order_id) AS order_count
    FROM olist.orders AS o
    JOIN olist.customers AS c ON c.customer_id = o.customer_id
    WHERE o.order_status = 'delivered'
      AND o.order_purchase_timestamp >= :'start_date'::date
      AND o.order_purchase_timestamp <  :'end_date'::date
      AND (:'region' = 'BR' OR c.customer_state = :'region')
    GROUP BY c.customer_unique_id
)
SELECT COALESCE(SUM(order_count), 0) AS delivered_orders,
       COUNT(*) AS buyers,
       COUNT(*) FILTER (WHERE order_count >= 2) AS repeat_buyers,
       ROUND(100.0 * COUNT(*) FILTER (WHERE order_count >= 2) / NULLIF(COUNT(*), 0), 4) AS repurchase_pct
FROM per_buyer;
