-- Use an independent month series so months with no eligible orders still appear.
WITH months AS (
    SELECT generate_series(:'start_date'::date, :'end_date'::date - INTERVAL '1 day',
                           INTERVAL '1 month') AS month
), per_order AS (
    SELECT o.order_id, DATE_TRUNC('month', o.order_purchase_timestamp) AS month,
           SUM(p.payment_value) AS order_total,
           SUM(p.payment_value) FILTER (WHERE p.payment_type = :'payment_type') AS method_amount,
           SUM(p.payment_value) FILTER (WHERE p.payment_type <> :'payment_type') AS other_amount
    FROM olist.orders AS o
    JOIN olist.customers AS c ON c.customer_id = o.customer_id
    LEFT JOIN olist.order_payments AS p ON p.order_id = o.order_id
    WHERE o.order_status = 'delivered'
      AND o.order_purchase_timestamp >= :'start_date'::date
      AND o.order_purchase_timestamp < :'end_date'::date
      AND (:'region' = 'BR' OR c.customer_state = :'region')
    GROUP BY o.order_id
), scoped AS (
    SELECT month, CASE :'amount_scope'
                   WHEN 'all' THEN order_total
                   WHEN 'method_amount' THEN method_amount
                   WHEN 'order_total' THEN CASE WHEN method_amount IS NOT NULL THEN order_total END
                   WHEN 'other_methods' THEN other_amount
                   WHEN 'without_method_orders' THEN CASE WHEN method_amount IS NULL THEN order_total END
               END AS paid
    FROM per_order
), totals AS (
    SELECT month, COUNT(*) FILTER (WHERE :'amount_scope' = 'all' OR paid IS NOT NULL) AS delivered_orders,
           SUM(paid) AS paid
    FROM scoped
    GROUP BY month
)
SELECT TO_CHAR(months.month, 'YYYY-MM') AS month,
       CASE WHEN :'metric' = 'orders' THEN COALESCE(totals.delivered_orders, 0) END AS delivered_orders,
       CASE WHEN :'metric' = 'payments' THEN ROUND(COALESCE(totals.paid, 0), 2) END AS total_paid_brl
FROM months
LEFT JOIN totals USING (month)
ORDER BY months.month;
