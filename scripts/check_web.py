"""Exercise the real Olist web app in two windows of one Chrome profile."""

import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
CASES = {
    "A1": "2018 年第二季度，圣保罗州信用卡实付总额是多少？",
    "A2": "和上个季度比呢？",
    "A3": "换成借记卡呢？",
    "A4": "只看本期。",
    "B1": "全国的支付总额，和上季度比呢？",
    "B2": "2018 年第一季度。",
    "C1": "2018 年上半年，圣保罗州信用卡订单金额是多少？",
    "C2": "只算信用卡付的那部分",
    "C3": "信用卡订单金额呢？",
    "C4": "用过信用卡的订单按整单实付",
    "D1": "2018 年第一季度，SP 已送达订单的信用卡实付总额环比如何？",
    "D2": "RJ 也加进来。",
    "E1": "2016 年第四季度，圣保罗州借记卡支付总额比上季度多多少？",
    "E2": "2016 年第一季度，圣保罗州借记卡支付总额比上季度多多少？",
    "R1": "2018 年上半年，圣保罗州的期间复购率是多少？",
    "CHAT": "我今天有点累，可以讲个笑话吗？",
    "CHAT2": "再来一个",
    "A5": "和上个季度比呢？",
}


def create_window_session(page, navigate):
    with page.expect_response(lambda r: urlsplit(r.url).path == "/api/sessions" and r.request.method == "POST") as event:
        navigate()
    response = event.value
    assert response.status == 201
    expect(page.locator("#connection")).to_have_text("本地会话 · 0 轮问答")
    return response.json()["session_id"]


def new_query(page):
    page.locator("#history-page").click()
    expect(page.locator("#history-view")).to_be_visible()
    page.locator("#new-chat").click()


def submit(page, session_id, key, via, log):
    question = CASES[key]
    path = f"/api/sessions/{session_id}/messages"
    with page.expect_response(lambda r: urlsplit(r.url).path == path and r.request.method == "POST", timeout=330_000) as event:
        if via in ("input", "enter"):
            textbox = page.get_by_role("textbox", name="输入运营问题")
            textbox.fill(question)
            if via == "enter":
                textbox.press("Enter")
            else:
                page.get_by_role("button", name="发送", exact=True).click()
        elif via == "example":
            selector = ".example[data-question=" + json.dumps(question, ensure_ascii=False) + "]"
            page.locator(selector).click()
        else:
            page.get_by_role("button", name=question, exact=True).click()
    response = event.value
    assert response.ok, (key, response.status, response.text())
    turn = response.json()
    assert turn["question"] == question
    article = page.locator(f"#turn-{turn['number']}")
    expect(article).to_be_visible()
    expect(page.locator("#new-chat")).to_be_enabled()
    if turn["result"]["action"] != "chat":
        expect(article.locator("summary")).to_contain_text(f"{len(turn['queries'])} 次 SQL 查询")
    log[key] = {"turn": turn["number"], "question": question, "action": turn["result"]["action"],
                "state": turn["result"]["state"], "records": turn["result"].get("records"),
                "comparison": turn["result"].get("comparison_records"), "message": turn["result"].get("message"),
                "choices": turn["choices"], "queries": turn["queries"]}
    return turn, article


def check_calls(turn, region, dates, method=None, scope="method_amount"):
    template = "payments_by_method.sql" if method else "order_payments.sql"
    sql = (ROOT / "sql/benchmark" / template).read_text(encoding="utf-8")
    calls = []
    for start, end in dates:
        params = {"region": region, "start_date": start, "end_date": end}
        if method:
            params.update(payment_type=method, amount_scope=scope)
        calls.append({"sql": sql, "params": params})
    assert turn["queries"] == calls, turn["question"]


def check_comparison(turn, article, amounts):
    fields = ("current_paid_brl", "previous_paid_brl", "change_brl", "change_pct")
    assert turn["result"]["comparison_records"]["SP"] == dict(zip(fields, amounts))
    for amount in amounts[:3]:
        expect(article).to_contain_text(f"{float(amount):,.2f}")
    expect(article).to_contain_text("+" + amounts[3] + "%")


