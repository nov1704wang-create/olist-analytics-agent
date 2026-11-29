"""在 Olist 数据上用中文查询期间复购和支付金额。"""

import argparse
from decimal import Decimal
import json
import os
import re
import subprocess
import sys
from time import perf_counter
from urllib.error import URLError

from generate_payment_sql import api
from olist_db import METHOD_TEMPLATE, PAYMENT_TEMPLATE, REPURCHASE_TEMPLATE, ROOT, query_rows, run_query
from payment_plan import is_filter_request, reporting_regions
from payment_scope import METHOD, clarification, payment_change, region_text, scope_label
from quarter_compare import COMPARE_MODES, OTHER_METRIC, amount_change, comparison_request, resolve_period
from analysis_tools import ANALYSIS_MODEL_TIMEOUT_SECONDS, TOOL_NAMES, analysis_request, run_analysis


HOST = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11435").rstrip("/")
MODEL = "qwen2.5-coder:3b"
OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 2048, "num_predict": 48}
TEMPLATES = {"repurchase": REPURCHASE_TEMPLATE, "payments": PAYMENT_TEMPLATE}
INTENTS = [*TEMPLATES, "inherit", "missing_cost", "clarify", "chat"]
ROUTE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["intent"],
    "properties": {"intent": {"type": "string", "enum": INTENTS}},
}
ROUTE_PROMPT = """判断用户这句话的意图，只选择一个 intent。
repurchase：期间复购，包括买家人数、同一买家多次下单和复购买家占比。
payments：有支付记录的已送达订单、实付总额或每单实付金额。支付总额可以按季度与上一个自然季度比较。
inherit：用户沿用上轮指标，只修改地区、时间、支付口径，或者追问和上季度比的变化。
missing_cost：需要商品进货成本、毛利或利润。数据没有商品成本。
clarify：指标不明确，或者需要当前两个报表以外的指标、排名、趋势、同比等计算。
chat：单纯日常聊天、生活话题或简单创作，如“今天好累”“聊聊巴西”“讲个冷笑话”。
一句话明确指定新指标时选新指标。希望分别看多个地区时仍选对应的报表。
一句话同时问候和查数时，优先选择查数意图。只修改地区、时间、支付口径时仍选 inherit。
如果上轮是闲聊，“再来一个”“展开说说”等接续闲聊的短句可归为 chat。"""
CAPABILITIES = "我可以帮你查 Olist 的订单实付、季度环比和买家复购，也能按州拆解实付变化。"
CHAT_PROMPT = (
    "你是 Olist 电商数据助手，正在和用户简单闲聊。用自然的简体中文简短回复，通常一到三句话。"
    "可以聊日常话题、讲一个笑话或回应情绪。直接回应话题，无需每次都介绍自己或引导查数。"
    "你无法获取实时信息、联网或执行操作，也没有数据库权限。涉及 Olist 实际数据时，"
    "请让用户在工作台提出具体查询，不要编造数值或声称查过数据。"
)
CHAT_HISTORY_LIMIT = 3
GREETING = re.compile(r"你好(?:啊|呀|吗)?|您好(?:吗)?|嗨|哈[喽啰]|hi|hello|hey|在吗|(?:早上|上午|下午|晚上)好|早安|晚安", re.I)
THANKS = re.compile(r"谢谢(?:你|您)?(?:啊|啦)?|多谢(?:了)?|感谢(?:你|您)(?:啦)?|辛苦(?:了|你了)|thanks|thank you", re.I)
HELP = re.compile(r"你(?:是(?:谁|什么)|能(?:查|做|帮我查)(?:什么|哪些数据)|可以(?:查|做)(?:什么|哪些数据)|有什么功能)(?:吗|呢)?|怎么用")
BUSINESS_REQUEST = re.compile(
    r"报表|指标|订单(?:情况|怎么样)|订单.{0,8}(?:多少|总额|金额|笔数|数量)|"
    r"销量|销售额|营收|客单价|交易额|(?:业务|运营|经营|销售)数据|"
    r"^(?:请|帮我)?(?:查(?:询|数|一下|下)|看看数据)[？?。！!]*$"
)
CHAT_FALLBACK = "这次没能生成回复，可以再说一次，或者换个话题。"
LABELS = {
    "delivered_orders": ("已送达订单", " 笔"), "buyers": ("买家", " 人"),
    "repeat_buyers": ("期间复购买家", " 人"), "repurchase_pct": ("期间复购率", "%"),
    "paid_orders": ("有支付记录的订单", " 笔"), "total_paid_brl": ("支付总额", " 雷亚尔"),
    "avg_paid_per_order_brl": ("平均每单实付", " 雷亚尔"),
}
METRIC_WORDS = {
    "repurchase": re.compile(r"复购|回购|回头客|再次下单|(?:多次|重复|二次)(?:购买|下单)|"
                            r"(?:两|二|2)\s*(?:笔(?:已送达的?)?订单|单)|不止一单|买家(?:人数|数)|多少[位名个]?买家"),
    "payments": re.compile(r"支付|实付|实收|付款|付了多少|实际付|每单.{0,8}多少(?:钱|雷亚尔)"),
}

