"""Routing each request to the model that can actually do it.

The rule these tests defend: a project-scale task never lands on the small
model, a keystroke task never waits for a large one, and a task that visibly
stalls gets one tier up before it is allowed to fail.

Everything is mocked: no Ollama, no model loading, no network.
"""

import unittest
from unittest import mock

import assistant.ai_brain as ai_brain
import assistant.tool_registry as tool_registry
import assistant.model_selection as model_selection
import assistant.model_router as model_router


class ClassificationTests(unittest.TestCase):
    def test_empty_and_greeting_requests_are_simple(self):
        self.assertEqual(model_router.level_for(""), "simple")
        self.assertEqual(model_router.level_for("hello"), "simple")

    def test_atomic_desktop_work_is_simple(self):
        for command in ("close notepad", "press ctrl+s", "what time is it",
                        "open the run dialog and launch calculator",
                        "take a screenshot"):
            with self.subTest(command=command):
                self.assertEqual(model_router.level_for(command), "simple")

    def test_three_mechanical_steps_are_standard_not_complex(self):
        decision = model_router.classify(
            "open notepad, type the shopping list and save it")
        self.assertEqual(decision["level"], "standard")
        self.assertTrue(any("mechanical" in reason for reason in decision["reasons"]))

    def test_a_desktop_chain_is_never_project_work(self):
        decision = model_router.classify(
            "open netflix, click sohail and play the first movie")
        self.assertEqual(decision["level"], "standard")

    def test_reasoning_work_is_standard(self):
        for command in (
            "research the latest news on quantum computing and summarise it",
            "compare these two laptops and recommend one",
            "fix the bug in my python script",
            "rename the file report.txt to final.txt",
            "find my hackwave presentation, open it, check the numbers against "
            "the spreadsheet and then fix the last slide",
        ):
            with self.subTest(command=command):
                self.assertEqual(model_router.level_for(command), "standard")

    def test_project_scale_work_is_complex(self):
        for command in (
            "implement a REST API backed by a database schema and a test suite",
            "build a full stack app with docker and a test suite",
            "refactor the authentication module and add unit tests",
            "write a comprehensive technical specification for the pipeline",
        ):
            with self.subTest(command=command):
                self.assertEqual(model_router.level_for(command), "complex")

    def test_a_file_name_is_not_project_evidence(self):
        # "pipeline.xlsx" contains "pipeline"; that is a file, not a project.
        self.assertEqual(
            model_router.level_for(
                "create a spreadsheet called build/pipeline.xlsx with a header "
                "row and three stages"),
            "standard")

    def test_a_url_does_not_add_complexity(self):
        self.assertEqual(
            model_router.level_for(
                "open https://example.com/api/docs and summarise the page"),
            "standard")

    def test_one_reasoning_word_does_not_make_project_work(self):
        # "write" alone is a standard task; only project-scale evidence makes
        # it complex, so a 14B model is not loaded to write a short email.
        self.assertEqual(model_router.level_for("write a short email to sam"),
                         "standard")

    def test_a_long_mechanical_request_stays_standard(self):
        command = ("open chrome and click the profile button and then open "
                   "settings and click privacy and scroll down and take a "
                   "screenshot")
        self.assertEqual(model_router.level_for(command), "standard")

    def test_evidence_is_reported_for_diagnostics(self):
        decision = model_router.classify("implement a database migration")
        self.assertIn("project-scale", " ".join(decision["reasons"]))
        self.assertGreater(decision["score"], 0)


