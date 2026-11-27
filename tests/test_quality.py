"""The self-testing brain: comparison logic and honest summaries.

No model is called here - the evaluator is injected - so the regression
rule itself is what gets tested.
"""

import json
import os
import tempfile
import unittest

from assistant import quality


class RegressionTests(unittest.TestCase):

    def test_a_meaningful_drop_is_a_regression(self):
        self.assertTrue(quality.regression(0.50, 0.70))

    def test_a_small_wobble_is_not(self):
        self.assertFalse(quality.regression(0.66, 0.70))

    def test_getting_better_is_not_a_regression(self):
        self.assertFalse(quality.regression(0.90, 0.70))

    def test_the_first_run_complains_about_nothing(self):
        self.assertFalse(quality.regression(0.10, None))
        self.assertFalse(quality.regression("nonsense", 0.5))


class RunCheckTests(unittest.TestCase):

    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self.path)

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def _evaluator(self, pass_rate):
        def run(limit=None, model=None):
            return {"model": model or "qwen", "total": 5,
                    "passed": int(5 * pass_rate), "pass_rate": pass_rate}
        return run

    def test_each_run_compares_against_the_previous(self):
        first = quality.run_check(evaluator=self._evaluator(0.8),
                                  path=self.path)
        second = quality.run_check(evaluator=self._evaluator(0.4),
                                   path=self.path)
        third = quality.run_check(evaluator=self._evaluator(0.7),
                                  path=self.path)
        self.assertIsNone(first["previous_pass_rate"])
        self.assertFalse(first["regression"])
        self.assertTrue(second["regression"])
        self.assertEqual(0.8, second["previous_pass_rate"])
        self.assertFalse(third["regression"])

    def test_the_log_is_written_for_next_time(self):
        quality.run_check(evaluator=self._evaluator(0.8), path=self.path)
        with open(self.path, "r", encoding="utf-8") as handle:
            entries = json.load(handle)
        self.assertEqual(1, len(entries))
        self.assertEqual(0.8, entries[0]["pass_rate"])


class SummaryTests(unittest.TestCase):

    def test_a_regression_says_so_plainly(self):
        entry = {"model": "qwen", "passed": 2, "total": 5, "pass_rate": 0.4,
                 "previous_pass_rate": 0.8, "regression": True}
        text = quality.summarise(entry)
        self.assertIn("REGRESSION", text)
        self.assertIn("80%", text)

    def test_a_first_run_says_there_is_nothing_to_compare(self):
        entry = {"model": "qwen", "passed": 4, "total": 5, "pass_rate": 0.8,
                 "previous_pass_rate": None, "regression": False}
        self.assertIn("First recorded run", quality.summarise(entry))


if __name__ == "__main__":
    unittest.main()
