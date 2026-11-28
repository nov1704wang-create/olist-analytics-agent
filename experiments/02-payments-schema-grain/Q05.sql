SELECT 
    COUNT(DISTINCT o.order_id) AS total_orders,
    SUM(op.payment_value) AS total_payment_amount,
    AVG(op.payment_value) AS average_payment_per_order
FROM 
    olist.orders o
JOIN 
    olist.order_payments op ON o.order_id = op.order_id
WHERE 
    o.order_status = 'delivered'
    AND o.customer_state = 'SP'
    AND o.order_purchase_timestamp >= '2018-01-01'
    AND o.order_purchase_timestamp < '2018-07-01';