class SelectModelTests(unittest.TestCase):
    def setUp(self):
        ai_brain._unavailable_models.clear()
        self.addCleanup(ai_brain._unavailable_models.clear)

    def _select(self, instruction, tiers=("small", "mid", "big"),
                installed=True, ram=True, routing=True, escalation=True,
                pinned=None, slow=(), unfit=()):
        def fake_setting(key, default=None):
            if key == "model_routing_enabled":
                return routing
            if key == "model_escalation_enabled":
                return escalation
            return default

        # Provide synthetic <=3B metadata so tier-ordering tests stay isolated
        # from the runtime <=3B hardware eligibility check (tested separately).
        with mock.patch.object(model_selection, "_tier_models", return_value=tiers), \
                mock.patch.object(model_selection, "check_local_model_eligibility",
                                  return_value={"eligible": True, "reason": "synthetic_test"}), \
                mock.patch.object(model_selection, "_is_installed",
                                  side_effect=lambda name: bool(name) and installed), \
                mock.patch.object(model_selection, "_can_run_deep", return_value=ram), \
                mock.patch.object(model_selection, "_pinned_model",
                                  return_value=pinned), \
                mock.patch.object(model_selection, "_too_slow",
                                  side_effect=lambda name: name in slow), \
                mock.patch.object(model_selection, "_quality_too_low",
                                  side_effect=lambda name: name in unfit), \
                mock.patch.object(model_selection, "get_setting",
                                  side_effect=fake_setting):
            return ai_brain.select_model(instruction)

    def test_a_measured_slow_model_is_routed_around(self):
        # Live evidence: qwen3:4b averaged 107s a call while the 3B averaged
        # 9s, so every routed standard task looked hung for minutes.
        self.assertEqual(
            self._select("compare these two laptops", slow=("mid",)), "small")

    def test_a_slow_middle_tier_does_not_hide_a_usable_large_model(self):
        self.assertEqual(
            self._select("implement a database schema", slow=("mid",)), "big")

    def test_a_model_that_measures_bad_tool_choices_is_routed_around(self):
        self.assertEqual(
            self._select("compare these two laptops", unfit=("mid",)), "small")

    def test_the_probe_reads_the_tool_the_model_chose(self):
        from assistant import model_probe
        message = {"tool_calls": [{"function": {"name": "read_file"}}]}
        self.assertEqual(model_probe._chosen_tool(message), "read_file")
        self.assertEqual(model_probe._chosen_tool({}), "")

    def test_the_probe_counts_a_wrong_choice_as_a_failure(self):
        from assistant import model_probe, model_stats
        replies = iter([
            {"tool_calls": [{"function": {"name": "open_app"}}]},
            {"content": "sure, I will open it"},
        ])
        cases = (("open notepad", "open_app"),
                 ("read data/notes.txt", "read_file"))
        with mock.patch.object(ai_brain, "query_local_llm_chat",
                               side_effect=lambda *a, **k: next(replies)), \
                mock.patch.object(model_selection, "local_model_metadata",
                                  return_value={"parameter_size": "1.0B"}), \
                mock.patch.object(model_stats, "record_probe") as recorded:
            result = model_probe.run("m:1b", cases)
        self.assertEqual((result["passed"], result["total"]), (1, 2))
        recorded.assert_called_once_with("m:1b", 1, 2)

    def test_simple_work_uses_the_small_model(self):
        self.assertEqual(self._select("close notepad"), "small")

    def test_a_comma_separated_desktop_chain_moves_to_standard(self):
        # split_steps does not split on commas, so passing its count made this
        # look like two steps and kept a three-action chain on the 3B model.
        self.assertEqual(
            self._select("open netflix, click sohail and play the first movie"),
            "mid")

    def test_reasoning_work_uses_the_standard_model(self):
        self.assertEqual(self._select("compare these two laptops"), "mid")

    def test_project_work_uses_the_largest_model(self):
        self.assertEqual(
            self._select("implement a database schema and a test suite"), "big")

    def test_project_work_falls_back_when_the_large_model_cannot_fit(self):
        self.assertEqual(
            self._select("implement a database schema", ram=False), "mid")

    def test_standard_work_falls_back_when_the_standard_model_is_missing(self):
        def fake_installed(name):
            return name == "small"

        with mock.patch.object(model_selection, "_tier_models",
                               return_value=("small", "mid", "big")), \
                mock.patch.object(model_selection, "_is_installed",
                                  side_effect=fake_installed), \
                mock.patch.object(model_selection, "_pinned_model", return_value=None):
            self.assertEqual(ai_brain.select_model("compare these two laptops"),
                             "small")
        self.assertTrue(ai_brain._is_unserviceable("mid"))

    def test_routing_off_uses_the_small_model(self):
        self.assertEqual(
            self._select("implement a database schema", routing=False), "small")

    def test_escalation_off_uses_the_small_model(self):
        self.assertEqual(
            self._select("compare these two laptops", escalation=False), "small")

    def test_the_same_route_is_logged_once(self):
        with self.assertLogs("assistant.model_selection", level="INFO") as logs:
            self._select("compare these two laptops")
            self._select("compare these two laptops")
        self.assertEqual(sum("routing" in line for line in logs.output), 1)

    def test_a_pinned_model_outranks_routing(self):
        self.assertEqual(self._select("implement a database schema",
                                      pinned="pinned:7b"), "pinned:7b")

    def test_blank_overrides_fall_back_to_the_tier_settings(self):
        from assistant.config import get_setting
        with mock.patch.object(model_selection, "get_setting",
                               side_effect=lambda key, default=None: (
                                   "" if key.startswith("model_route_") else
                                   default)):
            simple, standard, complex_model = ai_brain._tier_models()
        self.assertEqual(simple, "qwen2.5:3b")
        # Blank overrides mean \"no override\"; the mocked setting has no smart
        # model, so the level is simply unset rather than a made-up name.
        self.assertEqual(standard, "")


