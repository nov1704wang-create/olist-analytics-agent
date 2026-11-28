"""Resolve a single Olist payment method and the amount to count for each matching order."""

import re


METHODS = {
    "credit_card": ("信用卡", r"信用卡|贷记卡|credit[ _-]?card"),
    "debit_card": ("借记卡", r"借记卡|储蓄卡|debit[ _-]?card"),
    "voucher": ("代金券", r"代金券|优惠券|礼品券|购物券|voucher"),
    "boleto": ("银行缴款单", r"银行缴款单|银行票据|银行付款单|boleto"),
    "not_defined": ("未定义支付方式", r"未定义支付方式|not[ _-]defined"),
}
METHOD = re.compile("|".join(f"(?P<{key}>{pattern})" for key, (_, pattern) in METHODS.items()), re.I)
UNSUPPORTED = re.compile(r"现金|微信|支付宝|转账|转帐|银行卡|花呗|比特币|电子钱包|苹果支付|"
                         r"pix|cash|paypal|apple\s*pay", re.I)
FIELD = r"(?:支付|付款)(?:方式|渠道|类型)"
RESET = re.compile(rf"(?:清除|清空|取消|去掉|移除|解除)(?:对)?{FIELD}(?:的)?(?:筛选|限制|过滤|条件)?|"
                   rf"(?:不限(?:制)?|不再限制|不限定|不区分|不分){FIELD}|{FIELD}(?:不限(?:制)?|不再限制|不限定)|"
                   rf"(?:恢复|切回|改回|换回|看|统计)(?:为|到)?(?:全部|所有)(?:的)?{FIELD}|"
                   rf"(?:全部|所有){FIELD}(?:一起|都算|都看|合计|汇总|的?支付总额)?")
SHORT_RESET = re.compile(r"(?:那就|那|再)?(?:恢复|切回|改回|换回)(?:为|到)?(?:全部|所有)[。！？?!.]*")
EXCLUDE = r"(?:不包含|不包括|不含|排除|除去|除了|去掉|移除|不(?:要|用)?(?:看|算|选|保留)|不要|不使用|不用|非)"
NEVER_USED = r"(?:从未|没有|没|未)(?:使用过?|用过?|刷过?)"
EXCLUDED_METHOD = re.compile(rf"(?:{EXCLUDE}(?:所有|任何)?(?:使用过?|用过?|刷过?|含有)?|{NEVER_USED})@"
                             r"|@(?:以外|之外|除外|不要)")
NEGATED_ORDER = re.compile(rf"{NEVER_USED}@|{EXCLUDE}(?:所有|任何)?(?:用过|使用过|刷过|含有)@"
                           r"|(?:整单|整笔订单|订单).{0,4}(?:不含|不包含)@")
REPLACEMENT = re.compile(rf"{EXCLUDE}@[，,、。]?(?:改看|改用|只看|只算|只用|换成|改成|换为|切换到)@")
WHOLE = re.compile(r"整[笔张个]?单|整笔订单|全单|(?:这些|这批|那些|该类|此类|这类)?订单(?:的)?(?:全部|所有|整体|全额)(?:实付|支付|付款|金额)|"
                   r"(?:全部|所有|各种|其他|其它)(?:的)?(?:支付|付款)?方式.{0,8}(?:一起|合计|合起来|一共|总共|都算|也算|算上|加[起上])|"
                   r"(?:用过|使用过|刷过|包含|含有)@(?:支付|付款)?的?订单.{0,10}(?:一共|总共|共付|合计|总实付)")
PART = re.compile(r"(?:那|这)(?:一)?部分|(?:支付|付款)(?:记录|流水)(?:本身|的金额)?|(?:只|仅)(?:统计|计入|算|计|看)(?:由|用)?@(?:所)?(?:支付|付|刷)|"
                  r"@(?:的)?(?:支付|付款|实付)(?:的)?(?:总额|金额|总计|合计)|@(?:一共|总共|合计)?付了多少")
AMBIGUOUS_ORDER = re.compile(r"@(?:支付|付款|结算)?的?订单|(?:用过|使用过|刷过|包含|含有)@的?订单")


