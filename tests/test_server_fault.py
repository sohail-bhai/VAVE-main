"""Broken-server behavior: a dead model engine must not poison routing.

Seen live: an interrupted Ollama update removed llama-server.exe while the
tags endpoint still listed every model. Every chat call then failed with
500, and the old escalation chain recorded a "miss" per model - so after
repair the brain stayed broken until restart. These tests pin the fixes:

- query_local_llm_chat detects the server fault and flags it, without a
  latency sample or a per-model strike.
- chat_with_fallback returns at once while the flag is fresh, instead of
  burning a timeout per tier.
- The first successful answer clears the flag: no restart needed after
  Ollama is repaired.
- The eval marks a run where nothing at all was produced as invalid, so a
  dead server is never logged as a 0% model score.
"""

import io
import json
import unittest
import unittest.mock
import urllib.error

import assistant.ai_brain as ai_brain


class _FakeBody(io.BytesIO):
    """BytesIO with the attributes urlopen's context manager needs."""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _http_error(detail: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "http://localhost:11434/api/chat", 500, "Internal Server Error",
        None, _FakeBody(detail.encode("utf-8")))


def _ok_response(text: str) -> _FakeBody:
    return _FakeBody(json.dumps({
        "message": {"role": "assistant", "content": text},
        "response": text,
    }).encode("utf-8"))


class ServerFaultTests(unittest.TestCase):
    def setUp(self):
        ai_brain._server_fault.clear()
        # The OOM test deliberately writes qwen2.5:3b off; isolate each test
        # from the others' strike records.
        self._strikes = dict(ai_brain._unavailable_models)
        ai_brain._unavailable_models.clear()

    def tearDown(self):
        ai_brain._server_fault.clear()
        ai_brain._unavailable_models.clear()
        ai_brain._unavailable_models.update(self._strikes)

    def test_broken_engine_sets_fault_and_returns_none(self):
        detail = ('{"error":"error starting llama-server: llama-server '
                  'binary not found"}')
        with unittest.mock.patch("urllib.request.urlopen",
                                 side_effect=_http_error(detail)):
            reply = ai_brain.query_local_llm_chat(
                [{"role": "user", "content": "hi"}], model="qwen2.5:3b")
        self.assertIsNone(reply)
        self.assertIn("llama-server", ai_brain.server_fault_active())

    def test_chat_with_fallback_skips_the_chain_while_fault_is_fresh(self):
        ai_brain._record_server_fault(
            '{"error":"error starting llama-server: gone"}')
        with unittest.mock.patch.object(
                ai_brain, "query_local_llm_chat",
                side_effect=AssertionError("a broken engine must not be called again")) as probe:
            reply = ai_brain.chat_with_fallback(
                [{"role": "user", "content": "hi"}], model="qwen2.5:3b")
        self.assertIsNone(reply)
        probe.assert_not_called()

    def test_no_strike_is_recorded_for_a_server_fault(self):
        detail = '{"error":"error starting llama-server: gone"}'
        with unittest.mock.patch("urllib.request.urlopen",
                                 side_effect=_http_error(detail)):
            ai_brain.query_local_llm_chat(
                [{"role": "user", "content": "hi"}], model="qwen2.5:3b")
        self.assertNotIn("qwen2.5:3b", ai_brain._unavailable_models)

    def test_a_successful_answer_clears_the_fault(self):
        ai_brain._record_server_fault(
            '{"error":"error starting llama-server: gone"}')
        with unittest.mock.patch("urllib.request.urlopen",
                                 return_value=_ok_response("OK")):
            reply = ai_brain.query_local_llm_chat(
                [{"role": "user", "content": "hi"}], model="qwen2.5:3b")
        self.assertEqual("OK", reply.get("content"))
        self.assertEqual("", ai_brain.server_fault_active())

    def test_an_out_of_memory_500_is_still_a_model_problem(self):
        detail = '{"error":"out-of-memory during startup"}'
        with unittest.mock.patch("urllib.request.urlopen",
                                 side_effect=_http_error(detail)):
            ai_brain.query_local_llm_chat(
                [{"role": "user", "content": "hi"}], model="qwen2.5:3b")
        # Server fault flag stays empty: this one is about the model.
        self.assertEqual("", ai_brain.server_fault_active())
        self.assertIn("qwen2.5:3b", ai_brain._unavailable_models)


class InvalidRunTests(unittest.TestCase):
    def test_all_dead_cases_mark_the_run_invalid(self):
        import assistant.usefulness_eval as eval_mod

        with unittest.mock.patch("assistant.ai_brain._agent_loop",
                                 return_value=""):
            document = eval_mod.run_eval(limit=2, quiet=True)
        self.assertTrue(document.get("invalid"))
        self.assertIn("server", document["invalid_reason"])

    def test_prose_replies_are_not_invalid(self):
        """A model that answers badly is a real 0%, not a dead server."""
        import assistant.usefulness_eval as eval_mod

        with unittest.mock.patch("assistant.ai_brain._agent_loop",
                                 return_value="I would help with that."):
            document = eval_mod.run_eval(limit=2, quiet=True)
            document = eval_mod.run_eval(limit=2, quiet=True)
        self.assertFalse(document.get("invalid", False))

    def test_invalid_runs_crown_nobody(self):
        import assistant.usefulness_eval as eval_mod

        dead = {"pass_rate": 0.0, "passed": 0, "total": 1,
                "reply_shape_passes": 0, "by_class": {},
                "invalid": True, "invalid_reason": "dead server"}
        healthy = {"pass_rate": 0.5, "passed": 1, "total": 1,
                   "reply_shape_passes": 1, "by_class": {},
                   "invalid": False, "invalid_reason": ""}
        documents = [dict(dead), dict(healthy)]
        with unittest.mock.patch.object(
                eval_mod, "run_eval", side_effect=documents):
            result = eval_mod.compare_models(["a", "b"])
        self.assertEqual("", result["winner"])
        self.assertTrue(result["tie"])


if __name__ == "__main__":
    unittest.main()
