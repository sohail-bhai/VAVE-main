"""Phase 2C WP2: guard.call_result outcome propagation + action sink.

Scenarios: successful str/None tools, error-string tool, exception,
policy-blocked (hard-deny), approval-required (confirm says no),
cancelled mid-flight, dry-run simulation without execution, sink
recording parity between call and call_result, and the ai_brain
run_task_step_result wrapper. No real confirm prompt is ever waited on:
confirm.ask is stubbed.
"""
import unittest
from unittest import mock

from assistant import call_context, guard
from assistant.execution_result import ActionStatus
import assistant.ai_brain as ai_brain


def _str_tool():
    return "done"


def _none_tool():
    return None


def _error_tool():
    return "Error: the thing broke"


def _raising_tool():
    raise RuntimeError("kaboom")


class _FakeToken:
    def check(self):
        raise call_context.Cancelled("stopped by user")


class CallResultTests(unittest.TestCase):
    def setUp(self):
        guard.set_kill_switch(False)
        # Phase 2D: the ambient origin default is missing (deny-safe),
        # not "voice". These tests exercise result normalisation under
        # the local voice principal, so assign it explicitly — the same
        # thing VaveTestCase does for harness-based tests.
        self._origin_token = call_context.set_origin("voice")

    def tearDown(self):
        call_context.reset_origin(self._origin_token)

    def test_success_string(self):
        result = guard.call_result(_str_tool, _tool_name="open_app")
        self.assertEqual(result.status, ActionStatus.SUCCEEDED)
        self.assertEqual(result.tool, "open_app")

    def test_none_tool_is_unverified_success(self):
        result = guard.call_result(_none_tool, _tool_name="set_volume")
        self.assertEqual(result.status, ActionStatus.SUCCEEDED)
        self.assertFalse(result.recordable_success)

    def test_error_string_tool_is_failure(self):
        result = guard.call_result(_error_tool, _tool_name="some_tool")
        self.assertEqual(result.status, ActionStatus.FAILED)

    def test_exception_is_failure_with_detail(self):
        result = guard.call_result(_raising_tool, _tool_name="some_tool")
        self.assertEqual(result.status, ActionStatus.FAILED)
        self.assertIn("kaboom", result.summary)

    def test_hard_denied_is_blocked(self):
        with mock.patch.object(guard.confirm, "ask", return_value=True):
            result = guard.call_result(
                lambda key=None, value=None: "changed",
                _tool_name="update_setting",
                key="safety.voice.allow_safe", value=True)
        self.assertEqual(result.status, ActionStatus.BLOCKED)

    def test_confirm_refusal_is_approval_required(self):
        token = call_context.set_origin("mobile")
        try:
            with mock.patch.object(guard.confirm, "ask", return_value=False):
                result = guard.call_result(_str_tool, _tool_name="take_screenshot")
        finally:
            call_context.reset_origin(token)
        self.assertEqual(result.status, ActionStatus.APPROVAL_REQUIRED)

    def test_cancelled_before_execution(self):
        with call_context.cancellation_scope(_FakeToken()):
            result = guard.call_result(_str_tool, _tool_name="open_app")
        self.assertEqual(result.status, ActionStatus.CANCELLED)

    def test_dry_run_simulates_without_executing(self):
        executed = []

        def tool():
            executed.append(True)
            return "done"

        token = call_context.set_dry_run(True)
        try:
            result = guard.call_result(tool, _tool_name="open_app")
        finally:
            call_context.reset_dry_run(token)
        self.assertEqual(result.status, ActionStatus.DRY_RUN)
        self.assertEqual(executed, [])  # unregistered name simulates, never runs

    def test_call_still_returns_raw_value(self):
        self.assertEqual(guard.call(_str_tool, _tool_name="open_app"), "done")
        self.assertIsNone(guard.call(_none_tool, _tool_name="set_volume"))

    def test_call_still_raises_tool_denied(self):
        with mock.patch.object(guard.confirm, "ask", return_value=False):
            with self.assertRaises(guard.ToolDenied):
                guard.call(lambda key=None, value=None: "x",
                           _tool_name="update_setting",
                           key="safety.voice.allow_safe", value=True)

    def test_sink_records_both_entry_points(self):
        with call_context.action_sink_scope() as sink:
            guard.call(_str_tool, _tool_name="open_app")
            guard.call_result(_none_tool, _tool_name="set_volume")
            guard.call_result(_raising_tool, _tool_name="some_tool")
        self.assertEqual([r.tool for r in sink],
                         ["open_app", "set_volume", "some_tool"])
        self.assertEqual(sink[0].status, ActionStatus.SUCCEEDED)
        self.assertEqual(sink[2].status, ActionStatus.FAILED)


class RunTaskStepResultTests(unittest.TestCase):
    def test_completed_text_maps_to_succeeded(self):
        with mock.patch.object(ai_brain, "run_task_step", return_value="All done"):
            result = ai_brain.run_task_step_result("do the thing")
        self.assertEqual(result.status, ActionStatus.SUCCEEDED)

    def test_executor_style_error_dict_maps_to_failed(self):
        with mock.patch.object(ai_brain, "run_task_step",
                               return_value={"ok": False, "error": "no model"}):
            result = ai_brain.run_task_step_result("do the thing")
        self.assertEqual(result.status, ActionStatus.FAILED)

    def test_unreachable_model_is_failed_not_success(self):
        with mock.patch.object(ai_brain, "run_task_step",
                               side_effect=RuntimeError("Ollama unreachable")):
            result = ai_brain.run_task_step_result("do the thing")
        self.assertEqual(result.status, ActionStatus.FAILED)
        self.assertIn("Ollama unreachable", result.summary)


if __name__ == "__main__":
    unittest.main()