def payment_change(question, previous):
    """None inherits the current filter. An empty mapping explicitly clears it."""
    marked = METHOD.sub("@", question)
    marked = re.sub(r"\s+", "", marked)
    mentions = [m.lastgroup for m in METHOD.finditer(question)]
    methods = set(mentions)
    if len(mentions) == 2 and re.search(r"(?:从|把|由|将)@(?:支付|付款)?(?:换成|改成|改为|换为|切换到)@", marked):
        methods = {mentions[-1]}
    active = previous.get("intent") == "payments"
    prior_scope = previous.get("amount_scope") if active else None
    prior_method = previous.get("payment_type") if active else None
    replacement = REPLACEMENT.search(marked)
    if len(mentions) == 2 and len(methods) == 2 and replacement and not UNSUPPORTED.search(question):
        # The second method explicitly replaces the excluded one.
        remaining = marked[replacement.end():]
        if not remaining.strip("呢吗？?。！!，, "):
            return {"payment_type": mentions[1], "amount_scope": "method_amount"}
    if len(methods) > 1 or UNSUPPORTED.search(question):
        return {"amount_scope": "choose_method"}

    method = next(iter(methods), prior_method)
    if method and EXCLUDED_METHOD.search(marked):
        if NEGATED_ORDER.search(marked) and re.search(r"订单|整单", marked):
            scope = "without_method_orders"
        elif re.search(r"(?:支付|付款)(?:记录|流水)|(?:其他|其它|剩余)(?:的)?支付方式", marked):
            scope = "other_methods"
        elif AMBIGUOUS_ORDER.search(marked) or re.search(r"整单|整笔订单", marked):
            scope = "pending_exclusion"
        else:
            scope = "other_methods"
        return {"payment_type": method, "amount_scope": scope}
    if prior_scope == "pending_exclusion" and not methods:
        if re.search(r"前者|第一种|前一种|支付记录", marked):
            return {"payment_type": prior_method, "amount_scope": "other_methods"}
        if re.search(r"后者|第二种|后一种|整笔订单|整单", marked):
            return {"payment_type": prior_method, "amount_scope": "without_method_orders"}
    # “全部支付方式” alone clears the selection. On a specified order cohort it can describe the amount.
    named_orders = bool(re.search(r"订单|整单|全单", marked))
    if (not methods and not named_orders and RESET.search(marked)) or (active and SHORT_RESET.fullmatch(marked)):
        return {}
    if WHOLE.search(marked) or (prior_scope == "pending" and re.search(r"后者|后一种|第二种", marked)):
        scope = "order_total"
    elif RESET.search(marked):
        return {}
    elif PART.search(marked) or (prior_scope == "pending" and re.search(r"前者|前一种|第一种", marked)):
        scope = "method_amount"
    elif methods and AMBIGUOUS_ORDER.search(marked):
        scope = "pending"
    elif methods:
        scope = prior_scope if prior_scope in ("method_amount", "order_total", "pending") else "method_amount"
    elif re.search(rf"{FIELD}(?:是|为|选|改|换|设|只)", marked):
        return {"amount_scope": "choose_method"}
    else:
        return None
    if method:
        return {"payment_type": method, "amount_scope": scope}
    # Regular, unfiltered questions can also mention payment records or all orders.
    return {"amount_scope": "choose_method"} if active and prior_scope else None


def region_text(question):
    # The region parser must still see excluded states, even on a payment clarification.
    marked = METHOD.sub("@", question)
    marked = EXCLUDED_METHOD.sub("@", re.sub(r"\s+(?=@)", "", marked))
    marked = UNSUPPORTED.sub("该支付方式", marked.replace("@", "该支付方式"))
    return RESET.sub("", marked)


def scope_label(state):
    method = state.get("payment_type")
    if method is None:
        return "全部支付方式"
    label = METHODS[method][0]
    if state["amount_scope"] == "other_methods":
        return f"只计入{label}以外的支付记录"
    if state["amount_scope"] == "without_method_orders":
        return f"只统计整单未用过{label}的订单实付"
    if state["amount_scope"] == "order_total":
        return f"用过{label}的订单，计入这些订单的全部实付"
    return f"只计入{label}支付记录的金额"


def clarification(state):
    if state.get("amount_scope") == "pending_exclusion":
        record, order = exclusion_choices(state["payment_type"])
        return f"想{record}，还是{order}？"
    if state.get("amount_scope") == "pending":
        name = METHODS[state["payment_type"]][0]
        return f"想只算{name}付的那部分，还是算用过{name}的订单的全部实付（含其他支付方式）？"
    if state.get("amount_scope") == "choose_method":
        names = "、".join(label for label, _ in METHODS.values())
        return f"这次要查哪一种支付方式？可以选{names}，也可以说“恢复全部”。"
    return None


def exclusion_choices(method):
    name = METHODS[method][0]
    return [f"只排除{name}支付记录", f"排除所有用过{name}的整笔订单"]
