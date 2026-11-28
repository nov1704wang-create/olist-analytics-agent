"""Validate report parameters and run model-selected, read-only analyses."""

from decimal import Decimal
import json
import re
from time import perf_counter

from olist_db import METHOD_TEMPLATE, PAYMENT_TEMPLATE, REPURCHASE_TEMPLATE, ROOT, query_rows
from payment_plan import PERIOD, reporting_regions
from payment_scope import METHOD, clarification, payment_change, region_text
from quarter_compare import COMPARE_MODES, amount_change, comparison_request, resolve_period


TOOL_NAMES = {
    "query_payment_qoq": "支付总额季度环比",
    "breakdown_payment_change": "拆解两季实付变化",
    "query_monthly_trend": "月度趋势",
    "query_repurchase": "期间复购",
}
CONDITIONAL = re.compile(
    r"(?:如果|假如|若|要是|当)\s*(?:实付(?:总额)?|支付(?:总额)?|金额)?\s*(?:环比)?\s*"
    r"(?P<direction>下降|下滑|下跌|跌|上涨|上升|增长|增加|持平)|(?P<otherwise>否则|不然)"
)
MOVEMENT = {"下降": -1, "下滑": -1, "下跌": -1, "跌": -1,
            "上涨": 1, "上升": 1, "增长": 1, "增加": 1, "持平": 0}
BREAKDOWN = re.compile(r"拆解|归因|贡献|拖累|按(?:州|支付方式|支付渠道)(?:分别|拆分|对比|比较)")
MONTHLY = re.compile(r"逐月|按月|每个?月|月度|(?:哪个|哪几)月")
PAYMENT = re.compile(r"支付|实付|付款|实收")
REPURCHASE = re.compile(r"复购|回头客")
COMPARE = re.compile(r"环比|上(?:一|个|一个)?季度.{0,6}(?:比|变化)|两季|两期")
UNSUPPORTED = re.compile(r"同比|退款|利润|毛利|进货成本|手续费|中位数|分期数|周度|日度")
SAME_PERIOD = re.compile(r"两(?:个)?(?:季度|季|期)|同期|同一时期")
PAYMENT_DIMENSION = re.compile(r"按(?:照)?支付(?:方式|渠道)|哪(?:种|个)支付(?:方式|渠道)|支付(?:方式|渠道).{0,4}(?:贡献|拖累)")
STATE_REFERENCE = re.compile(r"该州|这个州|那个州|拖累最大的州|贡献最大的州")
SNAPSHOT_LAST_DELIVERED_DATE = "2018-08-29"
REPORT_WORDS = re.compile(r"(?:按(?:照)?|各个?|每个?|哪(?:个|些)|所有|各自|前\s*\d+\s*个)州|"
                          r"(?:贡献|拖累|变化)(?:最大|最多)的州|州级|州别|(?:这个|那个|该|此|目标)州")
ORDER_COUNT = re.compile(r"订单(?:数|量|笔数)|多少\s*(?:笔|个|单)?\s*(?:已送达)?订单|订单.{0,6}多少\s*(?:笔|个)")
MAX_STEPS = 4
MAX_MODEL_CALLS = 5
ANALYSIS_MODEL_TIMEOUT_SECONDS = 90
TOOL_PROMPT = (
    "你是电商数据分析助手。阅读问题、当前分支和每次工具返回。"
    "从 allowed 选择最适合的下一步查询，或在允许时选择 finish。"
    "按州拆解用于找贡献或拖累，月度趋势用于查看变化分布，复购用于查看买家指标。"
    "只返回 JSON 的 action。"
)


def analysis_request(question, previous):
    if UNSUPPORTED.search(question):
        return False
    if re.match(r"\s*分析[：:]", question):
        return True
    if MONTHLY.search(question) or BREAKDOWN.search(question):
        return bool(PAYMENT.search(question) or previous.get("intent") == "payments"
                    or ORDER_COUNT.search(question))
    return bool(CONDITIONAL.search(question) and (COMPARE.search(question) or previous.get("comparison")))


def analysis_state(initial, previous, compare, repurchase_only):
    mode, time_text = comparison_request(initial, previous)
    time_text = SAME_PERIOD.sub(" ", time_text)
    if not PERIOD.search(time_text) and previous.get("start_date"):
        time_text = MONTHLY.sub(" ", time_text)
    state, issue = resolve_period(time_text, previous, mode, compare)
    if issue:
        return {**previous, **state}, issue
    try:
        state["regions"], _ = reporting_regions(
            REPORT_WORDS.sub(" ", region_text(initial)), previous.get("regions", []))
    except ValueError as exc:
        return {**previous, **state}, str(exc)
    if len(state["regions"]) != 1:
        return {**previous, **state}, "这类分析每次查一个州或全国，请指定一个地区。"
    state["intent"] = "repurchase" if repurchase_only else "payments"
    if repurchase_only:
        return state, None
    filters = payment_change(initial, previous)
    if filters is None:
        filters = {k: previous[k] for k in ("payment_type", "amount_scope") if k in previous}
    state.update(filters)
    return state, clarification(state)


