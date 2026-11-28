# Olist 运营问数

你将收到一个运营问题，部分问题会承接上一问。能从数据中回答时，请给出一条只读 PostgreSQL 查询。如果需要业务人员选择指标，先提一个澄清问题。如果缺少计算所需的数据，请说明缺少哪些字段。

## 可用表与字段

| 表 | 一行代表什么 | 本轮使用的字段 |
|---|---|---|
| olist.orders | 一笔订单 | order_id、customer_id、order_status、order_purchase_timestamp |
| olist.customers | 一笔订单关联的客户记录 | customer_id、customer_unique_id、customer_state |
| olist.order_payments | 一笔订单的一条支付记录 | order_id、payment_sequential、payment_type、payment_value |
| olist.order_items | 一笔订单中的一件商品 | order_id、order_item_id、product_id、price、freight_value |

## 统计约定

- 时间按下单时间划分，已送达对应订单状态 `delivered`。州取每笔订单的客户地址州，圣保罗州代码为 `SP`。
- 跨订单用 `customer_unique_id` 识别买家。期间复购率等于期内至少下两笔合格订单的买家数，除以期内至少下一笔合格订单的买家数，返回百分数，保留四位小数。
- 支付金额使用支付记录里的 `payment_value`，以巴西雷亚尔（BRL）计。平均每单支付金额的分母是有支付记录的合格订单数。金额保留两位小数。
