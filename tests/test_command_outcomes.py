"""Phase 2C WP3/WP4: router outcome propagation + dependent-chain policy.

Fakes replace ``execute_single_command`` with handlers that run tools
through the real guard, so the action sink the detailed router reads is
the production mechanism. Scenarios: handled-but-failed, blocked step
stops a chain, dry-run steps are not successes, quit is the only
should_continue=False, successful chains reach learned_routines.record.
"""
import unittest
from unittest import mock

from assistant import call_context, commands, guard
from assistant.execution_result import ActionStatus


def _ok_tool():
    return "done"


def _error_tool():
    return "Error: it broke"


def _fake_single(mapping, calls):
    def fake(command, auto_confirm=False, as_said=None):
        calls.append(command)
        mapping[command]()
        return True
    return fake


class DetailedSingleTests(unittest.TestCase):
    def test_tool_failure_is_effect_failure_but_conversation_continues(self):
        calls = []
        fake = _fake_single(
            {"do the thing": lambda: guard.call_result(
                _error_tool, _tool_name="some_tool")}, calls)
        with mock.patch.object(commands, "execute_single_command", fake), \
                mock.patch.object(commands, "speak"):
            outcome = commands.execute_command_detailed("do the thing")
            legacy = commands.execute_command("do the thing")
        self.assertTrue(outcome.handled)
        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.should_continue)
        self.assertTrue(legacy)  # controller lifecycle preserved

    def test_tool_success_is_recordable(self):
        calls = []
        fake = _fake_single(
            {"do the thing": lambda: guard.call_result(
                _ok_tool, _tool_name="open_app")}, calls)
        with mock.patch.object(commands, "execute_single_command", fake), \
                mock.patch.object(commands, "speak"):
            outcome = commands.execute_command_detailed("do the thing")
        self.assertTrue(outcome.ok)
        self.assertTrue(outcome.recordable_success)

    def test_handler_exception_still_propagates(self):
        def boom(command, auto_confirm=False, as_said=None):
            raise RuntimeError("handler exploded")

        with mock.patch.object(commands, "execute_single_command", boom), \
                mock.patch.object(commands, "speak"):
            with self.assertRaises(RuntimeError):
                commands.execute_command_detailed("do the thing")


class QuitSemanticsTests(unittest.TestCase):
    def test_quit_is_the_only_stop(self):
        with mock.patch.object(commands, "speak"):
            outcome = commands.execute_command_detailed("quit")
            self.assertFalse(outcome.should_continue)
            self.assertTrue(outcome.handled)
            self.assertFalse(commands.execute_command("quit"))


class ChainPolicyTests(unittest.TestCase):
    def _run_chain(self, mapping, text):
        calls = []
        fake = _fake_single(mapping, calls)
        with mock.patch.object(commands, "execute_single_command", fake), \
                mock.patch.object(commands, "speak"):
            outcome = commands.execute_command_detailed(text)
        return outcome, calls

    def test_failed_prerequisite_stops_dependent_steps(self):
        outcome, calls = self._run_chain({
            "first": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
            "second": lambda: guard.call_result(_error_tool, _tool_name="x_tool"),
            "third": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
        }, "first then second then third")
        self.assertEqual(calls, ["first", "second"])  # third never ran
        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.partial)
        self.assertEqual(outcome.steps[-1].status, ActionStatus.NOT_ATTEMPTED)
        self.assertTrue(outcome.should_continue)

    def test_blocked_step_stops_chain(self):
        def blocked():
            guard.call_result(lambda key=None, value=None: "changed",
                              _tool_name="update_setting",
                              key="safety.voice.allow_safe", value=True)

        outcome, calls = self._run_chain({
            "first": blocked,
            "second": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
        }, "first then second")
        self.assertEqual(calls, ["first"])
        self.assertEqual(outcome.steps[0].status, ActionStatus.BLOCKED)
        self.assertEqual(outcome.steps[1].status, ActionStatus.NOT_ATTEMPTED)

    def test_successful_chain_reaches_learned_routines(self):
        with mock.patch("assistant.learned_routines.record",
                        return_value=False) as record:
            outcome, calls = self._run_chain({
                "first": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
                "second": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
            }, "first then second")
        self.assertTrue(outcome.ok)
        self.assertTrue(outcome.recordable_success)
        record.assert_called_once()

    def test_failed_chain_never_reaches_learned_routines(self):
        with mock.patch("assistant.learned_routines.record",
                        return_value=False) as record:
            outcome, calls = self._run_chain({
                "first": lambda: guard.call_result(_error_tool, _tool_name="x"),
                "second": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
            }, "first then second")
        self.assertFalse(outcome.ok)
        record.assert_not_called()

    def test_dry_run_chain_is_not_a_success_and_not_learned(self):
        token = call_context.set_dry_run(True)
        try:
            with mock.patch("assistant.learned_routines.record",
                            return_value=False) as record:
                outcome, calls = self._run_chain({
                    "first": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
                    "second": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
                }, "first then second")
        finally:
            call_context.reset_dry_run(token)
        self.assertEqual(calls, ["first", "second"])  # rehearsal explores all
        self.assertFalse(outcome.ok)
        self.assertFalse(outcome.recordable_success)
        self.assertTrue(all(s.status is ActionStatus.DRY_RUN for s in outcome.steps))
        record.assert_not_called()


if __name__ == "__main__":
    unittest.main()
