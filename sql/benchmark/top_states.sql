SELECT c.customer_state AS state,
       COUNT(*) AS delivered_orders
FROM olist.orders AS o
JOIN olist.customers AS c ON c.customer_id = o.customer_id
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= DATE '2018-01-01'
  AND o.order_purchase_timestamp <  DATE '2018-07-01'
GROUP BY c.customer_state
ORDER BY delivered_orders DESC, state ASC
LIMIT 3;
