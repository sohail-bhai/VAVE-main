"""Regression tests for one shared Ollama inference budget."""

import json
import unittest
import urllib.error
from types import SimpleNamespace
from unittest import mock

from assistant import agent_loop, ai_brain, model_stats


class OllamaInferenceBudgetTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.sleeper = mock.Mock(side_effect=self.advance)
        self.enterContext(mock.patch.object(
            ai_brain, "time",
            SimpleNamespace(monotonic=lambda: self.now, sleep=self.sleeper)))
        self.enterContext(mock.patch.object(
            ai_brain, "get_setting", side_effect=self.setting))
        # Numeric settings go through get_int_setting since the empty-value
        # fix, so the 10s budget has to arrive there too.
        self.enterContext(mock.patch.object(
            ai_brain, "get_int_setting", side_effect=self.int_setting))
        self.enterContext(mock.patch.object(ai_brain, "_is_installed", return_value=True))
        self.enterContext(mock.patch.object(ai_brain, "_unfit", return_value=False))
        self.enterContext(mock.patch(
            "assistant.model_selection.check_local_model_eligibility",
            return_value={"eligible": True, "reason": "synthetic_test"}))
        self.enterContext(mock.patch.object(ai_brain, "_note_latency"))
        self.enterContext(mock.patch.object(ai_brain, "_unavailable_models", {}))
        self.enterContext(mock.patch.object(ai_brain, "_server_fault", {}))
        self.enterContext(mock.patch.object(model_stats, "record"))
        self.urlopen = self.enterContext(mock.patch.object(ai_brain.urllib.request, "urlopen"))
        self.messages = [{"role": "user", "content": "test"}]

    @staticmethod
    def setting(key, default=None):
        return {
            "llm_timeout_seconds": 10,
            "llm_transient_retries": 1,
            "llm_model_fast": "fast",
            "llm_model_smart": "smart",
            "llm_model_deep": "smart",
        }.get(key, default)

    @staticmethod
    def int_setting(key, default=None):
        value = OllamaInferenceBudgetTests.setting(key, default)
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def advance(self, seconds):
        self.now += seconds

    @staticmethod
    def response(text="local answer"):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps({"message": {"content": text}}).encode()
        return response

    def test_socket_timeout_ends_turn_without_fallback_or_strikes(self):
        self.urlopen.side_effect = TimeoutError("socket timed out")

        with self.assertRaisesRegex(ai_brain.OllamaInferenceTimeout, "Ollama.*timeout"):
            ai_brain.chat_with_fallback(self.messages, model="fast", tools=False)

        self.urlopen.assert_called_once()
        self.sleeper.assert_not_called()
        self.assertEqual({}, ai_brain._unavailable_models)

    def test_wrapped_socket_timeout_does_not_retry_the_connection(self):
        self.urlopen.side_effect = urllib.error.URLError(TimeoutError("timed out"))

        with self.assertRaises(ai_brain.OllamaInferenceTimeout):
            ai_brain.chat_with_fallback(self.messages, model="fast", tools=False)

        self.urlopen.assert_called_once()
        self.sleeper.assert_not_called()

    def test_retry_and_fallback_receive_only_the_remaining_time(self):
        attempts = []

        def respond(request, timeout):
            name = json.loads(request.data)["model"]
            attempts.append((name, timeout))
            if len(attempts) == 1:
                self.advance(3)
                raise urllib.error.URLError("connection reset")
            if len(attempts) == 2:
                self.advance(1)
                raise urllib.error.HTTPError("url", 404, "model missing", {}, None)
            return self.response()

        self.urlopen.side_effect = respond
        reply = ai_brain.chat_with_fallback(self.messages, model="smart", tools=False)

        self.assertEqual("local answer", reply["content"])
        self.assertEqual([("smart", 10), ("smart", 5), ("fast", 4)], attempts)
        self.sleeper.assert_called_once_with(2.0)

    def test_fast_failures_do_not_send_duplicate_tier_requests(self):
        attempted = []

        def reject(request, timeout):
            attempted.append(json.loads(request.data)["model"])
            raise urllib.error.HTTPError("url", 404, "model missing", {}, None)

        self.urlopen.side_effect = reject
        self.assertIsNone(ai_brain.chat_with_fallback(self.messages, model="fast", tools=False))
        self.assertEqual(["fast", "smart"], attempted)

    def test_direct_queries_keep_the_no_response_return_value_after_a_routed_timeout(self):
        self.urlopen.side_effect = TimeoutError("socket timed out")
        with self.assertRaises(ai_brain.OllamaInferenceTimeout):
            ai_brain.chat_with_fallback(self.messages, model="fast", tools=False)
        self.assertIsNone(ai_brain.query_local_llm_chat(self.messages, model="fast", tools=False))

    def test_agent_reports_a_timeout_as_a_failed_turn(self):
        self.urlopen.side_effect = TimeoutError("socket timed out")
        with mock.patch.object(agent_loop, "select_model", return_value="fast"):
            result = agent_loop._agent_loop(self.messages.copy(), tools=False, return_details=True)

        self.assertEqual("error", result["outcome"])
        self.assertIn("Ollama did not respond", result["reason"])
        self.assertEqual([], result["tools"])
        self.assertEqual(1, result["steps"])

