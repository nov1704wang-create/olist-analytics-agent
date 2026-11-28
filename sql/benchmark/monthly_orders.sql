SELECT TO_CHAR(order_purchase_timestamp, 'YYYY-MM') AS month,
       COUNT(*) AS delivered_orders
FROM olist.orders
WHERE order_status = 'delivered'
  AND order_purchase_timestamp >= DATE '2018-01-01'
  AND order_purchase_timestamp <  DATE '2018-07-01'
GROUP BY month
ORDER BY month;
