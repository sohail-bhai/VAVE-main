"""Phase 2C WP3/WP4: router outcome propagation + dependent-chain policy.

Fakes replace ``execute_single_command`` with handlers that run tools
through the real guard, so the action sink the detailed router reads is
the production mechanism. Scenarios: handled-but-failed, blocked step
stops a chain, dry-run steps are not successes, quit is the only
should_continue=False, successful chains reach learned_routines.record.
"""
import json
import os
import tempfile
import unittest
from unittest import mock

from assistant import call_context, commands, guard, learned_routines
from assistant.execution_result import ActionResult, ActionStatus, from_legacy


def _ok_tool():
    return "done"


def _error_tool():
    return "Error: it broke"


class _VoicePrincipalMixin:
    """Phase 2D: ambient origin is missing (deny-safe); these scenarios
    model the local voice principal, so assign it explicitly (the
    pre-2D ambient default these tests were written against)."""

    def setUp(self):
        self._origin_token = call_context.set_origin("voice")

    def tearDown(self):
        call_context.reset_origin(self._origin_token)


def _fake_single(mapping, calls):
    def fake(command, auto_confirm=False, as_said=None):
        calls.append(command)
        mapping[command]()
        return True
    return fake


class DetailedSingleTests(_VoicePrincipalMixin, unittest.TestCase):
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


class QuitSemanticsTests(_VoicePrincipalMixin, unittest.TestCase):
    def test_quit_is_the_only_stop(self):
        with mock.patch.object(commands, "speak"):
            outcome = commands.execute_command_detailed("quit")
            self.assertFalse(outcome.should_continue)
            self.assertTrue(outcome.handled)
            self.assertFalse(commands.execute_command("quit"))


class ChainPolicyTests(_VoicePrincipalMixin, unittest.TestCase):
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


class _CancelToken:
    def check(self):
        raise call_context.Cancelled("cancelled mid-chain")


class PartialAndUncertainChainTests(_VoicePrincipalMixin, unittest.TestCase):
    def _run_chain(self, mapping, text):
        calls = []
        fake = _fake_single(mapping, calls)
        with mock.patch.object(commands, "execute_single_command", fake), \
                mock.patch.object(commands, "speak"):
            outcome = commands.execute_command_detailed(text)
        return outcome, calls

    def test_cancelled_after_partial_execution_is_partial_not_success(self):
        def cancel():
            with call_context.cancellation_scope(_CancelToken()):
                guard.call_result(_ok_tool, _tool_name="open_app")

        outcome, calls = self._run_chain({
            "first": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
            "second": cancel,
            "third": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
        }, "first then second then third")
        self.assertEqual(calls, ["first", "second"])
        self.assertTrue(outcome.partial)
        self.assertFalse(outcome.recordable_success)
        self.assertEqual(outcome.steps[1].status, ActionStatus.CANCELLED)

    def test_uncertain_external_effect_stops_dependent_chain(self):
        outcome, calls = self._run_chain({
            "first": lambda: guard.call_result(lambda: "", _tool_name="x_tool"),
            "second": lambda: guard.call_result(_ok_tool, _tool_name="open_app"),
        }, "first then second")
        self.assertEqual(calls, ["first"])
        self.assertEqual(outcome.steps[0].status, ActionStatus.UNCERTAIN)
        self.assertEqual(outcome.steps[1].status, ActionStatus.NOT_ATTEMPTED)

    def test_adapters_never_reexecute_a_tool(self):
        executions = []

        def counting():
            executions.append(1)
            return "done"

        def step():
            guard.call_result(counting, _tool_name="open_app")

        self._run_chain({"only step": step}, "only step")
        self.assertEqual(len(executions), 1)


class LearnedRoutineGatingTests(unittest.TestCase):
    """WP5/F-01: only effect-proven chains are ever counted."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._prev = os.environ.get("VAVE_DATA_DIR")
        os.environ["VAVE_DATA_DIR"] = self._tmp.name
        learned_routines.clear()

    def tearDown(self):
        learned_routines.clear()
        if self._prev is None:
            os.environ.pop("VAVE_DATA_DIR", None)
        else:
            os.environ["VAVE_DATA_DIR"] = self._prev
        self._tmp.cleanup()

    @staticmethod
    def _ok(tool="open_app"):
        return ActionResult(ActionStatus.SUCCEEDED, tool=tool)

    def test_no_outcomes_no_count(self):
        self.assertFalse(learned_routines.record(
            "open a then b", ["open a", "b"]))
        self.assertEqual(learned_routines._load(), {})

    def test_failed_chain_repeated_three_times_never_offered(self):
        bad = [self._ok(), ActionResult(ActionStatus.FAILED, tool="x")]
        for _ in range(3):
            self.assertFalse(learned_routines.record(
                "open a then b", ["open a", "b"], outcomes=bad))
        self.assertIsNone(learned_routines.pending_suggestion())
        self.assertEqual(learned_routines._load(), {})

    def test_non_success_statuses_never_count(self):
        for status in (ActionStatus.BLOCKED, ActionStatus.APPROVAL_REQUIRED,
                       ActionStatus.CANCELLED, ActionStatus.DRY_RUN,
                       ActionStatus.UNCERTAIN, ActionStatus.NOT_ATTEMPTED):
            with self.subTest(status=status):
                learned_routines.clear()
                outcomes = [self._ok(), ActionResult(status, tool="x")]
                self.assertFalse(learned_routines.record(
                    "open a then b", ["open a", "b"], outcomes=outcomes))
                self.assertEqual(learned_routines._load(), {})

    def test_evidence_free_success_never_counted(self):
        outcomes = [from_legacy("set_volume", None), self._ok()]
        self.assertFalse(learned_routines.record(
            "open a then b", ["open a", "b"], outcomes=outcomes))
        self.assertEqual(learned_routines._load(), {})

    def test_successful_chain_offered_on_third_effect_proven_repeat(self):
        outcomes = [self._ok(), self._ok()]
        self.assertFalse(learned_routines.record(
            "open a then b", ["open a", "b"], outcomes=outcomes))
        self.assertFalse(learned_routines.record(
            "open a then b", ["open a", "b"], outcomes=outcomes))
        self.assertTrue(learned_routines.record(
            "open a then b", ["open a", "b"], outcomes=outcomes))
        entry = next(iter(learned_routines._load().values()))
        self.assertEqual(entry["evidence"], "effect")
        self.assertGreaterEqual(entry["count"], 3)

    def test_legacy_entry_is_kept_but_must_reearn_suggestion(self):
        path = learned_routines._path()
        path.write_text(json.dumps({"open a then b": {
            "text": "open a then b", "steps": ["open a", "b"],
            "count": 3, "suggested": True}}), encoding="utf-8")
        # Not deleted, but handled-era evidence no longer offers it.
        self.assertIsNone(learned_routines.pending_suggestion())
        outcomes = [self._ok(), self._ok()]
        self.assertFalse(learned_routines.record(
            "open a then b", ["open a", "b"], outcomes=outcomes))
        self.assertIsNone(learned_routines.pending_suggestion())
        learned_routines.record("open a then b", ["open a", "b"], outcomes=outcomes)
        self.assertTrue(learned_routines.record(
            "open a then b", ["open a", "b"], outcomes=outcomes))
        self.assertIsNotNone(learned_routines.pending_suggestion())
        entry = learned_routines._load()["open a then b"]
        self.assertEqual(entry["evidence"], "effect")
        self.assertEqual(entry["steps"], ["open a", "b"])


if __name__ == "__main__":
    unittest.main()
