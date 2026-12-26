"""The model ledger says why a model ran, not just that it did.

Routing, escalation and the cloud chain all make decisions on measurements
nobody could inspect afterwards. These pin the record itself, the summary the
doctor reads, and the fact that a fallback is recorded as a fallback.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import doctor, model_ledger


class LedgerStoreTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="vave-ledger-")
        patcher = mock.patch.dict(os.environ, {"VAVE_DATA_DIR": self.root})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _lines(self):
        return [json.loads(line) for line in
                Path(self.root, "model_ledger.jsonl").read_text(
                    encoding="utf-8").splitlines()]

    def test_a_call_is_one_line_with_its_reason(self):
        model_ledger.record("qwen2.5:3b", reason="routed", seconds=1.25, ok=True)

        entry = self._lines()[0]
        self.assertEqual("qwen2.5:3b", entry["model"])
        self.assertEqual("routed", entry["reason"])
        self.assertEqual(1.25, entry["seconds"])
        self.assertTrue(entry["ok"])

    def test_a_recording_failure_never_raises(self):
        with mock.patch("builtins.open", side_effect=OSError("disk full")):
            model_ledger.record("m", reason="routed", seconds=1, ok=True)

        self.assertFalse(Path(self.root, "model_ledger.jsonl").exists())

    def test_summary_counts_fallbacks_and_failures(self):
        model_ledger.record("fast", reason="routed", seconds=1, ok=True)
        model_ledger.record("fast", reason="fallback:unfit", seconds=2, ok=True)
        model_ledger.record("smart", reason="escalation", seconds=3, ok=False)
        model_ledger.record("fast", reason="named", seconds=4, ok=True)

        stats = model_ledger.summary()

        self.assertEqual(4, stats["calls"])
        self.assertEqual(2, stats["fallbacks"])
        self.assertEqual(1, stats["failures"])
        self.assertEqual(0.5, stats["fallback_share"])
        self.assertEqual(4.0, stats["slowest"])
        self.assertEqual({"fast": 3, "smart": 1}, stats["by_model"])

    def test_old_entries_fall_out_of_the_window(self):
        model_ledger.record("fast", reason="routed", seconds=1, ok=True)
        path = Path(self.root, "model_ledger.jsonl")
        entry = json.loads(path.read_text(encoding="utf-8"))
        entry["at"] = 0  # long ago
        path.write_text(json.dumps(entry) + "\n", encoding="utf-8")

        self.assertEqual(0, model_ledger.summary(hours=24)["calls"])
        self.assertEqual(1, model_ledger.summary(hours=24 * 365 * 100)["calls"])

    def test_an_empty_ledger_reads_as_empty_not_fast(self):
        stats = model_ledger.summary()

        self.assertEqual(0, stats["calls"])
        self.assertIn("no model calls", model_ledger.format_line(stats))


class LedgerRoutingTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="vave-ledger-route-")
        patcher = mock.patch.dict(os.environ, {"VAVE_DATA_DIR": self.root})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_named_model_is_recorded_as_named(self):
        from assistant import ai_brain

        with mock.patch.object(ai_brain, "query_local_llm_chat",
                               return_value="done"), \
                mock.patch("assistant.model_selection.check_local_model_eligibility",
                           return_value={"eligible": True, "reason": "synthetic_test"}), \
                mock.patch.object(ai_brain, "_note_latency"):
            ai_brain.chat_with_fallback([{"role": "user", "content": "hi"}],
                                        model="pinned:model")

        rows = model_ledger.recent()
        self.assertEqual(["pinned:model"], [row["model"] for row in rows])
        self.assertEqual("named", rows[0]["reason"])

    def test_a_fallback_is_recorded_as_a_fallback(self):
        from assistant import ai_brain

        calls = []

        def fake_chat(messages, model=None, tools=None):
            calls.append(model)
            return None if len(calls) == 1 else "second answer"

        with mock.patch.object(ai_brain, "query_local_llm_chat",
                               side_effect=fake_chat), \
                mock.patch("assistant.model_selection.check_local_model_eligibility",
                           return_value={"eligible": True, "reason": "synthetic_test"}), \
                mock.patch.object(ai_brain, "_note_latency"), \
                mock.patch.object(ai_brain, "select_model",
                                  return_value="chosen:model"), \
                mock.patch.object(ai_brain, "_is_unserviceable",
                                  return_value=False), \
                mock.patch.object(ai_brain, "_is_installed", return_value=True), \
                mock.patch.object(ai_brain, "get_setting",
                                  side_effect=lambda key, default=None: {
                                      "llm_model_fast": "fast:model",
                                      "llm_model_smart": "smart:model",
                                      "llm_model_deep": "",
                                      "model_escalation_enabled": True,
                                  }.get(key, default)):
            reply = ai_brain.chat_with_fallback(
                [{"role": "user", "content": "do it"}])

        self.assertEqual("second answer", reply)
        reasons = [row["reason"] for row in model_ledger.recent()]
        self.assertEqual("routed", reasons[0])
        self.assertEqual("escalation", reasons[1])


class LedgerDoctorTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="vave-ledger-doctor-")
        patcher = mock.patch.dict(os.environ, {"VAVE_DATA_DIR": self.root})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_high_fallback_share_is_a_warning(self):
        model_ledger.record("a", reason="fallback:unfit", seconds=1, ok=True)
        model_ledger.record("b", reason="escalation", seconds=1, ok=True)

        result = doctor.check_model_ledger()

        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("100%", result["detail"])

    def test_a_quiet_ledger_is_ok(self):
        model_ledger.record("a", reason="routed", seconds=1, ok=True)

        self.assertEqual(doctor.OK, doctor.check_model_ledger()["status"])

    def test_no_calls_is_not_a_warning(self):
        self.assertEqual(doctor.OK, doctor.check_model_ledger()["status"])


if __name__ == "__main__":
    unittest.main()