class EscalationTests(unittest.TestCase):
    def setUp(self):
        ai_brain._unavailable_models.clear()
        self.addCleanup(ai_brain._unavailable_models.clear)

    def _next(self, current, tiers=("small", "mid", "big"), installed=True,
              routing=True):
        def fake_setting(key, default=None):
            if key == "model_routing_enabled":
                return routing
            if key == "model_escalation_enabled":
                return True
            return default

        with mock.patch.object(model_selection, "_tier_models", return_value=tiers), \
                mock.patch.object(model_selection, "check_local_model_eligibility",
                                  return_value={"eligible": True, "reason": "synthetic_test"}), \
                mock.patch.object(model_selection, "_is_installed",
                                  side_effect=lambda name: bool(name) and installed), \
                mock.patch.object(model_selection, "_can_run_deep", return_value=True), \
                mock.patch.object(model_selection, "get_setting",
                                  side_effect=fake_setting):
            return ai_brain.next_stronger_model(current)

    def test_a_stuck_task_moves_one_tier_up(self):
        self.assertEqual(self._next("small"), "mid")
        self.assertEqual(self._next("mid"), "big")

    def test_the_largest_model_has_nowhere_to_go(self):
        self.assertIsNone(self._next("big"))

    def test_an_unknown_model_is_not_escalated_blindly(self):
        self.assertIsNone(self._next("some-other-model"))

    def test_routing_off_means_no_escalation(self):
        self.assertIsNone(self._next("small", routing=False))

    def test_a_missing_tier_is_skipped(self):
        self.assertEqual(self._next("small", tiers=("small", "", "big")), "big")

    def test_the_chain_has_no_duplicates(self):
        with mock.patch.object(model_selection, "_tier_models",
                               return_value=("small", "small", "")):
            self.assertEqual(ai_brain.escalation_chain(), ["small"])


class ThinkModeTests(unittest.TestCase):
    def _payload(self, think_setting):
        import json

        reply = mock.MagicMock()
        reply.__enter__ = lambda self: self
        reply.__exit__ = lambda self, *args: False
        reply.read.return_value = json.dumps(
            {"message": {"content": "ok"}}).encode()
        with mock.patch.object(ai_brain, "get_setting",
                               side_effect=lambda key, default=None: (
                                   think_setting if key == "ollama_think"
                                   else default)), \
                mock.patch("assistant.ai_brain.urllib.request.urlopen",
                           return_value=reply) as urlopen, \
                mock.patch("assistant.ai_brain.installed_models",
                           return_value=None):
            ai_brain.query_local_llm_chat(
                [{"role": "user", "content": "hi"}], model="qwen2.5:3b")
        request = urlopen.call_args[0][0]
        return json.loads(request.data.decode())

    def test_agent_turns_do_not_think_by_default(self):
        self.assertFalse(self._payload(False)["think"])

    def test_thinking_can_be_turned_on(self):
        self.assertTrue(self._payload(True)["think"])


class ConfiguredSiteHintTests(unittest.TestCase):
    def test_an_installed_app_behind_a_configured_site_gets_the_desktop_hint(self):
        def fake_setting(key, default=None):
            if key == "websites":
                return {"docs": "https://example.com/docs"}
            return default

        with mock.patch.object(tool_registry, "get_setting", side_effect=fake_setting), \
                mock.patch.object(tool_registry, "_has_installed_desktop_app",
                                  side_effect=lambda name: name == "docs"):
            hint = tool_registry._site_hint("open docs")
        self.assertIn("DESKTOP APP ONLY", hint["content"])
        self.assertIn("docs", hint["content"])

    def test_an_uninstalled_configured_site_keeps_its_browser_route(self):
        def fake_setting(key, default=None):
            if key == "websites":
                return {"docs": "https://example.com/docs"}
            return default

        with mock.patch.object(tool_registry, "get_setting", side_effect=fake_setting), \
                mock.patch.object(tool_registry, "_has_installed_desktop_app",
                                  return_value=False):
            hint = tool_registry._site_hint("open docs")
        self.assertIn("browse(", hint["content"])


