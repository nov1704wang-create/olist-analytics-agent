"""Translate a model-selected payment metric plan into the project's parameterized SQL."""

from datetime import date
import json
from pathlib import Path
import re


METRICS = ("paid_orders", "total_paid_brl", "avg_paid_per_order_brl")
REGIONS = set("BR AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())
PLAN_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["metrics", "start_date", "end_date_exclusive", "region"],
    "properties": {
        "metrics": {
            "type": "array", "minItems": 1, "maxItems": 3, "uniqueItems": True,
            "items": {"type": "string", "enum": list(METRICS)},
        },
        "start_date": {"type": "string", "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"},
        "end_date_exclusive": {"type": "string", "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"},
        "region": {"type": "string", "enum": sorted(REGIONS)},
    },
}
PLAN_INSTRUCTION = """把运营问题转换成 JSON 查询参数。
metrics 依提问顺序选择指标。paid_orders 表示有支付记录的订单数，total_paid_brl 表示支付总额，
avg_paid_per_order_brl 表示平均每笔订单的支付金额。start_date 是包含的首日，end_date_exclusive
是区间结束后第一天。全国的 region 填 BR，指定州时填两位州代码。追问沿用上轮未改变的参数。"""


def compile_plan(plan):
    if not isinstance(plan, dict) or set(plan) != set(PLAN_SCHEMA["required"]):
        raise ValueError("Unexpected fields in the metric plan.")
    metrics = plan["metrics"]
    if not isinstance(metrics, list) or not 1 <= len(metrics) <= len(METRICS):
        raise ValueError("Expected a nonempty list of payment metrics.")
    if any(metric not in METRICS for metric in metrics) or len(set(metrics)) != len(metrics):
        raise ValueError("Unknown or repeated payment metric.")
    if not isinstance(plan["region"], str) or plan["region"] not in REGIONS:
        raise ValueError("Unknown customer state.")
    for field in ("start_date", "end_date_exclusive"):
        if not isinstance(plan[field], str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", plan[field]):
            raise ValueError("Expected an ISO calendar date.")
    if date.fromisoformat(plan["start_date"]) >= date.fromisoformat(plan["end_date_exclusive"]):
        raise ValueError("The reporting period must have a positive length.")
    params = {"region": plan["region"], "start_date": plan["start_date"], "end_date": plan["end_date_exclusive"]}
    template = Path(__file__).resolve().parents[1] / "sql/benchmark/order_payments.sql"
    query = template.read_text(encoding="utf-8").strip()
    if tuple(metrics) != METRICS:
        query = f"SELECT {', '.join(metrics)}\nFROM (\n{query.removesuffix(';')}\n) AS payment_metrics;"
    return query, params


def compile_reply(reply):
    return compile_plan(json.loads(reply))


PERIOD_NAME = r"(?:上半年|下半年|第?\s*[一二三四1-4]\s*季度)"
PERIOD = re.compile(rf"(\d{{4}})\s*年\s*({PERIOD_NAME})")
REGION_NAMES = {"全巴西": "BR", "全国": "BR", "圣保罗州": "SP", "里约热内卢州": "RJ", "米纳斯吉拉斯州": "MG"}
REGION_TOKEN = re.compile("|".join(REGION_NAMES) + r"|(?<![A-Za-z])([A-Z]{2})(?![A-Za-z])(?:\s*州)?")
NUMBER = r"(?:\d+|[一二两三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九])"
OTHER_PERIOD = re.compile(
    rf"(?:最近|过去的?|近)\s*{NUMBER}\s*个?(?:月|季度|星期|周|天|年)(?:内)?|"
    rf"{PERIOD_NAME}|(?:上|下|本)个?(?:月|季度|星期|周)|去年|今年|前年|昨天|今天|"
    rf"\d{{4}}[-/]\d{{1,2}}(?:[-/]\d{{1,2}})?|(?:\d{{4}}\s*年\s*)?{NUMBER}\s*月(?:\s*\d+\s*[日号])?|"
    rf"\d{{4}}\s*年|{NUMBER}\s*(?:天|周)(?:内)?"
)
FIELD = r"(?:时间范围|时间段|时间|时段|时期|日期|季度|半年|地区范围|地区|区域|指标|口径)"
FIELD_LIST = rf"{FIELD}(?:\s*(?:和|与|及|、|跟)\s*{FIELD})*"
KEEP = r"(?:保持不变|保持原样|不变|照旧|同上|沿用|不动|不改)"
SAME_SCOPE = re.compile(
    rf"{FIELD_LIST}\s*(?:都|均|仍)?\s*{KEEP}|(?:继续用|沿用)\s*(?:(?:之前|上次|上轮|原来)的?)?{FIELD_LIST}|"
    rf"(?:同一|相同的?|同样的|原来的?|上次的|上轮的|这|该)(?:个|段)?{FIELD}|同期"
)
REGION_REFERENCE = re.compile(
    rf"(?P<which>这些|那些|上述|所选的?|已选的?|原来的?|同一|相同的?|这|那|该)"
    rf"\s*(?P<count>{NUMBER})?\s*个?(?:州|地区|区域)"
)
REGION_GROUP = re.compile(rf"(?P<count>{NUMBER})\s*个?(?:州|地区|区域|地(?=分别|各|都))")
ADD_VERB = r"(?:加(?:进[来去]|上|入)|追加|添加|增加|补上|带上|算(?:上|进[来去]|入)|纳入)"
ADD_BEFORE = re.compile(rf"(?:{ADD_VERB}|加)\s*$")
ADD_AFTER = re.compile(r"\s*(?:(?:也|都|再|还|一起|一并|同时)\s*)*" + ADD_VERB)
REPLACE_BEFORE = re.compile(r"(?:只|仅)(?:看|算|留|保留|要)\s*$|(?:换|改)(?:为|成|到)\s*$")
FILTER_WORDS = re.compile(
    rf"(?:[\s，。、！？,.!?]|{ADD_VERB}|加|{KEEP}|"
    r"请|那就|现在|把|将|只|仅|仍然|仍|再|也|都|还是|继续|保持|保留|留着|"
    r"换成|换到|换为|换|改成|改为|改到|(?:改|换|再)(?:问|查)|改|看|查|算|统计|限定|"
    r"同样|相同|原来|上次|原|这个|该|其他|其它|其余|别的|条件|"
    r"时间|地区|区域|州|范围|指标|口径|算法|两地|各地|分别|各自|一起|"
    r"再来|一下|一次|一遍|就行|就好|以及|和|与|的|呢|吧)*"
)


def without_scope_references(text):
    return SAME_SCOPE.sub(" ", REGION_REFERENCE.sub(" ", text))


def is_filter_request(question):
    """Ignore known filter spans, including unsupported dates that require clarification."""
    text = OTHER_PERIOD.sub(" ", PERIOD.sub(" ", question))
    text = without_scope_references(REGION_TOKEN.sub(" ", text))
    return FILTER_WORDS.fullmatch(REGION_GROUP.sub(" ", text)) is not None


def region_reference_count(match):
    text = match["count"]
    if not text:
        return 1 if match[0] in ("这个州", "那个州", "该州") else None
    digits = text.translate(str.maketrans("一二两三四五六七八九", "1223456789"))
    tens, ten, ones = digits.partition("十")
    return int(tens or 1) * 10 + int(ones or 0) if ten else int(digits)


def reporting_period(question, previous=None):
    """Return the inclusive start, exclusive end, and source of the reporting period."""
    periods = PERIOD.findall(question)
    other_dates = OTHER_PERIOD.search(PERIOD.sub("", question))
    if len(periods) > 1 or other_dates:
        raise ValueError("请指定一个带年份的半年或季度，例如 2018 年第二季度。")
    if periods:
        year_text, period = periods[0]
        half_year = period.endswith("半年")
        if half_year:
            month = 1 if period == "上半年" else 7
            months = 6
        else:
            digit = re.search(r"[一二三四1-4]", period)[0].translate(str.maketrans("一二三四", "1234"))
            month = (int(digit) - 1) * 3 + 1
            months = 3
        year = int(year_text)
        next_year, next_month = divmod(month - 1 + months, 12)
        start = date(year, month, 1).isoformat()
        end = date(year + next_year, next_month + 1, 1).isoformat()
        return start, end, "question"
    rest = without_scope_references(question)
    if previous and previous.get("start_date") and not re.search(r"年|月|季|周|最近|日期|时间|昨天|今天|天内", rest):
        return previous["start_date"], previous["end_date_exclusive"], "previous_question"
    raise ValueError("想查哪段时间？请给出年份和半年或季度。")


def reporting_regions(question, previous=()):
    """Apply an explicit selection, an addition to the previous list, or a reference to it."""
    regions = []
    matches = list(REGION_TOKEN.finditer(question))
    for match in matches:
        code = match[1] or REGION_NAMES[match[0]]
        if code not in REGIONS:
            raise ValueError("请使用巴西的两位州代码，或写“全国”。")
        if code not in regions:
            regions.append(code)
    rest = without_scope_references(REGION_TOKEN.sub(" ", question))
    counts = list(REGION_GROUP.finditer(rest)) if regions else []
    if counts:
        rest = REGION_GROUP.sub(" ", rest)
    if re.search(r"州|省|城市|市|不含|不包括|排除|除去|除了|去掉|移除|以外|之外|除.+外|不(?:要|用)?(?:加|看|算|选|保留)", rest):
        raise ValueError("请指定要纳入的地区，例如全国、圣保罗州或两位州代码。")
    if regions:
        adding = any(ADD_BEFORE.search(question[:m.start()]) or ADD_AFTER.match(question[m.end():]) for m in matches)
        if adding:
            if not previous or any(REPLACE_BEFORE.search(question[:m.start()]) for m in matches):
                raise ValueError("请列出最终要查询的完整地区列表。")
            regions = list(dict.fromkeys([*previous, *regions]))
        if any(region_reference_count(label) != len(regions) for label in counts):
            raise ValueError("给出的地区数量与州列表不同，请列出最终要查询的地区。")
        return regions, "question"
    if previous and not re.search(r"地区|区域", rest) and not REGION_GROUP.search(rest):
        for reference in REGION_REFERENCE.finditer(question):
            count = region_reference_count(reference)
            if count is not None and count != len(previous):
                raise ValueError("上轮地区数量与这次指代不同，请指定要查询的州。")
        return list(previous), "previous_question"
    raise ValueError("想看全巴西还是某个州？可以写“全国”或州代码。")


def resolve_explicit_filters(plan, question, previous):
    """Resolve one region for the original payment-plan experiments."""
    if not isinstance(plan, dict):
        raise ValueError("Expected a metric plan object.")
    start, end, time_source = reporting_period(question, previous)
    regions, region_source = reporting_regions(question, [previous["region"]] if previous else [])
    if len(regions) != 1:
        raise ValueError("This payment query needs one customer region.")
    effective = {**plan, "start_date": start, "end_date_exclusive": end, "region": regions[0]}
    return effective, {"period": time_source, "region": region_source}