SHORT_FOLLOWUP = re.compile(
    r"(?:(?:只看|换成|改看|改成|切换到)@|恢复全部|只看本期|只看上季度|"
    r"(?:和|跟|与)上(?:一|个|一个)?季(?:度)?(?:比|比较)(?:一下)?)(?:呢|吗)?[?？。！!.]*"
)


def direct_followup(question, state):
    return (state.get("intent") == "payments" and bool(state.get("regions"))
            and bool(state.get("start_date") and state.get("end_date_exclusive"))
            and state.get("amount_scope") not in ("pending", "pending_exclusion", "choose_method")
            and SHORT_FOLLOWUP.fullmatch(METHOD.sub("@", question.strip())) is not None)


def grounded_intent(question, model_intent, previous, change, mode=None):
    """A new report needs metric evidence; a change of filters can only inherit a report."""
    if re.search(r"毛利|利润|进货成本", question):
        return "missing_cost", "cost_required"
    if re.search(r"(?:月度?|周|日)环比", question):
        return "clarify", "unsupported_comparison_period"
    if re.search(r"同比|排名|排行|趋势|按月|按周|退款|手续费|分期数|中位数|"
                 r"按(?:照)?(?:支付|付款)(?:方式|渠道)(?:分别|分组|拆分)", question):
        return "clarify", "unsupported_aggregation"
    if mode not in COMPARE_MODES and "增长率" in question:
        return "clarify", "unsupported_aggregation"
    named = [name for name, words in METRIC_WORDS.items() if words.search(question)]
    if re.search(r"占比|占多少|占.{0,8}比例", question) and "repurchase" not in named:
        return "clarify", "unsupported_aggregation"
    if mode in COMPARE_MODES and (OTHER_METRIC.search(question) or
                              (previous.get("intent") == "repurchase" and not change and "payments" not in named)):
        return "clarify", "unsupported_comparison_metric"
    if mode and "repurchase" not in named:
        if change or "payments" in named or previous.get("intent") == "payments":
            return "payments", "quarter_selection"
    candidate = previous.get("intent") if model_intent == "inherit" else model_intent
    if change is not None:
        if "repurchase" in named:
            return "repurchase", "explicit_repurchase"
        if change or previous.get("intent") == "payments" or "payments" in named:
            return "payments", "explicit_payment_condition"
    if not named and is_filter_request(question):
        return previous.get("intent") or "clarify", "previous_report"
    if model_intent == "chat":
        if len(named) == 1:
            return named[0], "explicit_metric_over_chat"
        if named or change is not None or mode is not None or BUSINESS_REQUEST.search(question):
            return "clarify", "business_clarification"
        return "chat", "conversational_intent"
    if named == [candidate]:
        return candidate, "model_and_metric_words"
    return "clarify", "metric_unresolved"