class AppIndexWarmUpTests(unittest.TestCase):
    def test_warming_starts_a_daemon_thread(self):
        from assistant import system_tasks

        class Immediate:
            def __init__(self, target=None, daemon=None, name=None):
                self._target = target
                self.daemon = daemon

            def start(self):
                self._target()

        with mock.patch.object(system_tasks.threading, "Thread", Immediate) \
                if hasattr(system_tasks, "threading") else mock.patch("threading.Thread", Immediate):
            with mock.patch.object(system_tasks, "_get_windows_start_apps",
                                   return_value=[]) as apps:
                self.assertTrue(system_tasks.warm_app_index())
        apps.assert_called_once()

    def test_a_failing_warm_up_is_swallowed(self):
        from assistant import system_tasks

        class Immediate:
            def __init__(self, target=None, daemon=None, name=None):
                self._target = target

            def start(self):
                self._target()

        with mock.patch("threading.Thread", Immediate), \
                mock.patch.object(system_tasks, "_get_windows_start_apps",
                                  side_effect=RuntimeError("no shell")):
            self.assertTrue(system_tasks.warm_app_index())


class LatencyStatsTests(unittest.TestCase):
    def test_near_zero_samples_do_not_make_a_slow_model_look_fast(self):
        import os
        import tempfile
        from assistant import model_stats
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, {"VAVE_DATA_DIR": folder}):
            for seconds in (96.5, 302.0, 0.0, 0.0, 0.0, 0.0):
                model_stats.record("slow:4b", seconds)
            self.assertGreater(model_stats.recent_average("slow:4b"), 60)

    def test_an_unmeasured_model_is_not_called_slow(self):
        self.assertFalse(ai_brain._too_slow("never-ran:1b"))

    def test_a_probe_score_round_trips(self):
        import os
        import tempfile
        from assistant import model_stats
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, {"VAVE_DATA_DIR": folder}):
            self.assertIsNone(model_stats.probe_score("m:1b"))
            model_stats.record_probe("m:1b", 3, 6)
            self.assertAlmostEqual(model_stats.probe_score("m:1b"), 0.5)

    def test_instant_failures_are_not_stored_as_fast_responses(self):
        import os
        import tempfile
        from assistant import model_stats
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, {"VAVE_DATA_DIR": folder}):
            model_stats.record("m:1b", 90.0)
            for _ in range(5):
                model_stats.record("m:1b", 0.0, ok=False)
            self.assertGreater(model_stats.recent_average("m:1b"), 60)

    def test_an_unprobed_model_is_not_called_low_quality(self):
        self.assertFalse(ai_brain._quality_too_low("never-probed:1b"))


class RoutingDoctorTests(unittest.TestCase):
    def test_the_doctor_reports_the_routing_table(self):
        from assistant import doctor
        with mock.patch.object(model_selection, "_tier_models",
                               return_value=("a:1b", "b:4b", "c:14b")):
            result = doctor.check_model_routing()
        self.assertEqual(result["status"], doctor.OK)
        self.assertIn("a:1b", result["detail"])
        self.assertIn("c:14b", result["detail"])

    def test_the_doctor_says_which_measured_model_is_skipped(self):
        from assistant import doctor
        with mock.patch.object(model_selection, "_tier_models",
                               return_value=("a:1b", "b:4b", "")), \
                mock.patch.object(model_selection, "_too_slow",
                                  side_effect=lambda name: name == "b:4b"), \
                mock.patch.object(model_selection, "_quality_too_low",
                                  return_value=False):
            result = doctor.check_model_routing()
        self.assertIn("b:4b skipped (slow)", result["detail"])

    def test_no_standard_model_warns(self):
        from assistant import doctor
        with mock.patch.object(model_selection, "_tier_models",
                               return_value=("a:1b", "", "")), \
                mock.patch.object(model_selection, "get_setting", return_value=True):
            result = doctor.check_model_routing()
        self.assertEqual(result["status"], doctor.WARN)


if __name__ == "__main__":
    unittest.main()
