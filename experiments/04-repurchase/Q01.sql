WITH qualified_orders AS (
    SELECT 
        customer_unique_id,
        COUNT(order_id) AS order_count
    FROM olist.orders
    WHERE order_status = 'delivered' AND order_purchase_timestamp >= '2018-01-01'
    GROUP BY customer_unique_id
),
total_orders AS (
    SELECT 
        SUM(CASE WHEN order_status = 'delivered' THEN 1 ELSE 0 END) AS total_delivered,
        COUNT(order_id) AS total_count
    FROM olist.orders
    WHERE order_purchase_timestamp >= '2018-01-01'
),
total_customers AS (
    SELECT 
        COUNT(DISTINCT customer_unique_id) AS total_customers
    FROM olist.orders
    WHERE order_status = 'delivered' AND order_purchase_timestamp >= '2018-01-01'
),
repeated_customers AS (
    SELECT 
        COUNT(customer_unique_id) AS repeated_customers
    FROM qualified_orders
    GROUP BY customer_unique_id
    HAVING COUNT(order_count) > 1
)
SELECT 
    'BR' AS region,
    total_delivered AS delivered_orders,
    total_customers AS customers,
    ROUND(CAST(repeated_customers AS REAL) / total_customers * 100, 4) AS repeat_rate
FROM total_orders
JOIN repeated_customers ON total_orders.total_count = repeated_customers.customer_unique_id

UNION ALL

SELECT 
    'SP' AS region,
    SUM(CASE WHEN order_status = 'delivered' AND customer_state = 'SP' THEN 1 ELSE 0 END) AS delivered_orders,
    COUNT(DISTINCT CASE WHEN order_status = 'delivered' AND customer_state = 'SP' THEN customer_unique_id END) AS customers,
    ROUND(CAST(SUM(CASE WHEN order_status = 'delivered' AND customer_state = 'SP' THEN 1 ELSE 0 END) / COUNT(DISTINCT CASE WHEN order_status = 'delivered' AND customer_state = 'SP' THEN customer_unique_id END) * 100, 4) AS repeat_rate
FROM olist.orders
WHERE order_purchase_timestamp >= '2018-01-01'
AND customer_state = 'SP';
