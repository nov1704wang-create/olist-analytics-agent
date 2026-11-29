# Olist 电商智能问数 Agent

[![CI](https://github.com/nov1704wang-create/olist-analytics-agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/nov1704wang-create/olist-analytics-agent/actions/workflows/ci.yml)

一个可本地运行的中文电商数据助手。用 Web 工作台查订单实付、季度环比和买家复购，追问时可以追加地区或切换支付方式。简单闲聊后还能接着查数。数据查询轮次可展开核对实际执行的 SQL 和参数。

**个人项目** · Python · FastAPI · PostgreSQL · Ollama / Qwen2.5-Coder 3B

## 30 秒看懂

点「比较季度实付」，查看圣保罗州 2018 年第二季度信用卡实付环比 **+11.84%**。追问「换成借记卡呢？」后，两期一起切换为借记卡，环比变为 **+62.75%**。和助手打个招呼，再追问「只看本期」，仍会沿用借记卡口径，得到 **19,164.15 BRL**。

**[观看新版 Web 演示（约 85 秒）](demo/olist-web-demo.mp4)** · [本地运行](#本地运行)

[![打开新版工作台演示视频](demo/web-demo-poster.webp)](demo/olist-web-demo.mp4)

![琥珀暗色工作台显示信用卡实付环比 +11.84%，含两期金额、查询口径和 SQL 入口](demo/web-quarterly-comparison.png)

[新版首页截图](demo/web-home.webp) · [手机结果截图](demo/web-mobile-comparison.png) · [现场演示步骤](experiments/10-web-assistant/README.md#现场演示)

[两分钟技术演示：多州追问修复](demo/Olist-多轮问数演示.mp4) · [命令行复现](demo/面试口播与复现.md)

工作台的「拆解实付变化」示例会先查全国环比，再按结果查州级贡献。用户要求在下降时进一步追查时，助手会用拆解结果定位目标州，再查询逐月实付。回答先展示结论，展开「查看分析过程」可按顺序核对各步的结果和实际 SQL。[分析工具与示例](#分析工具)

## 实现与验证

- **多轮问数。** 模型识别业务指标，程序维护时间、地区和支付口径。有明确上下文的部分短追问直接更新条件。修复追加地区漏查和切换条件丢失指标的问题后，同一组追问从 **6/14 提升到 14/14**。[多轮回归](experiments/07-followup-repair/README.md)
- **支付口径。** 用参数化 SQL 区分指定支付方式的流水金额、符合条件的整单实付，以及两种排除口径。含义不清时先澄清。以原始 CSV 独立核对金额和订单数，并检查实际 SQL 参数，排除口径回归 **12/12 通过**。[逐轮记录](experiments/11-backend/exclusions-live.json)
- **后端。** 报表查询走 PostgreSQL 只读连接池。用 PostgreSQL 保存对话与查询状态，服务重启后仍可接着问。相同请求编号重试返回原结果，会话只保存一轮。[连接池对比](experiments/11-backend/pooled-query.json) · [重启与重试验收](experiments/11-backend/session-recovery-live.json)

交互式报表覆盖已送达订单的实付、期间复购、支付总额季度环比、变化拆解和月度趋势。时间按下单日期，地区按订单关联客户的地址州，金额单位为巴西雷亚尔。

## 分析工具

分析请求通过本地 Qwen 返回结构化动作。后端根据已确认的参数和上一工具返回值限制可用动作，通过只读查询执行，并在 `result.tool_steps` 返回实际调用顺序。日常提问仍可直接使用原先的报表和追问入口。

每轮分析最多执行 4 个工具、发起 5 次模型决策。单次分析模型请求设置 90 秒网络超时。州与渠道拆解只向模型传递最大的增减项，月度查询只传返回月份数，完整数据仍可在页面查看。

| 工具 | 示例 |
|---|---|
| `query_payment_qoq` | 分析：2018 年第二季度，圣保罗州信用卡实付环比。 |
| `breakdown_payment_change` | 2018 年第二季度，圣保罗州按支付方式拆解实付变化。 |
| `query_monthly_trend` | 2018 年上半年，圣保罗州逐月有多少已送达订单？ |
| `query_repurchase` | 分析：2018 年上半年，圣保罗州的复购率。 |

可把多个工具连起来。比如「查 2018 年第二季度全国实付环比。如果下降，找出拖累最大的州，再查该州两季逐月实付。如果上涨，找出贡献最大的州即可。」第二季度环比为 **+3.41%**，执行环比和州级拆解两步。换成第三季度，快照中的实付环比为 **−38.50%**，继续查圣保罗州两季逐月实付。Olist 的已送达订单下单记录只覆盖到 2018 年 8 月 29 日，第三季度结果用于验证工具分支。

按州拆解使用全国范围。按支付方式拆解时使用全部支付流水，再按渠道分组，使各渠道差额可以加总。分析工具支持一个州或全国，使用已有的半年、自然季度和相邻季度口径。

## 本地运行

下方命令使用 Windows PowerShell。在克隆后的仓库根目录执行。需要 Python 3.11 或更新版本、运行中的 Docker Desktop（支持 Docker Compose v2）及可在终端调用的 Ollama。

**1. 准备数据并导入 PostgreSQL。** 准备脚本下载并校验 Olist v2 数据，生成本地数据库配置。

```powershell
python scripts/prepare.py
docker compose up -d --wait db
docker compose exec -T db psql -X -U olist_admin -d olist -f /sql/01_import.sql
```

**2. 准备本地模型。** 在同一目录打开一个 PowerShell 窗口，启动项目的 Ollama 实例并保持窗口运行。

```powershell
python scripts/ask.py --serve-model
```

在另一个 PowerShell 窗口指向这个实例并下载模型。

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11435'
ollama pull qwen2.5-coder:3b
```

**3. 启动工作台。** 在仓库根目录运行以下命令。首次启动会在 `work/web-venv` 安装 Web 依赖。

```powershell
python start_web.py
```

[工作台](http://127.0.0.1:8765/) · [FastAPI 接口文档](http://127.0.0.1:8765/docs)

## 公网作品演示

在支持 ASGI 的主机上部署时，先用 `python -m pip install -r web/requirements.txt` 安装 Web 依赖，为数据库 `olist` 创建引导账号 `olist_admin`、导入 Olist 数据，并在私网 Ollama 中准备 `qwen2.5-coder:3b`。配置以下环境变量后运行 `python scripts/serve_web.py`。

| 变量 | 用途 |
|---|---|
| `WEB_ENV=production` | 使用生产启动路径，不自动启动本机 Docker 或 Ollama。 |
| `WEB_ACCESS_PASSWORD` | HTTP Basic 演示密码，至少 16 个字符。用户名任意。 |
| `WEB_HOST=0.0.0.0`、`PORT` | ASGI 监听地址和平台分配的端口。 |
| `WEB_TRUSTED_PROXIES` | 可信反向代理 IP 列表，默认仅信任 `127.0.0.1`。 |
| `OLLAMA_BASE_URL` | 私网 Ollama 服务地址，例如 `http://ollama.internal:11434`。 |
| `POSTGRES_PASSWORD`、`OLIST_DB_HOST`、`OLIST_DB_PORT` | 数据库引导账号密码和连接地址。可按数据库要求设置 `OLIST_DB_SSLMODE`。 |
| `WEB_MESSAGE_RATE_LIMIT=20`、`WEB_MESSAGE_RATE_WINDOW_SECONDS=60` | 单实例按客户端地址限制创建会话和提问的次数。 |

HTTPS 应由托管平台或反向代理终止，应用会拒绝非 HTTPS 的生产请求。反向代理必须位于可信代理列表中，避免信任客户端伪造的转发头。数据库与 Ollama 应留在私网。演示密码通过平台的密钥配置保存，不提交到仓库。当前限流只在单个应用进程内生效，适用于有访问密码的作品演示，不是多副本生产系统的配额方案。托管数据库还需允许启动账号创建项目所用的只读及会话角色。

## 自动化检查

用 Python 标准库运行工具编排、闲聊路由和访问保护测试。运行这组单元测试只需 Python。

推送到 `main` 或提交面向 `main` 的 Pull Request 时，GitHub Actions 会在 Ubuntu 上用 Python 3.11 和 3.13 各运行一次这组测试。[查看 CI 运行记录](https://github.com/nov1704wang-create/olist-analytics-agent/actions/workflows/ci.yml)

```powershell
python -m unittest discover -s tests -v
```

2026 年 11 月 29 日的本地验收通过了 **17 项单元测试和 18 轮真实浏览器问答**，覆盖闲聊后继续查数、SQL 核对、双窗口会话隔离和手机布局。 [运行浏览器验收](experiments/10-web-assistant/README.md#重新运行验收) · [逐轮记录](experiments/10-web-assistant/current-browser-live.json)

## 许可

源代码使用根目录的 [MIT License](LICENSE)。Olist 数据集是独立作品，许可为 **CC BY-NC-SA 4.0**，使用范围见[数据声明](DATA-NOTICE.md)。仓库不包含原始 CSV 文件。

## 复现实验与数据来源

- [模型直接写 SQL 与使用固定业务口径的对比](experiments/README.md) · [复购与实付的参考 SQL 及数据口径](experiments/data-notes.md)
- [季度环比用例](experiments/09-quarter-comparison/README.md) · [Web 验收与历史记录](experiments/10-web-assistant/README.md#当前验收记录)
- 数据来自 Olist 发布的匿名巴西电商公开数据集，许可为 **CC BY-NC-SA 4.0**。原始 CSV 由准备脚本下载并保存在本地；数据许可适用于原始数据。[Olist 数据集](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) · [许可条款](https://creativecommons.org/licenses/by-nc-sa/4.0/)