def canned_chat(question):
    text = question.strip().strip("？?。！!，,、 \t").strip()
    if GREETING.fullmatch(text):
        if text in ("你好吗", "您好吗"):
            return "我挺好的，谢谢你问！你今天怎么样？"
        if text == "在吗":
            return "在呢，你想聊点什么？"
        return "你好！" + CAPABILITIES
    if THANKS.fullmatch(text):
        return "不客气！"
    if HELP.fullmatch(text):
        return CAPABILITIES + " 例如，可以问「2018 年第二季度，圣保罗州的信用卡实付是多少？」"
    return None


def chat_result(previous, message):
    return {"action": "chat", "route": "canned_chat", "intent_source": "chat",
            "model_reply": None, "message": message, "state": previous.copy(),
            "model_calls": 0, "model_time_ms": 0, "query_time_ms": 0}


def generate_chat(question, history):
    messages = [{"role": "system", "content": CHAT_PROMPT}]
    for prompt, reply in history[-CHAT_HISTORY_LIMIT:]:
        messages.extend([{"role": "user", "content": prompt[:320]},
                         {"role": "assistant", "content": reply[:240]}])
    messages.append({"role": "user", "content": question})
    return api(HOST, "/api/chat", {
        "model": MODEL, "stream": False,
        "options": {**OPTIONS, "temperature": 0.4, "num_ctx": 4096, "num_predict": 180},
        "messages": messages,
    }, timeout=30)


def answer(question, previous=None, *, query_trace=None, query_runner=None, chat_history=()):
    previous = previous or {}
    message = canned_chat(question)
    if message is not None:
        return chat_result(previous, message)
    if analysis_request(question, previous):
        def ask_analysis_model(body):
            return api(HOST, "/api/chat", {
                "model": MODEL, "stream": False, "options": {**OPTIONS, "num_predict": 96}, **body,
            }, timeout=ANALYSIS_MODEL_TIMEOUT_SECONDS)

        return run_analysis(question, previous, ask_analysis_model, query_trace, query_runner or run_query)
    if direct_followup(question, previous):
        return {**execute_reply(question, previous, None, query_trace=query_trace, query_runner=query_runner),
                "model_calls": 0, "model_time_ms": 0}
    context = {"上轮已经确定的条件": previous, "本轮问题": question}
    if chat_history:
        context["上轮是闲聊"] = True
        context["上轮闲聊话题"] = chat_history[-1][0][:320]
    user_input = json.dumps(context, ensure_ascii=False)
    reply = api(HOST, "/api/chat", {
        "model": MODEL, "stream": False, "format": ROUTE_SCHEMA, "options": OPTIONS,
        "messages": [{"role": "system", "content": ROUTE_PROMPT}, {"role": "user", "content": user_input}],
    })
    raw = reply["message"]["content"]
    result = execute_reply(question, previous, raw, query_trace=query_trace, query_runner=query_runner)
    duration = reply["total_duration"]
    calls = 1
    if result["action"] == "chat":
        chat = generate_chat(question, chat_history)
        result["message"] = chat["message"]["content"].strip() or CHAT_FALLBACK
        duration += chat["total_duration"]
        calls += 1
    return {**result, "model_calls": calls, "model_time_ms": round(duration / 1_000_000)}


def query_params(state, region, period=None):
    period = state if period is None else period
    params = {"region": region, "start_date": period["start_date"], "end_date": period["end_date_exclusive"]}
    if "payment_type" in state:
        params.update(payment_type=state["payment_type"], amount_scope=state["amount_scope"])
    return params