def execute_tool(tool, state, region, payment, dimension, monthly_metric, query_trace, query_runner,
                 both_periods=False):
    params = {"region": region, "start_date": state["start_date"], "end_date": state["end_date_exclusive"]}

    def select(template, bindings):
        return query_rows((ROOT / template).read_text(encoding="utf-8"), bindings, query_trace, query_runner)

    if tool == "query_payment_qoq":
        baseline = {**params, "start_date": state["comparison"]["start_date"],
                    "end_date": state["comparison"]["end_date_exclusive"]}
        template = METHOD_TEMPLATE if payment else PAYMENT_TEMPLATE
        current, = select(template, {**params, **payment})
        prior, = select(template, {**baseline, **payment})
        rows = [amount_change(current["total_paid_brl"], prior["total_paid_brl"])]
        params.update(payment, previous_start_date=baseline["start_date"])
    elif tool == "breakdown_payment_change":
        params.update(previous_start_date=state["comparison"]["start_date"], dimension=dimension,
                      payment_type=payment.get("payment_type", "all"))
        rows = select("sql/benchmark/payment_change_breakdown.sql", params)
    elif tool == "query_monthly_trend":
        if both_periods:
            params["start_date"] = state["comparison"]["start_date"]
        params.update(metric=monthly_metric, payment_type=payment.get("payment_type", "all"),
                      amount_scope=payment.get("amount_scope", "all"))
        rows = select("sql/benchmark/monthly_trend.sql", params)
    elif tool == "query_repurchase":
        rows = select(REPURCHASE_TEMPLATE, params)
    else:
        raise ValueError(f"Unknown analysis tool: {tool}")
    return {"tool": tool, "params": params, "rows": rows}


def tool_context(steps):
    observations = []
    for step in steps:
        rows = step["rows"]
        if step["tool"] == "breakdown_payment_change":
            ordered = sorted(rows, key=lambda row: Decimal(row["change_brl"]))
            rows = {"largest_decrease": ordered[0] if ordered and Decimal(ordered[0]["change_brl"]) < 0 else None,
                    "largest_increase": ordered[-1] if ordered and Decimal(ordered[-1]["change_brl"]) > 0 else None}
        elif step["tool"] == "query_monthly_trend":
            rows = {"months_returned": len(rows)}
        observations.append({"tool": step["tool"], "params": step["params"], "result": rows})
    return observations


def requested_tools(text):
    tools = []
    if BREAKDOWN.search(text):
        tools.append("breakdown_payment_change")
    if MONTHLY.search(text):
        tools.append("query_monthly_trend")
    if REPURCHASE.search(text):
        tools.append("query_repurchase")
    return tools


def matching_branch(question, conditions, direction):
    matches = []
    fallback = ""
    for index, condition in enumerate(conditions):
        stop = conditions[index + 1].start() if index + 1 < len(conditions) else len(question)
        clause = question[condition.end():stop]
        if condition["otherwise"]:
            fallback = clause
        elif MOVEMENT[condition["direction"]] == direction:
            matches.append(clause)
    return " ".join(matches) if matches else fallback


