"""Replay recorded Olist payment or repurchase queries and compare their values."""

import argparse
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
from pathlib import Path

from pglast.parser import ParseError, parse_sql_json

from generate_payment_sql import ROOT, extract_query
from olist_db import run_query
from payment_plan import compile_plan, resolve_explicit_filters


TABLES = {"orders", "customers", "order_payments", "order_items"}
FUNCTIONS = {"count", "sum", "avg", "round", "min", "max", "abs", "date_trunc", "date_part", "to_date", "to_char"}


def objects(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from objects(value)


def check_statement(query):
    statements = json.loads(parse_sql_json(query))["stmts"]
    if len(statements) != 1 or "SelectStmt" not in statements[0]["stmt"]:
        raise ValueError("Expected one SELECT or WITH ... SELECT.")
    nodes = list(objects(statements[0]["stmt"]))
    ctes = {n["CommonTableExpr"]["ctename"] for n in nodes if "CommonTableExpr" in n}
    for node in nodes:
        if "intoClause" in node or "lockingClause" in node or any(k.endswith("Stmt") and k != "SelectStmt" for k in node):
            raise ValueError("This experiment accepts read-only SELECT statements.")
        if "RangeVar" in node:
            table = node["RangeVar"]
            schema = table.get("schemaname")
            allowed_names = TABLES if schema else TABLES | ctes
            if schema not in (None, "olist") or table["relname"] not in allowed_names:
                raise ValueError(f"Relation outside the experiment: {table['relname']}")
        if "FuncCall" in node:
            name = [part["String"]["sval"] for part in node["FuncCall"]["funcname"]]
            if name[-1] not in FUNCTIONS or name[:-1] not in ([], ["pg_catalog"]):
                raise ValueError(f"Function outside the experiment: {'.'.join(name)}")


def compare(rows, gold):
    if len(rows) != 1 or len(rows[0]) != 3:
        return "wrong_shape"
    try:
        observed = [Decimal(cell) for cell in rows[0]]
        expected = [Decimal(cell) for cell in gold]
        if not all(number.is_finite() for number in observed):
            return "wrong_value"
        if observed == expected:
            return "pass"
        cents = [n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for n in observed[1:]]
        if [observed[0], *cents] == expected:
            return "rounding_mismatch"
    except InvalidOperation:
        return "wrong_value"
    return "wrong_value"


def compare_repurchase(rows, expected):
    if len(rows) != len(expected) or any(len(row) != 5 for row in rows):
        return "wrong_shape"
    # The question does not specify a region order. Keep all four values tied to each region.
    for actual, gold in zip(sorted(rows, key=lambda row: row[0].strip().upper()), expected):
        if actual[0].strip().upper() != gold[0]:
            return "wrong_value"
        try:
            observed = [Decimal(value) for value in actual[1:4]]
            observed.append(Decimal(actual[4].strip().removesuffix("%")))
            if observed != [Decimal(value) for value in gold[1:]]:
                return "wrong_value"
        except InvalidOperation:
            return "wrong_value"
    return "pass"


def evaluate(turn, variant, reference, resolve_filters, previous):
    if variant == "metric-plan":
        try:
            plan = json.loads(turn["reply"])
            if resolve_filters:
                plan, sources = resolve_explicit_filters(plan, turn["question"], previous)
            query, params = compile_plan(plan)
        except ValueError as error:
            return {"status": "invalid_metric_plan", "error": str(error)}
        result = run_query(query, params)
        result["bound_parameters"] = params
        result["executed_plan"] = plan
        if resolve_filters:
            result["filter_sources"] = sources
        result["plan_matches"] = (params == reference["params"] and
                                  plan["metrics"] == reference["expected_csv"][0])
    else:
        query = extract_query(turn["reply"])
        if query is None:
            return {"status": "query_not_extracted"}
        try:
            check_statement(query)
        except (ValueError, ParseError) as error:
            return {"status": "query_rejected", "error": str(error)}
        result = run_query(query, expected_rows=len(reference["expected_csv"]) - 1)
    if "rows" in result:
        if turn["id"] == "Q01":
            result["status"] = compare_repurchase(result["rows"], reference["expected_csv"][1:])
        else:
            result["status"] = compare(result["rows"], reference["expected_csv"][1])
        if result["status"] == "pass" and result.get("plan_matches") is False:
            result["status"] = "wrong_plan"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Directory containing conversation.json")
    parser.add_argument("--resolve-filters", action="store_true", help="Also test deterministic period/state resolution on saved metric plans.")
    args = parser.parse_args()
    run = json.loads((args.run / "conversation.json").read_text(encoding="utf-8"))
    cases = [turn["id"] for turn in run["turns"]]
    if cases not in (["Q01"], ["Q04", "Q05"], ["Q04", "Q05", "Q06"]):
        parser.error("Expected the repurchase question or a payment conversation.")
    references = json.loads((ROOT / "eval/reference.json").read_text(encoding="utf-8"))
    variant = run.get("variant", "baseline")
    if args.resolve_filters and variant != "metric-plan":
        parser.error("--resolve-filters applies to metric plans.")
    scores = []
    plans = {}
    for turn in run["turns"]:
        case = turn["id"]
        reference = references[case]
        result = evaluate(turn, variant, reference, args.resolve_filters, plans.get(turn.get("previous")))
        if "executed_plan" in result:
            plans[case] = result["executed_plan"]
        expected = reference["expected_csv"][1:] if case == "Q01" else reference["expected_csv"][1]
        scores.append({"id": case, "expected": expected, **result})
        print(f"{case}: {result['status']}", result.get("rows", result.get("sqlstate", "")))

    report = {
        "model": run["model"], "digest": run["digest"], "variant": variant,
        "resolve_filters": args.resolve_filters,
        "dataset": "Olist Kaggle v2", "reference_columns": references[cases[0]]["expected_csv"][0],
        "executed_successfully": sum("rows" in s for s in scores),
        "matched": sum(s["status"] == "pass" for s in scores), "cases": scores,
    }
    filename = "scores-resolved.json" if args.resolve_filters else "scores.json"
    temp = args.run / (filename + ".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(args.run / filename)


if __name__ == "__main__":
    main()
