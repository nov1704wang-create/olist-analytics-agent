# Olist 运营问数的自然语言转 SQL 实验

2026 年 11 月 25 日，用本机 Ollama 0.30.8 和 `qwen2.5-coder:3b` 测试支付问数和期间复购率。模型摘要以 `f72c60cabf62` 开头，温度为 0，随机种子为 42。三组支付实验分别开启新会话，每组先问 Q04，再把上轮原始回答带入 Q05。复购率另开一次对话。模型输入包含题目、表结构和业务口径，数值答案保存在评分端。

Q04 询问 2018 年上半年全巴西有支付记录的已送达订单数、支付总额和平均每单支付金额。Q05 追问“只看圣保罗州呢？”。Q06 独立承接 Q04，将全巴西的时间范围改为 2018 年第二季度。

## 支付金额和地区追问

| 做法 | SQL 成功执行 | 三个指标全部正确 | 在库中观察到的结果 |
|---|---:|---:|---|
| 模型直接写 SQL | 0/2 | 0/2 | 两题都对未限定来源的 `order_id` 计数。支付表和订单表同名字段导致 PostgreSQL 报错 42702。 |
| 提示中增加关联关系、表别名与订单粒度说明 | 1/2 | 0/2 | Q04 的单均金额约为 153.90。Q05 把客户地址州写成订单表字段，PostgreSQL 报错 42703。 |
| 模型选择指标、日期和地区，由固定的支付指标 SQL 查询 | 2/2 | 0/2 | 两题均把结束边界填为 6 月 1 日，Q05 还沿用了全国范围。两题都查出 34,174 笔、5,427,566.38 雷亚尔。 |
| 延用上一行模型选择的指标，用问句解析日期和地区 | 2/2 | 2/2 | 上半年解析为 1 月 1 日至 7 月 1 日的左闭右开区间。Q05 继承这个区间，同时将地区改为 SP。 |

最后一行复用同一份原始模型回答，单独保存处理后的参数和成绩。这一步只改时间和地区的处理。指标计算复用项目已有的支付查询，原始 CSV 曾单独用于核对参考数值。日期规则覆盖明确写出年份的半年与季度，地区支持全国、州代码和已登记的中文州名。

| 查询 | 有支付记录的订单 | 支付总额（BRL） | 平均每单（BRL） |
|---|---:|---:|---:|
| Q04　全巴西，2018 年上半年 | 40,273 | 6,439,657.06 | 159.90 |
| Q05　圣保罗州，2018 年上半年 | 17,456 | 2,512,615.83 | 143.94 |
| Q06　全巴西，2018 年第二季度，额外检查 | 19,646 | 3,273,861.32 | 166.64 |

全国样本中，40,273 笔订单对应 41,843 条支付记录。第二组的 `AVG(op.payment_value)` 用支付记录条数作分母。实际单均金额用总支付金额除以 40,273，并保留两位小数。Q06 的原始模型计划也少算了六月，解析出 4 月 1 日至 7 月 1 日后，三个指标均一致。

这些问题参与了开发调试。每组的成绩描述本机模型在这些问题上的一次实验。

## 期间复购率

单独让同一模型回答 Q01，统计 2018 年上半年全巴西和圣保罗州各有多少笔已送达订单、多少位买家、多少位期间复购买家，以及各自的复购率。提示给出了统计定义、字段，以及每个地区返回一行的格式。

模型写出的圣保罗州查询中，`CAST` 表达式出现语法错误，执行前的 PostgreSQL 语法检查拒绝了查询。阅读原文还能看到两处会改变结果的问题。它从订单表读取只存在于客户表的 `customer_unique_id`，且在多处只限定了 1 月 1 日之后，没有设置 7 月 1 日的结束边界。[模型生成的 SQL](04-repurchase/Q01.sql) 和 [评分记录](04-repurchase/scores.json)

已核对的参考查询用订单的 `customer_id` 关联客户表，在每个地区内按 `customer_unique_id` 汇总订单数。将至少有两笔合格订单的买家数除以全部合格买家数，得到下表。全巴西包含圣保罗州。[参考 SQL](../sql/02_repurchase.sql)

| 2018 年上半年 | 已送达订单 | 买家 | 期间复购买家 | 期间复购率 |
|---|---:|---:|---:|---:|
| 全巴西 | 40,273 | 39,413 | 796 | 2.0196% |
| 圣保罗州 | 17,456 | 17,064 | 365 | 2.1390% |

## 原始记录

每个目录的 `conversation.json` 保存实际提示、用户问题、模型原文、耗时与模型版本。前两组支付实验的 SQL 文件是从模型原文中提取的查询，第三组的 SQL 文件由指标模板生成。评判时按指标顺序核对结果，允许 SQL 列别名不同。

- [直接生成的对话](01-payments/conversation.json) 和 [数据库回放](01-payments/scores.json)
- [增加提示后的对话](02-payments-schema-grain/conversation.json) 和 [数据库回放](02-payments-schema-grain/scores.json)
- [模型填写的原始参数](03-payment-plan/conversation.json)、[原参数回放](03-payment-plan/scores.json) 和 [解析日期及地区后的回放](03-payment-plan/scores-resolved.json)
- [独立复购率问题的提示与模型回答](04-repurchase/conversation.json)

## 复核结果

在项目根目录运行。当前机器已经准备好评分环境和数据库只读角色。

```powershell
docker compose up -d --wait
& .\work\eval-venv\Scripts\python.exe scripts/score_payment_sql.py experiments/01-payments
& .\work\eval-venv\Scripts\python.exe scripts/score_payment_sql.py experiments/02-payments-schema-grain
& .\work\eval-venv\Scripts\python.exe scripts/score_payment_sql.py experiments/03-payment-plan
& .\work\eval-venv\Scripts\python.exe scripts/score_payment_sql.py experiments/03-payment-plan --resolve-filters
& .\work\eval-venv\Scripts\python.exe scripts/score_payment_sql.py experiments/04-repurchase
```

在新环境中，先按项目首页导入 Olist 数据，再准备评分依赖和只读角色。

```powershell
python -m venv work/eval-venv
& .\work\eval-venv\Scripts\python.exe -m pip install -r eval/requirements.txt
docker compose exec -T db psql -X -U olist_admin -d olist -f /sql/03_experiment_reader.sql
```

## 重新生成模型回答

本机的模型权重在 `work/ollama/models`。在项目根目录打开一个 PowerShell 窗口启动 Ollama。

```powershell
$env:OLLAMA_HOST='127.0.0.1:11435'
$env:OLLAMA_MODELS=Join-Path (Get-Location) 'work/ollama/models'
$env:OLLAMA_NO_CLOUD='1'
ollama serve
```

在另一个 PowerShell 窗口进入项目根目录，然后执行以下命令。每次生成都会新建一个带时间戳的实验目录。首次在新机器运行时，可在该窗口设置相同的 `OLLAMA_HOST`，用 `ollama pull qwen2.5-coder:3b` 下载权重。

```powershell
python scripts/generate_payment_sql.py --variant baseline
python scripts/generate_payment_sql.py --variant schema-grain
python scripts/generate_payment_sql.py --variant metric-plan --with-time-check
python scripts/generate_payment_sql.py --repurchase
```
