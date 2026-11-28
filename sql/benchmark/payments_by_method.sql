-- 先汇总每个订单的全部实付及指定方式实付。混合支付订单仅计一笔。
WITH by_order AS (
    SELECT o.order_id,
           SUM(p.payment_value) AS order_total,
           SUM(p.payment_value) FILTER (WHERE p.payment_type = :'payment_type') AS method_amount,
           SUM(p.payment_value) FILTER (WHERE p.payment_type <> :'payment_type') AS other_amount
    FROM olist.orders AS o
    JOIN olist.customers AS c ON c.customer_id = o.customer_id
    JOIN olist.order_payments AS p ON p.order_id = o.order_id
    WHERE o.order_status = 'delivered'
      AND o.order_purchase_timestamp >= :'start_date'::date
      AND o.order_purchase_timestamp <  :'end_date'::date
      AND (:'region' = 'BR' OR c.customer_state = :'region')
    GROUP BY o.order_id
), scoped AS (
    SELECT CASE :'amount_scope' WHEN 'method_amount' THEN method_amount
                                WHEN 'order_total' THEN CASE WHEN method_amount IS NOT NULL THEN order_total END
                                WHEN 'other_methods' THEN other_amount
                                WHEN 'without_method_orders' THEN CASE WHEN method_amount IS NULL THEN order_total END
           END AS paid_brl
    FROM by_order
)
SELECT COUNT(*) AS paid_orders,
       ROUND(COALESCE(SUM(paid_brl), 0), 2) AS total_paid_brl,
       ROUND(AVG(paid_brl), 2) AS avg_paid_per_order_brl
FROM scoped
WHERE paid_brl IS NOT NULL;
