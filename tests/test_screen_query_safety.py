"""Regression tests proving read-only screen queries never open apps or close windows."""

import subprocess
import unittest
from unittest import mock

from assistant.control import capabilities
from assistant.control.models import RiskLevel
from assistant.control.planner import Planner
from assistant.tool_registry import select_tools


class PlannerSingleStepReadOnlyTests(unittest.TestCase):
    def test_screen_queries_stay_single_step_without_llm_decomposition(self):
        asked = []

        def fail_if_called(prompt):
            asked.append(prompt)
            raise AssertionError("Planner should not call LLM for single-step read queries")

        planner = Planner(ask=fail_if_called)
        for goal in (
            "wht is on my screen right now ?",
            "what is going on on my screen",
            "what's on my screen?",
            "describe my screen",
            "check my battery",
            "what time is it",
        ):
            with self.subTest(goal=goal):
                steps = planner.plan(goal)
                self.assertEqual([{"label": goal, "depends_on": []}], steps)
                self.assertEqual([], asked)

    def test_chained_screen_and_send_still_uses_planner(self):
        calls = []

        def fake_ask(prompt):
            calls.append(prompt)
            return '[{"label": "Checking the screen", "depends_on": []}, {"label": "Sending the result to Telegram", "depends_on": [0]}]'

        steps = Planner(ask=fake_ask).plan("check what is on my screen and then send it to telegram")
        self.assertEqual(1, len(calls))
        self.assertEqual(2, len(steps))


class ScreenToolSelectionSafetyTests(unittest.TestCase):
    @staticmethod
    def _names(instruction):
        return [t["function"]["name"] for t in select_tools(instruction)]

    def test_screen_read_questions_only_offer_readonly_screen_tools(self):
        forbidden = {
            "open_app",
            "close_window",
            "close_app",
            "focus_window",
            "click_at",
            "click_element",
            "type_text",
            "press_key",
            "run_terminal_command",
            "tell_battery",
        }
        for query in (
            "wht is on my screen right now ?",
            "what is on my screen right now",
            "what is going on on my screen?",
            "whats on my screen",
            "describe my screen",
            "read my screen",
            "look at my screen",
        ):
            with self.subTest(query=query):
                names = set(self._names(query))
                self.assertIn("analyze_screen", names)
                self.assertIn("read_screen", names)
                self.assertIn("list_windows", names)
                self.assertTrue(names.isdisjoint(forbidden), f"Unexpected mutating tools offered for {query!r}: {names & forbidden}")

    def test_plural_screenshots_still_keeps_screenshot_tools_in_budget(self):
        names = set(self._names("Taking screenshots"))
        self.assertIn("take_screenshot", names)
        self.assertIn("analyze_screen", names)

    def test_explicit_mutating_screen_requests_keep_action_tools(self):
        names = set(self._names("click the submit button on my screen"))
        self.assertIn("click_element", names)


class DesktopMutationCapabilityRiskTests(unittest.TestCase):
    def test_closing_windows_requires_high_risk_approval(self):
        cap = capabilities.capability_for_tool("close_window")
        self.assertEqual(RiskLevel.HIGH, capabilities.risk_for(cap))

    def test_launching_apps_has_dedicated_medium_capability(self):
        cap = capabilities.capability_for_tool("open_app")
        self.assertEqual("system.app.launch", cap)
        self.assertEqual(RiskLevel.MEDIUM, capabilities.risk_for(cap))

    def test_listing_windows_stays_low_risk(self):
        cap = capabilities.capability_for_tool("list_windows")
        self.assertEqual(RiskLevel.LOW, capabilities.risk_for(cap))


class NoConsoleFlashTests(unittest.TestCase):
    def test_get_windows_start_apps_passes_create_no_window(self):
        from assistant import tasks_apps

        tasks_apps._STARTAPPS_CACHE = None
        tasks_apps._STARTAPPS_CACHE_TIME = 0
        with mock.patch.object(subprocess, "check_output", return_value=b"[]") as mocked:
            tasks_apps._get_windows_start_apps()
        mocked.assert_called_once()
        expected_flag = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.assertEqual(expected_flag, mocked.call_args.kwargs.get("creationflags"))


if __name__ == "__main__":
    unittest.main()