def check_bars(turn, article):
    pairs = turn["result"]["comparison_records"]
    keys = ("current_paid_brl", "previous_paid_brl")
    maximum = max(float(pair[key]) for pair in pairs.values() for key in keys)
    for region, pair in pairs.items():
        if len(pairs) == 1:
            group = article.locator(".comparison").first
        else:
            group = article.locator(".comparison").filter(
                has=article.page.get_by_role("heading", name=f"（{region}）", exact=False))
        for i, key in enumerate(keys):
            row = group.locator(".bar-row").nth(i)
            expect(row.locator(".bar-amount")).to_have_text(f"{float(pair[key]):,.2f}")
            track = row.locator(".bar-track").bounding_box()["width"]
            fill = row.locator(".bar-fill").evaluate("node => node.getBoundingClientRect().width")
            expected = track * float(pair[key]) / maximum if maximum else 0
            assert track > 0 and abs(fill - expected) < 1, (region, key, fill, expected)


def run(args):
    base = args.url.rstrip("/")
    log, errors, external = {}, [], []
    quarter = ("2018-04-01", "2018-07-01")
    prior = ("2018-01-01", "2018-04-01")
    half = [("2018-01-01", "2018-07-01")]

    def screenshot(surface, name):
        if args.screenshots:
            args.screenshots.mkdir(parents=True, exist_ok=True)
            surface.screenshot(path=args.screenshots / (name + ".png"))

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel)
        ctx = browser.new_context(viewport={"width": 1440, "height": 920}, locale="zh-CN")
        def local_only(route):
            target = urlsplit(route.request.url)
            if target.scheme in ("http", "https") and target.netloc != urlsplit(base).netloc:
                external.append(route.request.url)
                route.abort()
            else:
                route.continue_()
        ctx.route("**/*", local_only)
        ctx.on("page", lambda p: p.on("pageerror", lambda error: errors.append(str(error))))
        a = ctx.new_page()
        a_id = create_window_session(a, lambda: a.goto(base))
        expect(a.locator("#home-composer #composer")).to_be_visible()
        screenshot(a, "desktop-home")
        for width, height in [(320, 568), (390, 844)]:
            a.set_viewport_size({"width":width, "height":height})
            assert a.evaluate("document.documentElement.scrollWidth === innerWidth")
            button = a.locator("#send").bounding_box()
            assert 0 <= button["y"] and button["y"] + button["height"] <= height
        screenshot(a, "mobile-home")
        a.set_viewport_size({"width":1440, "height":920})
        # The popup shares cookies, localStorage, and origin with the first window.
        with a.expect_popup() as popup:
            a.evaluate("window.open('about:blank','second-workspace','popup,width=1100,height=850')")
        b = popup.value
        b_id = create_window_session(b, lambda: b.goto(base))
        assert a_id != b_id

        a1, card = submit(a, a_id, "A1", "example", log)
        assert a1["result"]["records"]["SP"]["total_paid_brl"] == "1050388.22"
        expect(card).to_contain_text("1,050,388.22")
        expect(a.locator("#conversation-dock #composer")).to_be_visible()
        check_calls(a1, "SP", [quarter], "credit_card")
        a2, card = submit(a, a_id, "A2", "button", log)
        check_comparison(a2, card, ("1050388.22", "939177.48", "111210.74", "11.84"))
        check_bars(a2, card)
        check_calls(a2, "SP", [quarter, prior], "credit_card")
        screenshot(a, "credit-comparison")
        screenshot(card.locator(".answer-card"), "credit-result")
        card.locator("summary").click()
        expect(card.locator(".sql")).to_have_text(a2["queries"][0]["sql"].strip())
        expect(card.locator(".params")).to_have_count(2)
        for i, q in enumerate(a2["queries"]):
            for k, v in q["params"].items():
                expect(card.locator(".params").nth(i)).to_contain_text(f"{k}={v}")

        b1, card = submit(b, b_id, "B1", "enter", log)
        expect(b.locator("#question")).to_be_focused()
        assert b1["result"]["action"] == "clarify" and b1["queries"] == []
        assert b1["result"]["state"] == {"intent":"payments", "regions":["BR"], "comparison":{"kind":"previous_quarter"}}
        expect(card).to_contain_text("哪个自然季度")
        card.locator("summary").click()
        expect(card).to_contain_text("本轮数据库调用为 0 次")

        a3, card = submit(a, a_id, "A3", "button", log)
        check_comparison(a3, card, ("19164.15", "11774.95", "7389.20", "62.75"))
        check_calls(a3, "SP", [quarter, prior], "debit_card")
        assert abs(card.bounding_box()["y"] - a.locator("#chat-scroll").bounding_box()["y"]) <= 10
        expect(a.locator("#turn-2 details")).to_have_attribute("open", "")
        expect(a.locator("#conditions")).to_contain_text("借记卡")
        screenshot(a, "quarter-comparison")
        a.locator("#history-page").click()
        a.locator("#history button").nth(1).click()
        expect(a.locator("#history [aria-current=true] span")).to_have_text(CASES["A2"])
        expect(a.locator("#conditions-title")).to_have_text("第 2 轮查询条件")
        expect(a.locator("#conditions")).to_contain_text("信用卡")
        expect(a.locator("#turn-2 .sql")).to_be_visible()
        expect(a.locator("#review-message")).to_contain_text("追问将沿用第 3 轮条件")
        expect(a.locator("#followups")).to_be_hidden()
        a.locator("#return-latest").click()
        expect(a.locator("#conditions")).to_contain_text("借记卡")
        expect(a.locator("#review-notice")).to_be_hidden()
        expect(a.locator("#followups")).to_be_visible()
        b2, card = submit(b, b_id, "B2", "input", log)
        check_calls(b2, "BR", [prior, ("2017-10-01", "2018-01-01")])
        assert b2["result"]["comparison_records"]["BR"]["current_paid_brl"] == "3165795.74"
        expect(card).to_contain_text("3,165,795.74")

        url = f"{base}/api/sessions/{a_id}"
        body = {"question": CASES["A3"], "request_id": a3["request_id"], "expected_turns": 2}
        assert ctx.request.post(url + "/messages", data=body).json() == a3
        assert len(ctx.request.get(url).json()["turns"]) == 3
        assert ctx.request.post(url + "/messages", data={"question": "和上季度比呢？", "expected_turns": 0}).status == 409

        c_id = create_window_session(b, lambda: new_query(b))
        assert c_id not in (a_id, b_id)
        expect(b.locator("#home-composer #composer")).to_be_visible()
        expect(b.locator("#context")).to_be_hidden()
        expect(b.locator("#transcript article")).to_have_count(0)
        c1, card = submit(b, c_id, "C1", "input", log)
        assert c1["queries"] == [] and c1["choices"] == [CASES["C2"], CASES["C4"]]
        expect(card.locator(".choices button")).to_have_count(2)
        screenshot(b, "payment-clarification")
        c2, card = submit(b, c_id, "C2", "button", log)
        check_calls(c2, "SP", half, "credit_card")
        assert c2["result"]["records"]["SP"]["total_paid_brl"] == "1989565.70"
        expect(card).to_contain_text("1,989,565.70")
        c3, _ = submit(b, c_id, "C3", "input", log)
        assert c3["queries"] == []
        c4, card = submit(b, c_id, "C4", "button", log)
        check_calls(c4, "SP", half, "credit_card", "order_total")
        assert c4["result"]["records"]["SP"]["total_paid_brl"] == "2015065.78"
        expect(card).to_contain_text("2,015,065.78")
        assert len(ctx.request.get(url).json()["turns"]) == 3

        a.set_viewport_size({"width":390, "height":844})
        assert a.evaluate("document.documentElement.scrollWidth === innerWidth")
        a.locator("#filter-toggle").click()
        expect(a.locator("#context")).to_be_visible()
        expect(a.locator("#conditions")).to_contain_text("圣保罗州")
        a.locator("#context .drawer-close").click()
        a.locator("#history-page").click()
        expect(a.locator("#history-view")).to_be_visible()
        a.locator("#history .history-item").last.click()
        expect(a.locator("#turn-3")).to_be_visible()
        screenshot(a, "mobile-comparison")

        a.locator("#history-page").click()
        expect(a.locator("#history-view")).to_be_visible()
        a.locator("#history button").nth(1).click()
        a.locator("#filter-toggle").click()
        expect(a.locator("#conditions")).to_contain_text("信用卡")
        a.locator("#context .drawer-close").click()
        a4, card = submit(a, a_id, "A4", "input", log)
        check_calls(a4, "SP", [quarter], "debit_card")
        expect(card.locator(".metric.highlight")).to_contain_text("19,164.15")
        expect(a.locator("#review-notice")).to_be_hidden()

        d_id = create_window_session(b, lambda: new_query(b))
        submit(b, d_id, "D1", "input", log)
        d2, card = submit(b, d_id, "D2", "input", log)
        assert set(d2["result"]["comparison_records"]) == {"SP", "RJ"}
        expect(card).to_contain_text("+24.14%")
        expect(card).to_contain_text("环比下降")
        expect(card).to_contain_text("-2.47%")
        check_bars(d2, card)
        e_id = create_window_session(b, lambda: new_query(b))
        for key, current in [("E1", "241.73"), ("E2", "0.00")]:
            turn, card = submit(b, e_id, key, "input", log)
            pair = turn["result"]["comparison_records"]["SP"]
            assert (pair["current_paid_brl"], pair["previous_paid_brl"], pair["change_pct"]) == (current, "0.00", None)
            expect(card).to_contain_text("上期为零，环比无法计算")
            expect(card.locator(".comparison")).not_to_contain_text("%")
            check_bars(turn, card)

        r_id = create_window_session(b, lambda: new_query(b))
        repurchase, card = submit(b, r_id, "R1", "example", log)
        pct = repurchase["result"]["records"]["SP"]["repurchase_pct"]
        expect(card.locator(".metric.highlight")).to_contain_text("期间复购率")
        expect(card.locator(".metric.highlight dd")).to_have_text(pct + "%")

        chat, card = submit(a, a_id, "CHAT", "input", log)
        assert chat["result"]["action"] == "chat" and chat["queries"] == []
        assert chat["result"]["state"] == a4["result"]["state"]
        expect(card).to_contain_text("Olist 助手")
        expect(card).not_to_contain_text("SQL 查询")
        expect(a.locator("#conditions")).to_contain_text("借记卡")

        next_chat, card = submit(a, a_id, "CHAT2", "input", log)
        assert next_chat["result"]["action"] == "chat" and next_chat["queries"] == []
        expect(card.locator(".answer-message")).not_to_be_empty()

        a5, card = submit(a, a_id, "A5", "button", log)
        check_comparison(a5, card, ("19164.15", "11774.95", "7389.20", "62.75"))
        check_calls(a5, "SP", [quarter, prior], "debit_card")

        docs = ctx.new_page()
        docs.goto(base + "/docs")
        expect(docs.locator("#swagger-ui .opblock")).to_have_count(3, timeout=20_000)
        assert not errors, errors
        assert not external, external
        version = browser.version
        browser.close()
    return {"checked_at": datetime.now().astimezone().isoformat(), "browser": version, "url":base,
            "application_sha256": {p:sha256((ROOT/p).read_bytes()).hexdigest() for p in
                                  ("scripts/ask.py","scripts/serve_web.py","web/index.html","web/assets/console.js","web/assets/console.css")},
            "same_profile_separate_windows": True, "distinct_sessions": True, "new_chat_resets_state": True,
            "retry_counted_once": True, "stale_turn_rejected": True, "mobile_viewport": [390,844],
            "historical_conditions_match": True, "expanded_sql_preserved": True, "followup_uses_latest": True,
            "comparison_bars_checked": ["positive", "negative", "multiple_regions", "zero_baseline", "both_zero"],
            "swagger_operations": 3, "external_requests": external, "browser_errors": errors, "turns":log}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--channel", default="chrome", help="Installed Chromium browser, e.g. chrome or msedge")
    parser.add_argument("--save", type=Path)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.save and args.save.exists():
        parser.error("Choose a new output path to preserve the existing run.")
    report = run(args)
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        with args.save.open("x", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
    print(f"{len(report['turns'])} real browser turns, two isolated windows, SQL evidence, retry, mobile and Swagger checks passed.")
