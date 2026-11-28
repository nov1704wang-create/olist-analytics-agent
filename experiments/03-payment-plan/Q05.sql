-- 按订单合并多条支付记录，再在订单之间求平均。
WITH per_order AS (
    SELECT o.order_id, SUM(p.payment_value) AS paid_brl
    FROM olist.orders AS o
    JOIN olist.customers AS c ON c.customer_id = o.customer_id
    JOIN olist.order_payments AS p ON p.order_id = o.order_id
    WHERE o.order_status = 'delivered'
      AND o.order_purchase_timestamp >= :'start_date'::date
      AND o.order_purchase_timestamp <  :'end_date'::date
      AND (:'region' = 'BR' OR c.customer_state = :'region')
    GROUP BY o.order_id
)
SELECT COUNT(*) AS paid_orders,
       ROUND(COALESCE(SUM(paid_brl), 0), 2) AS total_paid_brl,
       ROUND(AVG(paid_brl), 2) AS avg_paid_per_order_brl
FROM per_order;