def execute_reply(question, previous, raw, *, query_trace=None, query_runner=None):
    # Saved model replies can also replay deterministic greetings.
    if raw is None and (message := canned_chat(question)) is not None:
        return chat_result(previous, message)
    try:
        intent = "inherit" if raw is None and direct_followup(question, previous) else json.loads(raw)["intent"]
        if intent not in INTENTS:
            raise ValueError(intent)
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"模型没有给出可识别的指标选择。模型原文为 {raw!r}") from exc

    change = payment_change(question, previous)
    mode, time_text = comparison_request(question, previous)
    report, source = grounded_intent(question, intent, previous, change, mode)
    if report == "chat":
        return {"action": "chat", "route": "model_chat", "intent_source": source,
                "model_reply": raw, "message": CHAT_FALLBACK, "state": previous.copy(),
                "query_time_ms": 0}
    comparing = mode in COMPARE_MODES or (mode is None and bool(previous.get("comparison")) and report != "repurchase")
    state, time_issue = resolve_period(time_text, previous, mode, comparing)
    issues = [time_issue] if time_issue else []
    try:
        state["regions"], _ = reporting_regions(region_text(time_text) if change is not None else time_text,
                                               previous.get("regions", []))
    except ValueError as exc:
        issues.append(str(exc))
    result = {"model_reply": raw, "route": "direct_followup" if raw is None else "model",
              "intent_source": source, "state": state, "query_time_ms": 0}
    previous_filters = {key: previous[key] for key in ("payment_type", "amount_scope") if key in previous}
    filters = previous_filters if change is None else change
    if report not in TEMPLATES and (previous_filters or previous.get("comparison") and previous.get("intent") == "payments"):
        state.update(intent="payments", **previous_filters)
    if source == "unsupported_comparison_period":
        return {**result, "state": previous.copy(), "action": "clarify", "message": "目前可比较相邻两个自然季度的支付总额。想查哪个年份、哪个季度？"}
    if report == "missing_cost":
        return {**result, "action": "missing_cost", "message": "Olist 缺少商品进货成本。计算毛利需要补充每件已售商品的成本。"}
    if source == "unsupported_comparison_metric" or (comparing and report == "payments" and OTHER_METRIC.search(question)):
        if previous.get("intent") == "payments" or change or METRIC_WORDS["payments"].search(question):
            state.update(intent="payments", **filters)
        return {**result, "action": "clarify", "message": "季度环比可以比较支付总额。想比较支付总额，还是单独查询一期的其他指标？"}
    if report not in TEMPLATES:
        return {**result, "action": "clarify", "message": "想用什么指标衡量？目前可以查期间复购率、支付总额或平均每单实付。"}
    if filters and report == "repurchase":
        state.update(intent="payments", **filters)
        return {**result, "action": "clarify", "message": "复购率按地区和时间统计。要查询时，请说“全部支付方式的复购率”。"}
    state["intent"] = report
    if report == "payments":
        state.update(filters)
        prompt = clarification(state)
        if prompt:
            issues.insert(0, prompt)
    if issues:
        return {**result, "action": "clarify", "message": " ".join(issues)}

    path = METHOD_TEMPLATE if "payment_type" in state else TEMPLATES[report]
    query = (ROOT / path).read_text(encoding="utf-8")
    records = {}
    comparisons = {}
    started = perf_counter()
    for region in state["regions"]:
        records[region] = query_record(query, query_params(state, region, state), query_trace, query_runner)
        if comparing:
            baseline = query_record(query, query_params(state, region, state["comparison"]), query_trace, query_runner)
            comparisons[region] = amount_change(records[region]["total_paid_brl"], baseline["total_paid_brl"])
    if comparing:
        result["comparison_records"] = comparisons
    result["query_time_ms"] = round((perf_counter() - started) * 1000, 1)
    return {**result, "action": "query", "sql_file": path, "records": records}


def query_record(query, params, query_trace, query_runner):
    rows = query_rows(query, params, query_trace, query_runner or run_query)
    if len(rows) != 1:
        raise RuntimeError("指标查询应当为每个地区每期返回一行。")
    return rows[0]


