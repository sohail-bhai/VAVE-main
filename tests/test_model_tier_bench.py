"""The model tier benchmark script parses and recommends correctly."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "bench_model_tiers", ROOT / "scripts" / "bench_model_tiers.py")
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)


class BenchmarkDataTests(unittest.TestCase):
    def test_twenty_tool_prompts_and_twenty_planning_prompts(self):
        self.assertGreaterEqual(len(bench.TOOL_CASES), 20)
        self.assertGreaterEqual(len(bench.PLAN_PROMPTS), 20)
        names = {tool["function"]["name"] for tool in bench.TOOL_SPECS}
        for prompt, expected in bench.TOOL_CASES:
            self.assertIn(expected, names, prompt)

    def test_parse_plan_accepts_valid_json_and_fences(self):
        raw = '{"steps": [{"tool": "open_app", "args": {"name": "notepad"}}]}'
        self.assertEqual("open_app",
                         bench.parse_plan(raw)["steps"][0]["tool"])
        fenced = "```json\n" + raw + "\n```"
        self.assertIsNotNone(bench.parse_plan(fenced))

    def test_parse_plan_rejects_prose_and_empty_steps(self):
        self.assertIsNone(bench.parse_plan("Sure! I will open notepad."))
        self.assertIsNone(bench.parse_plan('{"steps": []}'))
        self.assertIsNone(bench.parse_plan('{"steps": [{"args": {}}]}'))
        self.assertIsNone(bench.parse_plan(""))


class RecommendationTests(unittest.TestCase):
    def test_fast_model_prefers_latency_and_complex_prefers_planning(self):
        results = [
            {"model": "qwen2.5:7b", "tool_passed": 20, "tool_total": 20,
             "plan_valid": 15, "plan_total": 20, "warm_seconds_median": 2.0},
            {"model": "qwen2.5:14b", "tool_passed": 18, "tool_total": 20,
             "plan_valid": 19, "plan_total": 20, "warm_seconds_median": 8.0},
        ]
        recommendation = bench.recommend(results)
        self.assertEqual("qwen2.5:7b", recommendation["llm_model_fast"])
        self.assertEqual("qwen2.5:14b", recommendation["llm_model_standard"])
        self.assertEqual("qwen2.5:14b", recommendation["llm_model_deep"])

    def test_errors_and_no_results_give_no_recommendation(self):
        self.assertEqual({}, bench.recommend([
            {"model": "x", "error": "not installed", "tool_total": 20}]))
        self.assertEqual({}, bench.recommend([]))

    def test_report_has_begin_and_end_markers(self):
        results = [{"model": "qwen2.5:7b", "tool_passed": 20, "tool_total": 20,
                    "plan_valid": 20, "plan_total": 20,
                    "warm_seconds_median": 1.0, "cold_load_seconds": 3.0,
                    "prefill_seconds_median": 0.2,
                    "tokens_per_second_median": 25.0, "ps": {}}]
        report = bench.format_report({"ollama_url": "http://localhost:11434"},
                                     {"llm_model_fast": "qwen2.5:7b"},
                                     ["qwen2.5:7b"], results,
                                     bench.recommend(results),
                                     "http://localhost:11434")
        self.assertIn("=== VAVE TIER REPORT BEGIN ===", report)
        self.assertIn("=== VAVE TIER REPORT END ===", report)
        self.assertIn("tool choice: 20/20", report)


if __name__ == "__main__":
    unittest.main()
