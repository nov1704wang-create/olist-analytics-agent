"""Resolve a calendar-quarter comparison and calculate the change in paid BRL."""

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re

from payment_plan import PERIOD, reporting_period


BASE = r"(?:上(?:一个|一|个)?季(?:度)?|前一(?:个)?季(?:度)?|上一?期)"
CURRENT = r"(?:本季(?:度)?|本期|当前季(?:度)?|当季|这(?:个|一)?季(?:度)?)"
PAIR = re.compile(r"(?:这|那|上述|原来这)(?:两|2)(?:个)?(?:季度|季|期)")
STOP = re.compile(r"(?:取消|关闭|停止|不用|不做|不要|不再|先不)(?:再)?(?:进行|做|看|算)?(?:季度)?(?:环比|对比|比较)")
SINGLE = r"(?:只|仅|单独|单)(?:看|查|报|要|统计)"
AGAIN = re.compile(r"(?:继续|再|重新)(?:对比|比较|比)(?:一下|一次|一遍)?")
QUARTER_PROMPT = "想以哪个自然季度为本期？请给出年份和季度，例如 2018 年第二季度。"
OTHER_METRIC = re.compile(r"平均|单均|每单|客单价|订单数|订单量|笔数|复购|回购")
COMPARE_MODES = ("compare", "previous_compare")


def comparison_request(question, previous):
    """Keep relative comparison dates out of the parser for the current period."""
    base = re.search(BASE, question)
    stopping = STOP.search(question)
    explicit_compare = ("环比" in question or AGAIN.search(question) or
                        (base and re.search(r"比|较|差|涨|跌|增|降|变化", question)))
    if stopping:
        mode = "previous" if re.search(SINGLE + r"\s*" + BASE, question) else "current"
    elif explicit_compare:
        mode = "compare"
        # In “上季度的环比”, the referenced quarter is the new current quarter.
        if (base and "环比" in question and not question[:base.start()].rstrip().endswith(("和", "跟", "与", "比", "较"))
                and not re.search(r"相比|对比|比较", question[base.end():].replace("环比", ""))):
            mode = "previous_compare"
    elif base:
        mode = "previous"
    elif re.search(SINGLE + r"\s*" + CURRENT, question):
        mode = "current"
    elif previous.get("comparison") and re.search(SINGLE + r"\s*\d{4}\s*年", question):
        mode = "current"
    elif previous.get("comparison") and PAIR.search(question):
        mode = "compare"
    else:
        return None, question
    text = STOP.sub(" ", question)
    text = PAIR.sub(" ", text)
    text = re.sub(BASE + "|" + CURRENT, " ", text)
    if not PERIOD.search(text):
        text = re.sub(r"(?:按)?(?:自然)?季度\s*(?=环比)", " ", text)
    return mode, text.replace("环比", " ")


def preceding_quarter(start, end):
    first = date.fromisoformat(start)
    stop = date.fromisoformat(end)
    last = stop - timedelta(days=1)
    if (first.day != 1 or first.month not in (1, 4, 7, 10)
            or last.year != first.year or last.month != first.month + 2
            or stop.day != 1 or first == date.min):
        raise ValueError(QUARTER_PROMPT)
    prior_last = first - timedelta(days=1)
    prior_start = prior_last.replace(month=prior_last.month - 2, day=1)
    return {"start_date": prior_start.isoformat(), "end_date_exclusive": start}


def resolve_period(question, previous, mode, comparing):
    fields = {"comparison": {"kind": "previous_quarter"}} if comparing else {}
    try:
        start, end, _ = reporting_period(question, previous)
        fields.update(start_date=start, end_date_exclusive=end)
        if mode in ("previous", "previous_compare"):
            fields.update(preceding_quarter(start, end))
        if comparing:
            fields["comparison"].update(preceding_quarter(fields["start_date"], fields["end_date_exclusive"]))
    except ValueError as exc:
        return fields, QUARTER_PROMPT if comparing or mode == "previous" else str(exc)
    return fields, None


def amount_change(current_text, previous_text):
    current = Decimal(current_text)
    previous = Decimal(previous_text)
    difference = current - previous
    pct = None
    if previous:
        pct = format((difference * 100 / previous).quantize(Decimal(".01"), rounding=ROUND_HALF_UP), "f")
    return {"current_paid_brl": current_text, "previous_paid_brl": previous_text,
            "change_brl": format(difference, ".2f"), "change_pct": pct}
