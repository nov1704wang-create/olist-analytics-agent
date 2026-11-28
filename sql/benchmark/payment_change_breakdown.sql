-- Each payment belongs to one state and one payment channel. Group without duplicating orders.
WITH totals AS (
    SELECT CASE :'dimension'
               WHEN 'state' THEN COALESCE(NULLIF(c.customer_state, ''), 'UNKNOWN')
               ELSE COALESCE(NULLIF(p.payment_type, ''), 'UNKNOWN')
           END AS group_key,
           SUM(p.payment_value) FILTER (WHERE o.order_purchase_timestamp >= :'start_date'::date) AS current_paid,
           SUM(p.payment_value) FILTER (WHERE o.order_purchase_timestamp < :'start_date'::date) AS previous_paid
    FROM olist.orders AS o
    JOIN olist.customers AS c ON c.customer_id = o.customer_id
    JOIN olist.order_payments AS p ON p.order_id = o.order_id
    WHERE o.order_status = 'delivered'
      AND o.order_purchase_timestamp >= :'previous_start_date'::date
      AND o.order_purchase_timestamp < :'end_date'::date
      AND (:'region' = 'BR' OR c.customer_state = :'region')
      AND (:'payment_type' = 'all' OR p.payment_type = :'payment_type')
    GROUP BY 1
)
SELECT group_key, ROUND(COALESCE(current_paid, 0), 2) AS current_paid_brl,
       ROUND(COALESCE(previous_paid, 0), 2) AS previous_paid_brl,
       ROUND(COALESCE(current_paid, 0) - COALESCE(previous_paid, 0), 2) AS change_brl
FROM totals
ORDER BY group_key;