def run_analysis(question, previous, ask_model, query_trace, query_runner):
    conditions = list(CONDITIONAL.finditer(question))
    conditional = bool(conditions)
    wants_breakdown = bool(BREAKDOWN.search(question))
    wants_monthly = bool(MONTHLY.search(question))
    wants_repurchase = bool(REPURCHASE.search(question))
    compare = bool(COMPARE.search(question) or conditional or wants_breakdown
                   or (wants_monthly and previous.get("comparison") and SAME_PERIOD.search(question)))
    initial = question[:conditions[0].start()] if conditional else question
    repurchase_only = wants_repurchase and not (compare or wants_monthly)
    state, issue = analysis_state(initial, previous, compare, repurchase_only)
    payment = {k: state[k] for k in ("payment_type", "amount_scope") if k in state}
    if not issue and not (compare or wants_monthly or wants_repurchase or wants_breakdown):
        issue = "可以分析支付季度环比、变化拆解、月度趋势或期间复购。你想先查哪项？"
    result = {"state": state, "route": "tool_analysis", "model_calls": 0, "model_time_ms": 0, "query_time_ms": 0}
    if issue:
        return {**result, "action": "clarify", "message": issue}

    region = state["regions"][0]
    base_tools = requested_tools(initial)
    if conditional or (compare and (not base_tools or re.search(r"环比|上个季度", initial))):
        base_tools.insert(0, "query_payment_qoq")
    steps = []
    completed = set()
    query_ms = 0
    active = question
    alternative = None
    message = None
    while True:
        planned = base_tools
        if conditional and steps:
            change = Decimal(steps[0]["rows"][0]["change_brl"])
            direction = (change > 0) - (change < 0)
            active = matching_branch(question, conditions, direction)
            planned = list(dict.fromkeys([*base_tools, *requested_tools(active)]))
            methods = set(m.lastgroup for m in METHOD.finditer(active))
            if len(methods) == 1 and methods != {payment.get("payment_type")}:
                alternative = methods.pop()
                planned.append("query_alternative_payment_qoq")
        remaining = [name for name in planned if name not in completed]
        dimension = "payment_type" if PAYMENT_DIMENSION.search(initial + active) else "state"
        if ("breakdown_payment_change" in remaining and dimension == "state"
                and STATE_REFERENCE.search(active)):
            remaining = [name for name in remaining if name not in ("query_monthly_trend", "query_repurchase")]
        if conditional and not steps:
            remaining = ["query_payment_qoq"]
        if not remaining and not conditional:
            break
        if len(steps) >= MAX_STEPS or result["model_calls"] >= MAX_MODEL_CALLS:
            if remaining:
                message = (f"本轮达到分析预算上限（最多 {MAX_STEPS} 次工具调用、"
                           f"{MAX_MODEL_CALLS} 次模型决策），已返回已完成步骤。")
            break
        choices = remaining or ["finish"]
        descriptions = {name: TOOL_NAMES[name] for name in remaining if name in TOOL_NAMES}
        if "query_alternative_payment_qoq" in remaining:
            descriptions["query_alternative_payment_qoq"] = f"用 {alternative} 查询同地区同两季的实付环比"
        reply = ask_model({
            "format": {"type": "object", "additionalProperties": False, "required": ["action"],
                       "properties": {"action": {"type": "string", "enum": choices}}},
            "messages": [{"role": "system", "content": TOOL_PROMPT}, {"role": "user", "content": json.dumps(
                {"question": question, "active_branch": active, "allowed": choices,
                 "tools": descriptions, "observations": tool_context(steps)},
                ensure_ascii=False)}],
        })
        result["model_calls"] += 1
        result["model_time_ms"] += round(reply.get("total_duration", 0) / 1_000_000)
        try:
            action = json.loads(reply["message"]["content"])["action"]
            if action not in choices:
                raise ValueError(action)
        except (KeyError, ValueError, TypeError) as exc:
            raise RuntimeError("模型没有返回可用的分析动作。") from exc
        if action == "finish":
            if not active.strip(" ，,。；;"):
                message = "已查出环比，本次结果未满足追加查询条件。"
            break
        if action == "breakdown_payment_change":
            issue = None
            if dimension == "state" and region != "BR":
                issue = "按州拆解需要查询全国。可选择全国，或按支付方式拆解当前州。"
            elif payment.get("amount_scope") not in (None, "method_amount") or (dimension == "payment_type" and payment):
                issue = "变化拆解按支付流水金额统计。按支付方式拆解时，请先选择全部支付方式。"
            if issue:
                if not steps:
                    return {**result, "action": "clarify", "message": issue}
                message = issue
                break
        completed.add(action)
        tool = "query_payment_qoq" if action == "query_alternative_payment_qoq" else action
        tool_payment = {"payment_type": alternative, "amount_scope": "method_amount"} if action != tool else payment
        target = region
        if tool in ("query_monthly_trend", "query_repurchase") and dimension == "state" and STATE_REFERENCE.search(active):
            # A follow-up about the leading state uses the actual row returned by the breakdown.
            breakdown = next((step for step in steps if step["tool"] == "breakdown_payment_change"), None)
            if breakdown:
                decrease = re.search(r"拖累|下降|下滑|跌", active)
                if not decrease and not re.search(r"贡献|上涨|上升|增长|增加", active) and conditional:
                    decrease = Decimal(steps[0]["rows"][0]["change_brl"]) < 0
                row = tool_context([breakdown])[0]["result"]["largest_decrease" if decrease else "largest_increase"]
                if row is None or row["group_key"] == "UNKNOWN":
                    message = "拆解结果没有符合条件且可继续查询的州。"
                    break
                target = row["group_key"]
        started = perf_counter()
        query_start = len(query_trace) if query_trace is not None else 0
        monthly_metric = "orders" if ORDER_COUNT.search(active) else "payments"
        step = execute_tool(tool, state, target, tool_payment, dimension, monthly_metric, query_trace, query_runner,
                            both_periods=bool(state.get("comparison") and (conditional or SAME_PERIOD.search(active))))
        query_ms += (perf_counter() - started) * 1000
        if query_trace is not None:
            step["sql_count"] = len(query_trace) - query_start
        if conditional and steps and action not in base_tools:
            step["branch_change_brl"] = steps[0]["rows"][0]["change_brl"]
        if tool == "breakdown_payment_change":
            descending = not bool(re.search(r"拖累|下降|下滑|跌", active))
            step["rows"].sort(key=lambda row: Decimal(row["change_brl"]), reverse=descending)
        steps.append(step)
    if state["end_date_exclusive"] > SNAPSHOT_LAST_DELIVERED_DATE and state["start_date"] <= SNAPSHOT_LAST_DELIVERED_DATE:
        coverage = "Olist 已送达订单的下单记录止于 2018 年 8 月 29 日，本期仅统计快照已有数据。"
        message = f"{message} {coverage}" if message else coverage
    return {**result, "action": "analysis", "tool_steps": steps, "query_time_ms": round(query_ms, 1), "message": message}
