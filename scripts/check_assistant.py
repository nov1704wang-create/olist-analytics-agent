"""Check new Chinese questions through the assistant and recompute the expected figures from Olist CSVs."""

import argparse
from collections import Counter, defaultdict
from contextlib import redirect_stdout
import csv
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from unittest.mock import patch

import ask
from ask import HOST, MODEL, OPTIONS, ROUTE_PROMPT, ROUTE_SCHEMA, answer, execute_reply
from generate_payment_sql import api
from olist_db import ROOT, run_query


REFERENCE_TEMPLATES = {"payments": "sql/benchmark/order_payments.sql", "repurchase": "sql/benchmark/period_repurchase.sql"}
REFERENCE_METHOD_TEMPLATE = "sql/benchmark/payments_by_method.sql"
MESSAGE_TERMS = {"metric": ("指标", "衡量"), "period": ("哪段时间", "半年", "季度", "年份"), "cost": ("成本",)}


def delivered_orders():
    folder = ROOT / "data/olist-v2"
    with (folder / "olist_customers_dataset.csv").open(encoding="utf-8-sig", newline="") as f:
        buyers = {r["customer_id"]: (r["customer_unique_id"], r["customer_state"]) for r in csv.DictReader(f)}
    paid = defaultdict(dict)
    with (folder / "olist_order_payments_dataset.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            # Preserve each raw payment row, including multiple rows of the same type.
            paid[row["order_id"]].setdefault(row["payment_type"], []).append(Decimal(row["payment_value"]))
    with (folder / "olist_orders_dataset.csv").open(encoding="utf-8-sig", newline="") as f:
        return [(r["order_purchase_timestamp"][:10], *buyers[r["customer_id"]], paid.get(r["order_id"]))
                for r in csv.DictReader(f) if r["order_status"] == "delivered"]


def fixed(value, places):
    return format(value.quantize(Decimal(places), rounding=ROUND_HALF_UP), "f")


def reference_records(orders, spec):
    records = {}
    for region in spec["regions"]:
        sample = [(buyer, paid) for day, buyer, state, paid in orders
                  if spec["start_date"] <= day < spec["end_date_exclusive"] and (region == "BR" or region == state)]
        if spec["intent"] == "repurchase":
            buyers = Counter(buyer for buyer, _ in sample)
            repeat = sum(count >= 2 for count in buyers.values())
            records[region] = {"delivered_orders": str(len(sample)), "buyers": str(len(buyers)),
                               "repeat_buyers": str(repeat),
                               "repurchase_pct": fixed(Decimal(100 * repeat) / len(buyers), ".0001") if buyers else None}
        else:
            method = spec.get("payment_type")
            payments = []
            for _, by_type in sample:
                if not by_type:
                    continue
                scope = spec.get("amount_scope")
                if scope == "other_methods":
                    parts = [values for key, values in by_type.items() if key != method]
                elif scope == "without_method_orders":
                    parts = [] if method in by_type else by_type.values()
                elif method and method not in by_type:
                    parts = []
                else:
                    parts = (by_type[method],) if scope == "method_amount" else by_type.values()
                if not parts:
                    continue
                payments.append(sum(value for group in parts for value in group))
            total = sum(payments, Decimal(0))
            records[region] = {"paid_orders": str(len(payments)), "total_paid_brl": fixed(total, ".01"),
                               "avg_paid_per_order_brl": fixed(total / len(payments), ".01") if payments else None}
    return records


def reference_comparison(orders, spec, current):
    prior = reference_records(orders, {**spec, **spec["comparison"]})
    changes = {}
    for region in spec["regions"]:
        now = Decimal(current[region]["total_paid_brl"])
        then = Decimal(prior[region]["total_paid_brl"])
        changes[region] = {"current_paid_brl": fixed(now, ".01"), "previous_paid_brl": fixed(then, ".01"),
                           "change_brl": fixed(now - then, ".01"),
                           "change_pct": fixed(100 * (now - then) / then, ".01") if then else None}
    return changes


def grade(spec, result, calls, orders, case):
    if "intent" in spec:
        template = REFERENCE_METHOD_TEMPLATE if "payment_type" in spec else REFERENCE_TEMPLATES[spec["intent"]]
        sql_hash = sha256((ROOT / template).read_text(encoding="utf-8").encode()).hexdigest()
        scope_params = {key: spec[key] for key in ("payment_type", "amount_scope") if key in spec}
        periods = [spec, spec["comparison"]] if "comparison" in spec else [spec]
        expected_calls = [
            {"sql_sha256": sql_hash, "params": {"region": region, "start_date": period["start_date"],
                                                "end_date": period["end_date_exclusive"], **scope_params}}
            for region in spec["regions"] for period in periods
        ]
        expected = {"action": "query", "state": spec, "records": reference_records(orders, spec), "sql_file": template}
        if "comparison" in spec:
            expected["comparison_records"] = reference_comparison(orders, spec, expected["records"])
        checks = {k: result.get(k) == v for k, v in expected.items()}
        checks["database_calls"] = calls == expected_calls
        if "gold_totals" in case:
            for source, records in (("postgres", result.get("records", {})), ("csv", expected["records"])):
                checks[f"fixed_totals_{source}"] = {r: v["total_paid_brl"] for r, v in records.items()
                                                    if "total_paid_brl" in v} == case["gold_totals"]
        if "comparison" in spec:
            for source, data in (("postgres", result), ("csv", expected)):
                changes = data.get("comparison_records", {})
                if "gold_comparison" in case:
                    checks[f"fixed_comparison_{source}"] = changes == case["gold_comparison"]
                if "gold_period_sum" in case:
                    totals = {r: fixed(Decimal(v["current_paid_brl"]) + Decimal(v["previous_paid_brl"]), ".01")
                              for r, v in changes.items()}
                    checks[f"fixed_period_sum_{source}"] = totals == case["gold_period_sum"]
            if checks["comparison_records"] and checks["state"] and checks["action"]:
                with redirect_stdout(StringIO()) as out:
                    ask.display(result)
                for region, values in expected["comparison_records"].items():
                    pct = values["change_pct"]
                    label = f"{Decimal(pct):+,.2f}%" if pct is not None else "无法计算（上期金额为零）"
                    checks[f"display_{region}"] = all(term in out.getvalue() for term in
                        (f"{region}　本期实付 {Decimal(values['current_paid_brl']):,.2f}",
                         f"上期实付 {Decimal(values['previous_paid_brl']):,.2f}",
                         f"差额 {Decimal(values['change_brl']):+,.2f}", f"环比 {label}"))
    else:
        expected = spec
        checks = {"action": result["action"] == spec["action"],
                  "database_calls": not calls and "records" not in result and "sql_file" not in result}
        if "state" in spec:
            checks["state"] = result["state"] == spec["state"]
        prompt = spec.get("prompt_for")
        message = result.get("message", "")
        if prompt == "exclude_scope":
            checks["message"] = all(term in message for term in ("支付记录", "用过", "整笔订单"))
        elif prompt == "amount_scope":
            name = {"credit_card": "信用卡", "debit_card": "借记卡", "voucher": "代金券",
                    "boleto": "银行缴款单", "not_defined": "未定义支付方式"}[spec["state"]["payment_type"]]
            checks["message"] = all(term in message for term in (name, "那部分", "订单的全部实付"))
        elif prompt == "payment_type":
            checks["message"] = all(term in message for term in ("支付方式", "信用卡", "借记卡"))
        elif prompt == "quarter":
            checks["message"] = all(term in message for term in ("本期", "年份", "季度"))
        elif prompt:
            checks["message"] = any(term in message for term in MESSAGE_TERMS[prompt])
    return expected, [name for name, passed in checks.items() if not passed]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", help="Question file relative to the project root")
    parser.add_argument("--replay", type=Path, help="Reuse the saved model replies and execute against the current database")
    parser.add_argument("--save", type=Path, help="Save the results to a new JSON file")
    args = parser.parse_args()
    saved = json.loads(args.replay.read_text(encoding="utf-8")) if args.replay else {}
    case_name = args.cases or saved.get("case_file", "eval/assistant_cases.json")
    casefile = ROOT / case_name
    cases = json.loads(casefile.read_text(encoding="utf-8"))
    checksum = sha256(casefile.read_bytes()).hexdigest()
    if args.save and args.save.exists():
        parser.error("Choose a new output path to preserve the existing run.")
    if args.replay:
        if saved["cases_sha256"] != checksum:
            parser.error("The question set differs from the saved run.")
        replies = {c["id"]: c["assistant"]["model_reply"] for c in saved["cases"]}
        setup = saved["model_setup"]
    else:
        models = api(HOST, "/api/tags")["models"]
        digest = next(m["digest"] for m in models if m["name"] == MODEL)
        setup = {"model": MODEL, "digest": digest, "options": OPTIONS, "system": ROUTE_PROMPT,
                 "response_format": ROUTE_SCHEMA, "ollama_version": api(HOST, "/api/version")["version"]}
    report = {"started_at": datetime.now().astimezone().isoformat(), "mode": "replay" if args.replay else "live",
              "model_setup": setup, "case_file": case_name, "cases_sha256": checksum, "cases": []}
    report["application_sha256"] = {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in
                                    ("scripts/ask.py", "scripts/payment_plan.py", "scripts/payment_scope.py",
                                     "scripts/quarter_compare.py", "scripts/olist_db.py", "scripts/check_assistant.py",
                                     *REFERENCE_TEMPLATES.values(), REFERENCE_METHOD_TEMPLATE)}
    orders = delivered_orders()
    states = {}
    roots = {}
    dialogues = defaultdict(list)
    for case in cases:
        key, question, spec = case["id"], case["question"], case["expected"]
        previous = states[case["previous"]] if "previous" in case else {}
        # Observe the real application boundary; the original PostgreSQL call still runs.
        with patch.object(ask, "run_query", wraps=run_query) as db:
            if args.replay:
                result = execute_reply(question, previous, replies[key])
            else:
                result = answer(question, previous)
        calls = [{"sql_sha256": sha256(call.args[0].encode()).hexdigest(), "params": call.args[1]}
                 for call in db.call_args_list]
        states[key] = result["state"]
        expected, failed = grade(spec, result, calls, orders, case)
        passed = not failed
        roots[key] = roots[case["previous"]] if "previous" in case else key
        dialogues[roots[key]].append(passed)
        report["cases"].append({**case, "previous_state": previous, "expected": expected, "assistant": result,
                                "database_calls": calls, "failed_checks": failed, "passed": passed})
        output = result.get("comparison_records", result.get("records", result.get("message")))
        print(f"{key} {'PASS' if passed else 'FAIL'}  {result['action']}  {output}", flush=True)
    report["passed"] = sum(c["passed"] for c in report["cases"])
    report["dialogues"] = {root: {"turns": len(passes), "passed": sum(passes), "all_passed": all(passes)}
                           for root, passes in dialogues.items()}
    followups = [c for c in report["cases"] if "previous" in c]
    report["wrong_scope_queries"] = sum(bool(c["database_calls"]) and
                                        (c["expected"]["action"] != "query" or "database_calls" in c["failed_checks"])
                                        for c in report["cases"])
    report["unnecessary_clarifications"] = sum(c["expected"]["action"] == "query" and c["assistant"]["action"] == "clarify"
                                              for c in report["cases"])
    print(f"{report['passed']}/{len(cases)} turns, {sum(c['passed'] for c in followups)}/{len(followups)} follow-ups, "
          f"{sum(all(p) for p in dialogues.values())}/{len(dialogues)} complete conversations.")
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        with args.save.open("x", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
    return int(report["passed"] != len(cases))


if __name__ == "__main__":
    sys.exit(main())
