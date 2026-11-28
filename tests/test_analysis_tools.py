import json
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from analysis_tools import run_analysis, tool_context
from olist_db import METHOD_TEMPLATE, PAYMENT_TEMPLATE


COMPARISON_QUESTION = ("查 2018 年第三季度全国实付环比。如果下降，找出拖累最大的州，"
                       "再查该州两季逐月实付。如果上涨，找出贡献最大的州即可。")
PAYMENT_SQL = {(ROOT / template).read_text(encoding="utf-8") for template in (METHOD_TEMPLATE, PAYMENT_TEMPLATE)}


class AnalysisToolsTests(unittest.TestCase):
    def run_question(self, question, current="100.00", previous="120.00", *, empty_breakdown=False,
                     fail_breakdown=False):
        model_actions = []
        database_calls = []

        def ask_model(body):
            request = json.loads(body["messages"][1]["content"])
            allowed = request["allowed"]
            if "query_payment_qoq" in allowed:
                action = "query_payment_qoq"
            elif "breakdown_payment_change" in allowed:
                action = "breakdown_payment_change"
            elif "query_monthly_trend" in allowed:
                action = "query_monthly_trend"
            elif "query_repurchase" in allowed:
                action = "query_repurchase"
            else:
                action = "finish"
            model_actions.append((request["active_branch"], tuple(allowed), action))
            return {"message": {"content": json.dumps({"action": action})}, "total_duration": 1_000_000}

        def query_runner(sql, params):
            database_calls.append((sql, dict(params)))
            if sql in PAYMENT_SQL:
                amount = current if params["start_date"] == "2018-07-01" else previous
                return {"columns": ["total_paid_brl"], "rows": [[amount]]}
            if "dimension" in params:
                if fail_breakdown:
                    return {"error": "simulated database failure"}
                rows = [
                    ["SP", "80.00", "100.00", "-20.00"] if current == "100.00" else
                    ["SP", "110.00", "100.00", "10.00"],
                    ["RJ", "20.00", "20.00", "0.00"],
                ]
                return {"columns": ["group_key", "current_paid_brl", "previous_paid_brl", "change_brl"],
                        "rows": [] if empty_breakdown else rows}
            if "metric" in params:
                return {"columns": ["month", "delivered_orders", "total_paid_brl"],
                        "rows": [["2018-04", "4", "25.00"], ["2018-05", "5", "30.00"]]}
            if "per_buyer AS" in sql:
                return {"columns": ["delivered_orders", "buyers", "repeat_buyers", "repurchase_pct"],
                        "rows": [["10", "8", "2", "25.0000"]]}
            raise AssertionError(f"Unexpected query parameters: {params}")

        trace = []
        result = run_analysis(question, {}, ask_model, trace, query_runner)
        self.assertEqual(len(trace), len(database_calls))
        return result, model_actions, database_calls

    def test_decline_runs_qoq_breakdown_then_monthly_for_leading_state(self):
        result, actions, calls = self.run_question(COMPARISON_QUESTION)
        self.assertEqual([step["tool"] for step in result["tool_steps"]],
                         ["query_payment_qoq", "breakdown_payment_change", "query_monthly_trend"])
        self.assertEqual(result["tool_steps"][-1]["params"]["region"], "SP")
        self.assertEqual(result["tool_steps"][-1]["params"]["start_date"], "2018-04-01")
        self.assertEqual(result["tool_steps"][-1]["params"]["end_date"], "2018-10-01")
        self.assertEqual([call[1]["region"] for call in calls], ["BR", "BR", "BR", "SP"])
        self.assertEqual(actions[1][2], "breakdown_payment_change")
        self.assertEqual(actions[2][2], "query_monthly_trend")
        self.assertEqual([step["sql_count"] for step in result["tool_steps"]], [2, 1, 1])
        summary = tool_context(result["tool_steps"])
        self.assertEqual(summary[-1]["result"], {"months_returned": 2})
        self.assertEqual(len(result["tool_steps"][-1]["rows"]), 2)

    def test_increase_runs_breakdown_and_stops(self):
        result, actions, _ = self.run_question(COMPARISON_QUESTION, current="130.00", previous="120.00")
        self.assertEqual([step["tool"] for step in result["tool_steps"]],
                         ["query_payment_qoq", "breakdown_payment_change"])
        self.assertEqual(actions[-1][2], "finish")
        self.assertNotIn("预算上限", result["message"] or "")

    def test_empty_breakdown_stops_without_querying_monthly_data(self):
        result, _, calls = self.run_question(COMPARISON_QUESTION, empty_breakdown=True)
        self.assertEqual([step["tool"] for step in result["tool_steps"]],
                         ["query_payment_qoq", "breakdown_payment_change"])
        self.assertIn("没有符合条件且可继续查询的州", result["message"])
        self.assertEqual(len(calls), 3)

    def test_failed_query_aborts_analysis(self):
        with self.assertRaisesRegex(RuntimeError, "simulated database failure"):
            self.run_question(COMPARISON_QUESTION, fail_breakdown=True)

    def test_unmatched_conditional_branch_stops_after_first_query(self):
        question = "查 2018 年第三季度全国实付环比。如果下降，再找拖累最大的州。"
        result, actions, calls = self.run_question(question, current="120.00", previous="120.00")
        self.assertEqual([step["tool"] for step in result["tool_steps"]], ["query_payment_qoq"])
        self.assertIn("未满足", result["message"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(actions[-1][2], "finish")

    def test_tool_step_budget_reports_remaining_work(self):
        question = ("查 2018 年第三季度全国信用卡实付环比。如果下降，找出拖累最大的州，"
                    "再查该州两季逐月实付和复购率，以及借记卡同期环比。")
        result, _, _ = self.run_question(question)
        self.assertEqual(len(result["tool_steps"]), 4)
        self.assertIn("预算上限", result["message"])

    def test_completed_plan_at_step_limit_does_not_report_a_budget_warning(self):
        question = ("查 2018 年第三季度全国实付环比。如果下降，找出拖累最大的州，"
                    "再查该州两季逐月实付和复购率。")
        result, _, _ = self.run_question(question)
        self.assertEqual(len(result["tool_steps"]), 4)
        self.assertNotIn("预算上限", result["message"] or "")


if __name__ == "__main__":
    unittest.main()
