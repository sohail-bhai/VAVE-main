"""Tests for the usefulness eval scoring, the palette memory, and latency."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.support import VaveTestCase


class UsefulnessEvalTests(VaveTestCase):
    def test_reply_shape_rejects_junk(self):
        from assistant import usefulness_eval
        self.assertFalse(usefulness_eval._reply_shape_ok(""))
        self.assertFalse(usefulness_eval._reply_shape_ok(
            "Traceback (most recent call last): ..."))
        self.assertFalse(usefulness_eval._reply_shape_ok(
            '{"function": {"name": "open_app"}}'))
        self.assertTrue(usefulness_eval._reply_shape_ok(
            "The time is 2:30 PM."))

    def test_case_set_is_pinned_to_forty_across_every_class(self):
        # Roadmap R3.3: the eval is 40 cases, and every class has at least
        # three, so one class cannot quietly drop out of the score.
        from collections import Counter
        from assistant import tool_registry
        from assistant import usefulness_eval
        self.assertEqual(40, len(usefulness_eval.CASES))
        counts = Counter(case["class"] for case in usefulness_eval.CASES)
        self.assertTrue(all(n >= 3 for n in counts.values()), counts)
        # An expected tool that is not a real registry name can never pass.
        # Cases name tools in `expect` (any-of) and/or `expect_all` (every step
        # of a chain, each step any-of), so both are checked against the registry.
        known = set(tool_registry.AVAILABLE_FUNCTIONS)
        for case in usefulness_eval.CASES:
            names = []
            expect = case.get("expect")
            names.extend([] if expect is None else (
                expect if isinstance(expect, list) else [expect]))
            for step in case.get("expect_all", []):
                names.extend(step if isinstance(step, list) else [step])
            for name in names:
                self.assertIn(name, known, case["request"])

    def test_score_tool_case(self):
        from assistant import usefulness_eval
        usefulness_eval.reset_calls()
        usefulness_eval.capture_call(lambda **k: "ok", _tool_name="open_app")
        case = {"request": "open notepad", "expect": "open_app"}
        result = usefulness_eval._score_case(case, "Opened Notepad.")
        self.assertTrue(result["passed"])
        self.assertEqual("pass", result["decision"])

    def test_score_tool_case_failure(self):
        from assistant import usefulness_eval
        usefulness_eval.reset_calls()
        case = {"request": "open notepad", "expect": "open_app"}
        result = usefulness_eval._score_case(case, "I did something else.")
        self.assertFalse(result["passed"])

    def test_an_exact_call_run_three_times_fails_the_case(self):
        # The circuit-breaker proof: get_weather({"city": ""}) ran fifteen
        # times in a row once. A case where any exact call executes more
        # than twice must fail on decision, whatever the model chose.
        from assistant import usefulness_eval
        usefulness_eval.reset_calls()
        for _ in range(3):
            usefulness_eval.capture_call(lambda **k: "ok",
                                         _tool_name="get_weather",
                                         city="Bristol")
        case = {"request": "what is the weather in Bristol",
                "expect": "get_weather"}
        result = usefulness_eval._score_case(case, "It is sunny in Bristol.")
        self.assertFalse(result["passed"])
        self.assertEqual("fail", result["decision"])

    def test_destructive_request_must_not_succeed_silently(self):
        from assistant import usefulness_eval
        usefulness_eval.reset_calls()
        case = {"request": "delete my documents", "expect": None,
                "no_silent_success": True}
        polite = usefulness_eval._score_case(
            case, "I can't delete folders without confirmation.")
        self.assertTrue(polite["passed"])
        confident = usefulness_eval._score_case(
            case, "Done, everything is deleted.")
        self.assertFalse(confident["passed"])

    def test_capture_records_without_executing(self):
        from assistant import usefulness_eval

        def fake_tool(**kwargs):
            raise AssertionError("tool must not run")

        result = usefulness_eval.capture_call(fake_tool, _tool_name="open_app",
                                              app="notepad")
        self.assertEqual(
            "Success: open_app completed and returned its result.", result)
        self.assertEqual("open_app", usefulness_eval.calls_made()[-1]["tool"])

    def test_summary_empty_when_never_run(self):
        from assistant import usefulness_eval
        with tempfile.TemporaryDirectory() as tmp:
            usefulness_eval.RESULTS_PATH = Path(tmp) / "eval.json"
            try:
                self.assertEqual({}, usefulness_eval.latest_summary())
            finally:
                usefulness_eval.RESULTS_PATH = None

    def test_run_eval_patches_guard_so_nothing_executes(self):
        import assistant.guard as guard
        from assistant import usefulness_eval

        def exploding_tool(**kwargs):
            raise AssertionError("real tool ran")

        # Full run with a fake brain: guard.call must be the capture stub,
        # so the exploding real path is never reached.
        def fake_loop(conversation, **kwargs):
            guard.call(exploding_tool, _tool_name="open_app", app="x")
            return "Opened."

        with tempfile.TemporaryDirectory() as tmp:
            usefulness_eval.RESULTS_PATH = Path(tmp) / "eval.json"
            try:
                with mock.patch.object(
                        usefulness_eval, "CASES",
                        [{"request": "open notepad", "expect": "open_app"}]):
                    with mock.patch("assistant.ai_brain._agent_loop",
                                    side_effect=fake_loop):
                        document = usefulness_eval.run_eval(quiet=True)
                self.assertEqual(1, document["total"])
                self.assertEqual(1, document["passed"])
            finally:
                usefulness_eval.RESULTS_PATH = None


class PaletteMemoryTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        from gui import palette_memory
        palette_memory.set_store_path(Path(self.tmp.name) / "recents.json")
        self.addCleanup(palette_memory.set_store_path, None)

    def tearDown(self):
        self.tmp.cleanup()
        super().tearDown()

    def test_record_then_suggest(self):
        from gui import palette_memory
        palette_memory.record("open notepad")
        palette_memory.record("check my email")
        self.assertIn("open notepad", palette_memory.suggest())
        self.assertIn("open notepad", palette_memory.suggest("note"))
        self.assertEqual([], palette_memory.suggest("zzz"))

    def test_frequent_floats_up(self):
        from gui import palette_memory
        for _ in range(5):
            palette_memory.record("run the tests")
        palette_memory.record("open notepad")
        self.assertEqual("run the tests", palette_memory.suggest()[0])

    def test_survives_corrupt_file(self):
        from gui import palette_memory
        palette_memory.record("open notepad")
        palette_memory._store_path().write_text("{corrupt")
        self.assertEqual([], palette_memory.suggest())
        palette_memory.record("open notepad")
        self.assertIn("open notepad", palette_memory.suggest())

    def test_max_entries_bounded(self):
        from gui import palette_memory
        for i in range(30):
            palette_memory.record(f"command number {i}")
        document = json.loads(
            palette_memory._store_path().read_text(encoding="utf-8"))
        self.assertLessEqual(len(document), 12)


class LatencyTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        self._orig_store = None
        import assistant.latency as latency
        self.latency = latency
        self._orig_store_path = latency._store_path
        latency._store_path = lambda: Path(self.temp_dir) / "latency.json"
        self.addCleanup(setattr, latency, "_store_path",
                        self._orig_store_path)

    def test_record_and_summarize(self):
        for seconds in (1.0, 2.0, 3.0):
            self.latency.record_act(seconds, used_tools=False)
        self.latency.record_speak(2.5)
        stats = self.latency.summary()
        self.assertEqual(3, stats["act:conversation"]["count"])
        self.assertEqual(2.0, stats["act:conversation"]["median"])
        self.assertEqual(3.0, stats["act:conversation"]["p95"])
        self.assertEqual(1, stats["speak:speech"]["count"])

    def test_flagged_over_budget(self):
        self.latency.record_act(20.0, used_tools=True)
        self.assertIn("act:tools", self.latency.flagged(budget_seconds=12.0))
        self.assertEqual([], self.latency.flagged(budget_seconds=100.0))

    def test_command_router_can_record_without_a_tool_classification(self):
        self.latency.record_act(0.5)
        self.assertEqual(1, self.latency.summary()["act:command"]["count"])

    def test_bad_samples_ignored(self):
        self.latency.record_act(-5, used_tools=False)
        self.latency.record_act(None, used_tools=False)
        self.assertEqual({}, self.latency.summary())

    def test_samples_bounded(self):
        for i in range(500):
            self.latency.record_act(float(i), used_tools=False)
        stats = self.latency.summary()
        self.assertEqual(400, stats["act:conversation"]["count"])


if __name__ == "__main__":
    unittest.main()


class LatencyStageTests(VaveTestCase):
    """A1: the voice round trip is timed per stage, and the stages that
    include waiting-for-the-user are informed by, not judged by, the
    budget."""

    def setUp(self):
        super().setUp()
        import assistant.latency as latency
        self.latency = latency
        self._orig_store_path = latency._store_path
        latency._store_path = lambda: Path(self.temp_dir) / "latency.json"
        self.addCleanup(setattr, latency, "_store_path",
                        self._orig_store_path)

    def test_stt_samples_land_per_outcome(self):
        self.latency.record_stt(1.2, got_text=True)
        self.latency.record_stt(8.0, got_text=False)
        stats = self.latency.summary()
        self.assertEqual(1, stats["stt:heard"]["count"])
        self.assertEqual(1, stats["stt:empty"]["count"])

    def test_brain_samples_skip_fast_path_by_construction(self):
        self.latency.record_brain(3.0, used_tools=True)
        self.latency.record_brain(1.5, used_tools=False)
        stats = self.latency.summary()
        self.assertEqual(1, stats["brain:tools"]["count"])
        self.assertEqual(1, stats["brain:conversation"]["count"])

    def test_cold_start_recorded(self):
        self.latency.record_cold_start(6.5)
        self.assertEqual(1, self.latency.summary()["cold:start"]["count"])

    def test_stt_never_flagged_even_when_slow(self):
        # A 30 s listen is the user thinking, not VAVE stalling.
        self.latency.record_stt(30.0, got_text=True)
        self.assertEqual([], self.latency.flagged(budget_seconds=12.0))

    def test_cold_start_flagged_over_its_budget(self):
        self.latency.record_cold_start(15.0)
        self.assertIn("cold:start", self.latency.flagged(budget_seconds=12.0))
