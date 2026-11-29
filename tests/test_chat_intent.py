import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ask


class ChatIntentTests(TestCase):
    def test_greeting_responds_without_model_or_database_and_preserves_query(self):
        previous = {
            "intent": "payments",
            "regions": ["SP"],
            "start_date": "2018-04-01",
            "end_date_exclusive": "2018-07-01",
            "payment_type": "credit_card",
            "amount_scope": "method_amount",
        }

        with patch.object(ask, "api", side_effect=AssertionError("greeting should be deterministic")):
            result = ask.answer("你好吗？", previous, query_trace=[])

        self.assertEqual(result["action"], "chat")
        self.assertEqual(result["message"], "我挺好的，谢谢你问！你今天怎么样？")
        self.assertEqual(result["state"], previous)
        self.assertEqual(result["model_calls"], 0)
        self.assertEqual(result["query_time_ms"], 0)

    def test_simple_chat_uses_existing_model_without_sql(self):
        responses = [
            {"message": {"content": '{"intent":"chat"}'}, "total_duration": 10_000_000},
            {"message": {"content": "我喜欢观察巴西各地不同的消费习惯。"}, "total_duration": 20_000_000},
        ]
        with patch.object(ask, "api", side_effect=responses) as request:
            queries = []
            result = ask.answer(
                "如果能去巴西旅行，你最想看什么？",
                chat_history=[("你喜欢旅行吗？", "我没有实际出行经验，不过可以聊聊你感兴趣的地方。")],
                query_trace=queries,
            )

        self.assertEqual(result["action"], "chat")
        self.assertEqual(result["message"], "我喜欢观察巴西各地不同的消费习惯。")
        self.assertEqual(result["model_calls"], 2)
        self.assertEqual(len(queries), 0)
        messages = request.call_args_list[1].args[2]["messages"]
        self.assertIn("你喜欢旅行吗？", [message["content"] for message in messages])

    def test_explicit_business_metric_wins_over_a_chat_route(self):
        previous = {"intent": "payments"}
        result = ask.execute_reply(
            "你好，2018 年第二季度圣保罗州信用卡实付是多少？",
            previous,
            '{"intent":"chat"}',
            query_trace=[],
            query_runner=lambda _sql, _params: {
                "columns": ["paid_orders", "total_paid_brl", "avg_paid_per_order_brl"],
                "rows": [["1", "123.45", "123.45"]],
            },
        )

        self.assertEqual(result["action"], "query")
        self.assertEqual(result["state"]["intent"], "payments")
        self.assertEqual(result["records"]["SP"]["total_paid_brl"], "123.45")

    def test_chat_does_not_replace_the_previous_reporting_conditions(self):
        previous = {
            "intent": "payments",
            "regions": ["SP"],
            "start_date": "2018-04-01",
            "end_date_exclusive": "2018-07-01",
            "payment_type": "credit_card",
            "amount_scope": "method_amount",
        }

        result = ask.execute_reply(
            "我周末在圣保罗玩得很开心",
            previous,
            '{"intent":"chat"}',
            query_trace=[],
        )

        self.assertEqual(result["action"], "chat")
        self.assertEqual(result["state"], previous)

    def test_clarification_does_not_enter_chat_mode(self):
        result = ask.execute_reply("比较一下吧", {}, '{"intent":"clarify"}', query_trace=[])

        self.assertEqual(result["action"], "clarify")
        self.assertEqual(result["intent_source"], "metric_unresolved")
