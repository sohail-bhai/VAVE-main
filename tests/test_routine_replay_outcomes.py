"""Phase 2C closure: learned/config routine replay consumes canonical
outcomes (not the legacy handled-boolean).

Replay is a dependent sequence: the first failed/blocked/approval-held/
cancelled/uncertain/unsupported or unrecognized step stops it, later
steps never run (no duplicated or cascading effects from a broken
prerequisite), a quit step propagates should_continue=False to the
controller lifecycle, and routines that invoke each other terminate.
"""

import unittest
from unittest import mock

from assistant import commands
from assistant.execution_result import (
    ActionResult, ActionStatus, CommandOutcome)


def _outcome(status=ActionStatus.SUCCEEDED, summary="", handled=True,
             should_continue=True):
    return CommandOutcome(
        handled=handled, should_continue=should_continue,
        result=ActionResult(status, summary=summary))


class RoutineReplayStopTests(unittest.TestCase):
    ROUTINES = {"dev mode": ["step one", "step two", "step three"]}

    def _run(self, outcomes_by_step):
        ran = []

        def fake_detailed(cmd, auto_confirm=False):
            ran.append(cmd)
            return outcomes_by_step[cmd]

        with mock.patch("assistant.commands.get_setting",
                        return_value=self.ROUTINES), \
                mock.patch("assistant.commands.speak"), \
                mock.patch("assistant.commands.execute_command_detailed",
                           side_effect=fake_detailed):
            handled = commands.check_routines("dev mode")
        return handled, ran

    def test_successful_replay_runs_every_step_exactly_once(self):
        handled, ran = self._run({s: _outcome() for s in
                                  ("step one", "step two", "step three")})
        self.assertTrue(handled)
        self.assertEqual(["step one", "step two", "step three"], ran)

    def test_failed_prerequisite_stops_replay(self):
        handled, ran = self._run({
            "step one": _outcome(),
            "step two": _outcome(ActionStatus.FAILED, "disk full"),
            "step three": _outcome(),
        })
        self.assertTrue(handled)  # handled (stopped honestly), not fallen through
        self.assertEqual(["step one", "step two"], ran)

    def test_each_stop_status_halts_replay(self):
        for status in (ActionStatus.BLOCKED, ActionStatus.CANCELLED,
                       ActionStatus.UNCERTAIN,
                       ActionStatus.APPROVAL_REQUIRED,
                       ActionStatus.UNSUPPORTED):
            with self.subTest(status=status):
                handled, ran = self._run({
                    "step one": _outcome(status, "nope"),
                    "step two": _outcome(),
                    "step three": _outcome(),
                })
                self.assertTrue(handled)
                self.assertEqual(["step one"], ran)

    def test_unrecognized_step_stops_replay(self):
        handled, ran = self._run({
            "step one": _outcome(handled=False),
            "step two": _outcome(),
            "step three": _outcome(),
        })
        self.assertTrue(handled)
        self.assertEqual(["step one"], ran)

    def test_dry_run_step_does_not_stop_replay(self):
        handled, ran = self._run({
            "step one": _outcome(ActionStatus.DRY_RUN),
            "step two": _outcome(),
            "step three": _outcome(),
        })
        self.assertTrue(handled)
        self.assertEqual(["step one", "step two", "step three"], ran)

    def test_quit_step_propagates_as_quit_not_fallthrough(self):
        from assistant.command_routines import _QuitRoutine
        with self.assertRaises(_QuitRoutine):
            self._run({
                "step one": _outcome(),
                "step two": _outcome(should_continue=False),
                "step three": _outcome(),
            })

    def test_nested_routines_terminate(self):
        routines = {"alpha": ["run beta"], "beta": ["run alpha"]}
        calls = []

        def fake_detailed(cmd, auto_confirm=False):
            calls.append(cmd)
            # Simulate the router reaching the other routine recursively.
            commands.check_routines(cmd)
            return _outcome()

        with mock.patch("assistant.commands.get_setting",
                        return_value=routines), \
                mock.patch("assistant.commands.speak"), \
                mock.patch("assistant.commands.execute_command_detailed",
                           side_effect=fake_detailed):
            handled = commands.check_routines("alpha")
        self.assertTrue(handled)
        # Depth cap (3) stops the ping-pong; a handful of calls, not a hang.
        self.assertLessEqual(len(calls), 6)


class RoutineQuitPropagationTests(unittest.TestCase):
    """execute_single_command_detailed turns _QuitRoutine into the
    canonical lifecycle outcome instead of swallowing it as unhandled."""

    def test_quit_routine_becomes_should_continue_false(self):
        from assistant.command_routines import _QuitRoutine
        with mock.patch("assistant.commands.execute_single_command",
                        side_effect=_QuitRoutine):
            outcome = commands.execute_single_command_detailed("dev mode")
        self.assertTrue(outcome.handled)
        self.assertFalse(outcome.should_continue)


    def test_chain_stops_and_quits_when_a_step_quits(self):
        seen = []

        def fake_single(step, auto_confirm=False, as_said=None):
            seen.append(step)
            return _outcome(should_continue=False)

        with mock.patch("assistant.commands.execute_single_command_detailed",
                        side_effect=fake_single):
            outcome = commands.execute_command_detailed("first then second")
        self.assertEqual(["first"], seen)
        self.assertFalse(outcome.should_continue)
        self.assertEqual(ActionStatus.NOT_ATTEMPTED,
                         outcome.steps[-1].status)


if __name__ == "__main__":
    unittest.main()
