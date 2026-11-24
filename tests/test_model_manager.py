"""B5: the Models card states only measured facts; delete is honest."""
import json
import unittest
from unittest import mock


class DeleteModelTests(unittest.TestCase):
    def _delete(self, handler):
        import gui.wizard as wizard
        with mock.patch("assistant.config.get_setting",
                        return_value="http://localhost:11434"), \
                mock.patch("gui.wizard.urllib.request.urlopen", handler):
            return wizard.delete_model("qwen3:4b")

    def test_delete_reports_success(self):
        class Resp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
        self.assertTrue(self._delete(lambda req, timeout: Resp()))

    def test_delete_failure_is_reported_as_failure(self):
        import urllib.error
        def handler(req, timeout):
            raise urllib.error.HTTPError("url", 404, "no", {}, None)
        self.assertFalse(self._delete(handler))

    def test_unreachable_ollama_is_reported_as_failure(self):
        def handler(req, timeout):
            raise OSError("refused")
        self.assertFalse(self._delete(handler))


class ModelRowsTests(unittest.TestCase):
    def _rows(self, installed, stats, probe):
        with mock.patch("assistant.model_selection.installed_models",
                        return_value=installed), \
                mock.patch("assistant.model_stats.table",
                           return_value=stats), \
                mock.patch("assistant.model_stats.probe_score",
                           side_effect=lambda n: probe.get(n)):
            from gui.pages.settings_page import _model_rows
            return _model_rows()

    def test_unreachable_ollama_is_none_not_empty(self):
        # "Could not ask" must not render as "nothing installed".
        self.assertIsNone(self._rows(None, [], {}))

    def test_measured_and_unmeasured_models_are_distinct(self):
        rows = self._rows(
            {"qwen2.5:3b", "qwen3:4b"},
            [{"model": "qwen2.5:3b", "calls": 4, "average": 3.5,
              "fastest": 2.0, "slowest": 6.0, "failures": 1}],
            {"qwen2.5:3b": 6 / 7})
        by_name = {row["name"]: row for row in rows}
        self.assertIn("4 calls, average 3.5s, 1 failed, tool probe 86%",
                      by_name["qwen2.5:3b"]["detail"])
        self.assertEqual("never called yet - no measurements",
                         by_name["qwen3:4b"]["detail"])


if __name__ == "__main__":
    unittest.main()
