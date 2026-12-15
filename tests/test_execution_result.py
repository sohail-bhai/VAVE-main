"""Phase 2C WP1: canonical execution-result contract and legacy adapters.

Covers the mandatory adapter scenarios: None-returning tools, nonempty
error strings, booleans, dicts (ok/error/dry-run/blocked/outcome),
exceptions (blocked/approval/cancelled/failed), agent-loop outcomes,
and CommandOutcome aggregation (partial chains, dry-run not success).
"""
import unittest

from assistant.execution_result import (
    ActionResult, ActionStatus, CommandOutcome, Verification,
    chain_outcome, from_agent_outcome, from_exception, from_legacy,
)


class ToolDenied(Exception):
    pass


class Cancelled(Exception):
    pass


class LegacyAdapterTests(unittest.TestCase):
    def test_none_is_claimed_success_without_evidence(self):
        result = from_legacy("set_volume", None)
        self.assertEqual(result.status, ActionStatus.SUCCEEDED)
        self.assertEqual(result.verification, Verification.NONE)
        self.assertFalse(result.recordable_success)
        self.assertTrue(result.ok)

    def test_nonempty_success_string_is_reported_not_verified(self):
        result = from_legacy("open_app", "Opening Notepad...")
        self.assertEqual(result.status, ActionStatus.SUCCEEDED)
        self.assertEqual(result.verification, Verification.REPORTED)
        self.assertTrue(result.recordable_success)

    def test_error_strings_are_failures(self):
        for text in ("Error: file not found", "Failed to send screenshot.",
                     "Could not capture screenshot.", "Agent failed.",
                     "Agent reached maximum steps.", "Unable to connect"):
            result = from_legacy("some_tool", text)
            self.assertEqual(result.status, ActionStatus.FAILED, text)
            self.assertFalse(result.ok)

    def test_unsupported_strings(self):
        result = from_legacy("send_telegram_screenshot",
                             "Telegram is not configured. Please set it.")
        self.assertEqual(result.status, ActionStatus.UNSUPPORTED)
        self.assertEqual(result.verification, Verification.NONE)

    def test_empty_string_is_uncertain(self):
        result = from_legacy("some_tool", "   ")
        self.assertEqual(result.status, ActionStatus.UNCERTAIN)
        self.assertFalse(result.recordable_success)

    def test_bool_results(self):
        self.assertEqual(from_legacy("remember_fact", True).status,
                         ActionStatus.SUCCEEDED)
        self.assertEqual(from_legacy("remember_fact", False).status,
                         ActionStatus.FAILED)

    def test_dict_ok_and_error(self):
        ok = from_legacy("run_coding_workflow", {"ok": True, "report": "done"})
        self.assertEqual(ok.status, ActionStatus.SUCCEEDED)
        self.assertEqual(ok.summary, "done")
        bad = from_legacy("run_coding_workflow", {"ok": False, "report": "no"})
        self.assertEqual(bad.status, ActionStatus.FAILED)
        err = from_legacy("x", {"error": "boom"})
        self.assertEqual(err.status, ActionStatus.FAILED)

    def test_dict_dry_run_and_blocked(self):
        planned = from_legacy("x", {"ok": True, "dry_run": True})
        self.assertEqual(planned.status, ActionStatus.DRY_RUN)
        blocked = from_legacy("x", {"ok": False, "dry_run": True, "blocked": "no"})
        self.assertEqual(blocked.status, ActionStatus.BLOCKED)
        self.assertFalse(planned.recordable_success)

    def test_dry_run_flag_demotes_success_only(self):
        planned = from_legacy("open_app", "Opening...", dry_run=True)
        self.assertEqual(planned.status, ActionStatus.DRY_RUN)
        failed = from_legacy("open_app", "Error: nope", dry_run=True)
        self.assertEqual(failed.status, ActionStatus.FAILED)

    def test_verified_assertion_is_caller_driven(self):
        result = from_legacy("desktop_click", "Clicked", verified=True)
        self.assertEqual(result.verification, Verification.VERIFIED)

    def test_action_result_passes_through(self):
        original = ActionResult(ActionStatus.FAILED, tool="x", summary="no")
        self.assertIs(from_legacy("x", original), original)


