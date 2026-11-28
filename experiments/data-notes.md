# Olist 数据口径与实验笔记

先在仓库根目录完成数据准备和导入。[查看首次启动步骤](../README.md#本地运行)

## 读懂复购率

1. **先选订单。** 按 `order_purchase_timestamp` 取 2018 年 1 月 1 日至 7 月 1 日的左闭右开区间，保留数据快照中 `order_status = 'delivered'` 的订单。6 月下单、7 月送达的订单也在范围内。
2. **再认买家。** 用 `orders.customer_id = customers.customer_id` 关联两张表，再用 `customer_unique_id` 跨订单识别同一位买家。圣保罗州按每笔订单关联的客户地址 `customer_state = 'SP'` 筛选。
3. **最后算比例。** 在每个区域内，按买家统计不同的订单数。分母是至少有 1 笔合格订单的买家数，分子是至少有 2 笔的买家数。每个人在分子中最多计一次。复购率百分数等于 `100 × 分子 / 分母`。

| 区域 | 合格订单数 | 买家数 | 复购买家数 | 期间复购率 |
|---|---:|---:|---:|---:|
| 全巴西 BR | 40,273 | 39,413 | 796 | 2.0196% |
| 圣保罗州 SP | 17,456 | 17,064 | 365 | 2.1390% |

## 动手检查

进入数据库后，先用 `\dt olist.*` 查看 9 张表，用 `\q` 退出。

```powershell
docker compose exec db psql -X -U olist_admin -d olist
```

在 psql 里运行下面的语句，验证全国口径的前两步。第一列应为 40,273，第二列应为 39,413。这两列的差额统计每位买家首单之后的所有订单，一位买家可能贡献多笔。

```sql
SELECT COUNT(*) AS delivered_orders,
       COUNT(DISTINCT c.customer_unique_id) AS buyers
FROM olist.orders AS o
JOIN olist.customers AS c ON c.customer_id = o.customer_id
WHERE o.order_purchase_timestamp >= DATE '2018-01-01'
  AND o.order_purchase_timestamp <  DATE '2018-07-01'
  AND o.order_status = 'delivered';
```

使用图形客户端时，主机填 `127.0.0.1`，默认端口 `55432`，数据库 `olist`，用户名 `olist_admin`。密码由准备脚本生成在本地 `.env`。结束学习时可运行 `docker compose stop`，下次用 `docker compose up -d --wait` 恢复。

## 第二课　用运营问题核对查询结果

第一组有 8 道开发练习题。Q01 至 Q06 有可从数据库计算的答案，覆盖复购率、月度订单数、州排名、支付金额，以及对时间和地区的追问。Q07 要先问清衡量经营表现的指标，Q08 要说明计算毛利所缺的成本数据。

先在项目根目录试 Q04。第一条命令打印给模型的表结构、统计口径和问题。第二条命令执行参考 SQL，显示标准答案。第三条命令核对整组题，计算题会逐行与固定结果比较。

```powershell
python scripts/benchmark.py --prompt Q04
python scripts/benchmark.py --case Q04
python scripts/benchmark.py
```

Q04 的 40,273 笔订单共支付 6,439,657.06 雷亚尔，平均每单 159.90 雷亚尔。一笔订单可以有多条支付记录，所以先按订单加总支付金额，再求订单间的平均数。如果把支付记录直接连到每件商品明细再求和，同一笔支付会随商品行重复计入，实测总额会变成 8,322,693.65 雷亚尔。

再试 `--prompt Q05`，它会一起给出上一问和追问“只看圣保罗州呢？”。对照 Q04 和 Q05，检查回答是否只改变了客户地址州，并沿用了下单日期、送达状态和支付金额定义。

题目在 `eval/questions.json`，固定答案和两道定性题的判定标准在 `eval/reference.json`。核对脚本在本机 PostgreSQL 执行参考查询。测试模型时，单独记录模型自己的回答和查询结果。

## 第三课　运行自然语言转 SQL 实验

本地 Qwen2.5-Coder 3B 已实际回答全国支付金额、州与季度追问，以及独立的期间复购率问题。实验记录保留了模型原文、SQL 检查与数据库返回的结果，并对比了模型直接生成 SQL 和用固定口径计算支付指标的表现。[实验报告与复跑命令](README.md)

## 第四课　直接输入中文问题

用 `python scripts/ask.py --serve-model` 启动本地模型，再在另一个窗口运行 `python scripts/ask.py`。可以先问一个季度的复购率，再追问另一个州，或在同一时期改问平均每单实付。每一问都显示统计范围，`--show-sql` 可以查看执行的 SQL 和参数。[运行示例、首轮失败和新增三问的核对结果](05-assistant/README.md)

5 段连续对话专门检验追加地区、沿用条件、澄清后的恢复和空订单。首次实测的 14 次追问中有 6 次通过。修复地区追加和条件继承后，重新调用模型的 14 次追问全部通过。可以查看各轮实际送入数据库的参数。[修复前的验收](06-multiturn/README.md) 和 [修复效果与演示命令](07-followup-repair/README.md)

两分钟面试演示用同一段真实会话展示从 PR 到 PR 和 RS，再缩小到 RS 的过程。视频保留查询数值和 SQL 参数，并附有按时间分段的讲解词。[演示视频](../demo/Olist-多轮问数演示.mp4) 和 [面试口播与现场复现](../demo/面试口播与复现.md)

支付金额支持连续追问“只看信用卡”“换成借记卡”“恢复全部”。如果问“信用卡订单金额”，助手会让用户选择信用卡付的那部分或这些订单的整单实付。[支付方式演示与三个固定金额的回归](08-payment-method/README.md)

查完一个季度的支付总额后，可以接着问“和上个季度比呢？”，再切换支付方式或州。回答给出两期金额、差额和环比涨跌幅。[季度环比的实测数据与复现命令](09-quarter-comparison/README.md)
