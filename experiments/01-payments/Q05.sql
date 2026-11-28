SELECT 
    COUNT(DISTINCT order_id) AS total_orders,
    SUM(payment_value) AS total_payment_amount,
    AVG(payment_value) AS average_order_payment_amount
FROM 
    olist.order_payments
JOIN 
    olist.orders ON order_payments.order_id = orders.order_id
WHERE 
    orders.order_status = 'delivered'
    AND orders.order_purchase_timestamp >= '2018-01-01'
    AND orders.order_purchase_timestamp < '2018-07-01'
    AND orders.customer_state = 'SP';