class ExceptionMappingTests(unittest.TestCase):
    def test_tool_denied_is_blocked(self):
        result = from_exception("delete_file", ToolDenied("denied by policy"))
        self.assertEqual(result.status, ActionStatus.BLOCKED)
        self.assertEqual(result.verification, Verification.NONE)

    def test_confirm_denial_is_approval_required(self):
        result = from_exception("x", ToolDenied("stored"), denied_kind="confirm")
        self.assertEqual(result.status, ActionStatus.APPROVAL_REQUIRED)

    def test_cancellation(self):
        result = from_exception("x", Cancelled("stopped"))
        self.assertEqual(result.status, ActionStatus.CANCELLED)
        self.assertFalse(result.recordable_success)

    def test_other_exception_is_failed(self):
        result = from_exception("x", RuntimeError("kaboom"))
        self.assertEqual(result.status, ActionStatus.FAILED)
        self.assertIn("kaboom", result.summary)


class AgentOutcomeMappingTests(unittest.TestCase):
    def test_completed_is_reported(self):
        result = from_agent_outcome("brain", {"outcome": "completed", "output": "Done"})
        self.assertEqual(result.status, ActionStatus.SUCCEEDED)
        self.assertEqual(result.verification, Verification.REPORTED)

    def test_completed_with_verified_steps_is_verified(self):
        result = from_agent_outcome("brain", {
            "outcome": "completed", "output": "Done",
            "verified_steps": ["click_save"]})
        self.assertEqual(result.verification, Verification.VERIFIED)

    def test_out_of_steps_is_uncertain_not_success(self):
        result = from_agent_outcome("brain", {"outcome": "out_of_steps",
                                              "output": "halfway"})
        self.assertEqual(result.status, ActionStatus.UNCERTAIN)
        self.assertFalse(result.ok)

    def test_failed_and_unknown_never_succeed(self):
        for outcome in ("failed", "error", "repeated_call_stopped", "weird"):
            result = from_agent_outcome("brain", {"outcome": outcome})
            self.assertNotEqual(result.status, ActionStatus.SUCCEEDED, outcome)


class CommandOutcomeTests(unittest.TestCase):
    def test_handled_without_effect_path_is_unverified(self):
        outcome = CommandOutcome(handled=True)
        self.assertTrue(outcome.handled)
        self.assertTrue(outcome.ok)  # legacy claim preserved
        self.assertFalse(outcome.recordable_success)

    def test_not_handled(self):
        outcome = CommandOutcome(handled=False)
        self.assertFalse(outcome.ok)
        self.assertFalse(outcome.recordable_success)

    def test_chain_partial(self):
        outcome = chain_outcome([
            ActionResult(ActionStatus.SUCCEEDED, tool="a"),
            ActionResult(ActionStatus.FAILED, tool="b"),
            ActionResult(ActionStatus.NOT_ATTEMPTED, tool="c"),
        ])
        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.partial)
        self.assertFalse(outcome.recordable_success)

    def test_chain_all_succeeded(self):
        outcome = chain_outcome([
            ActionResult(ActionStatus.SUCCEEDED, tool="a"),
            ActionResult(ActionStatus.SUCCEEDED, tool="b"),
        ])
        self.assertTrue(outcome.ok)
        self.assertTrue(outcome.recordable_success)
        self.assertFalse(outcome.partial)

    def test_chain_dry_run_is_not_success(self):
        outcome = chain_outcome([
            ActionResult(ActionStatus.DRY_RUN, tool="a"),
        ])
        self.assertFalse(outcome.ok)
        self.assertFalse(outcome.recordable_success)

    def test_chain_none_evidence_is_not_recordable(self):
        outcome = chain_outcome([
            from_legacy("set_volume", None),
            ActionResult(ActionStatus.SUCCEEDED, tool="b"),
        ])
        self.assertTrue(outcome.ok)
        self.assertFalse(outcome.recordable_success)

    def test_should_continue_is_separate_from_ok(self):
        outcome = CommandOutcome(handled=True, should_continue=True,
                                 result=ActionResult(ActionStatus.FAILED))
        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.should_continue)


if __name__ == "__main__":
    unittest.main()