def display(result, show_sql=False, queries=()):
    if result["action"] == "analysis":
        if result.get("message"):
            print(result["message"])
        for step in result["tool_steps"]:
            print(f'{TOOL_NAMES[step["tool"]]} · {step["params"]["region"]}')
            for row in step["rows"]:
                print("  " + "  ".join(f"{key}={value}" for key, value in row.items() if value is not None))
        if show_sql:
            for call in queries:
                print(call["sql"].rstrip())
                print("  ".join(f"{key}={value}" for key, value in call["params"].items()))
        return
    if result["action"] != "query":
        print(result["message"])
        return
    state = result["state"]
    print(f"下单日期 {state['start_date']}（含）至 {state['end_date_exclusive']}（不含），订单状态为已送达。")
    if state["intent"] == "payments":
        print(f"支付口径为{scope_label(state)}。")
    baseline = state.get("comparison")
    if baseline:
        print(f"对比上季度 {baseline['start_date']}（含）至 {baseline['end_date_exclusive']}（不含）。")
    for region, record in result["records"].items():
        if baseline:
            amounts = result["comparison_records"][region]
            pct = amounts["change_pct"]
            change = f"{Decimal(pct):+,.2f}%" if pct is not None else "无法计算（上期金额为零）"
            print(f"{region}　本期实付 {Decimal(amounts['current_paid_brl']):,.2f} 雷亚尔　"
                  f"上期实付 {Decimal(amounts['previous_paid_brl']):,.2f} 雷亚尔　"
                  f"差额 {Decimal(amounts['change_brl']):+,.2f} 雷亚尔　环比 {change}")
            continue
        fields = []
        for key, value in record.items():
            label, unit = LABELS[key]
            number = f"{Decimal(value):,f}{unit}" if value is not None else "无合格订单"
            fields.append(f"{label} {number}")
        print(f"{region}　" + "　".join(fields))
    if show_sql:
        print((ROOT / result["sql_file"]).read_text(encoding="utf-8").rstrip())
        for region in state["regions"]:
            for period in ([state, baseline] if baseline else [state]):
                print("  ".join(f"{key}={value}" for key, value in query_params(state, region, period).items()))


def model_environment():
    return {**os.environ, "OLLAMA_HOST": HOST.removeprefix("http://"),
            "OLLAMA_MODELS": str(ROOT / "work/ollama/models"), "OLLAMA_NO_CLOUD": "1"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("questions", metavar="问题", nargs="*", help="每个位置参数为同一段对话中的一问")
    parser.add_argument("--show-sql", action="store_true", help="同时显示执行的 SQL 模板和每组参数")
    parser.add_argument("--serve-model", action="store_true", help="在当前窗口启动项目的本地 Ollama 服务")
    args = parser.parse_args()
    if args.serve_model:
        if args.questions or args.show_sql:
            parser.error("--serve-model 单独在一个窗口运行。")
        try:
            return subprocess.run(["ollama", "serve"], cwd=ROOT, env=model_environment()).returncode
        except KeyboardInterrupt:
            return 0
        except FileNotFoundError:
            parser.exit(1, "找不到 ollama 命令，请先安装 Ollama。\n")
    state = {}
    chat_history = []
    prompts = iter(args.questions)
    while True:
        try:
            question = next(prompts, "") if args.questions else input("问数（输入 q 退出）> ")
            if question.strip().lower() in ("q", "quit", "退出") or (args.questions and not question):
                break
            if not question.strip():
                continue
            queries = []
            result = answer(question.strip(), state, query_trace=queries, chat_history=chat_history)
            state = result["state"]
            if result["action"] == "chat":
                chat_history.append((question.strip(), result["message"]))
                del chat_history[:-CHAT_HISTORY_LIMIT]
            else:
                chat_history.clear()
            display(result, args.show_sql, queries)
        except (EOFError, KeyboardInterrupt):
            break
        except (URLError, TimeoutError) as exc:
            print(f"本地 Ollama 请求失败。请在项目目录的另一个窗口运行 python scripts/ask.py --serve-model。{exc}", file=sys.stderr)
            return 1
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            print(f"问数执行失败。{exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
