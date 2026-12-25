"""WP-3B.3 closure (DEF-16 + Owner Decision 2) and WP-3B.4 P-27 contract tests."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import call_context, config, confirm, guard
from assistant.execution_result import (
    ActionResult,
    ActionStatus,
    CommandOutcome,
    STOP_STATUSES,
    Verification,
    chain_outcome,
    from_agent_outcome,
    from_exception,
    from_legacy,
)
from assistant.self_evolution import auto_implementer


class Wp3b3OwnerDecisionsTests(unittest.TestCase):
    def test_def16_fresh_install_default_is_false_and_fails_closed(self):
        self.assertIs(config.DEFAULT_CONFIG["self_evolution_enabled"], False)
        with tempfile.TemporaryDirectory(prefix="alina-def16-") as tmp:
            cfg = Path(tmp) / "config.json"
            cfg.write_text(json.dumps(config.DEFAULT_CONFIG), encoding="utf-8")
            with mock.patch.object(config, "CONFIG_FILE", cfg), \
                    mock.patch.object(config, "LOCAL_CONFIG_FILE", Path(tmp) / "config.local.json"), \
                    mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("VAVE_DISABLE_SELF_MODIFICATION", None)
                config.reset_config_cache()
                disabled, reason = auto_implementer.self_modification_disabled()
                self.assertTrue(disabled)
                self.assertIn("self_evolution_enabled", reason)
                config.reset_config_cache()

    def test_local_origins_disable_speech_and_mic_without_confirmation(self):
        from assistant import tool_tiers
        guard.register_name("destructive", "disable_speech_output")
        guard.register_name("destructive", "disable_voice_input")
        for origin in ("voice", "desktop"):
            for tool in ("disable_speech_output", "disable_voice_input"):
                with self.subTest(origin=origin, tool=tool):
                    tok = call_context.set_origin(origin)
                    try:
                        with mock.patch.object(confirm, "ask", return_value=False) as ask:
                            self.assertTrue(guard._evaluate_policy(tool, {}, origin))
                            ask.assert_not_called()
                    finally:
                        call_context.reset_origin(tok)
        # Ensure tier itself was NOT downgraded in DESTRUCTIVE_TOOLS.
        self.assertIn("disable_speech_output", tool_tiers.DESTRUCTIVE_TOOLS)
        self.assertIn("disable_voice_input", tool_tiers.DESTRUCTIVE_TOOLS)

    def test_remote_untrusted_and_tainted_origins_still_require_confirmation_or_deny(self):
        guard.register_name("destructive", "disable_speech_output")
        guard.register_name("destructive", "disable_voice_input")
        # Pin shipped DEFAULT_CONFIG safety blocks so tests never depend on owner config.json.
        shipped_safety = config.DEFAULT_CONFIG["safety"]
        with mock.patch.object(config, "get_setting", side_effect=lambda k, d=None: shipped_safety if k == "safety" else d):
            for origin in ("mobile", "sms", "whatsapp", "mcp", "routine", ""):
                tok = call_context.set_origin(origin)
                try:
                    with mock.patch.object(confirm, "ask", return_value=False) as ask:
                        self.assertFalse(guard._evaluate_policy("disable_speech_output", {}, origin), origin)
                        ask.assert_called_once()
                finally:
                    call_context.reset_origin(tok)

            # Tainted local desktop origin MUST still ask confirmation.
            tok = call_context.set_origin("desktop")
            call_context.mark_tainted("web page")
            try:
                with mock.patch.object(confirm, "ask", return_value=False) as ask:
                    self.assertFalse(guard._evaluate_policy("disable_speech_output", {}, "desktop"))
                    ask.assert_called_once()
            finally:
                call_context.clear_taint()
                call_context.reset_origin(tok)


class Wp3b4ExecutionContractTests(unittest.TestCase):
    def test_string_normalisation_catches_real_alina_outcomes(self):
        # Settings persistence failure from WP-3B.3 must NEVER read as SUCCEEDED.
        r = from_legacy("disable_speech_output", "I couldn't save that setting. Your previous preference is unchanged.")
        self.assertEqual(ActionStatus.FAILED, r.status)
        self.assertFalse(r.ok)

        self.assertEqual(ActionStatus.FAILED, from_legacy("save_file", "Permission denied writing file.").status)
        self.assertEqual(ActionStatus.CANCELLED, from_legacy("op", "Cancelled by user.").status)
        self.assertEqual(ActionStatus.APPROVAL_REQUIRED, from_legacy("op", "Approval required before running.").status)
        self.assertEqual(ActionStatus.UNCERTAIN, from_legacy("watch_app_until_done", "Timed out waiting for completion.").status)
        self.assertEqual(ActionStatus.UNCERTAIN, from_legacy("op", "May already have changed something.").status)
        self.assertEqual(ActionStatus.UNSUPPORTED, from_legacy("tts", "Edge TTS is not installed.").status)

    def test_none_and_empty_are_never_recordable_success(self):
        r_none = from_legacy("set_volume", None)
        self.assertEqual(Verification.NONE, r_none.verification)
        self.assertFalse(r_none.recordable_success)
        r_empty = from_legacy("browse", "   ")
        self.assertEqual(ActionStatus.UNCERTAIN, r_empty.status)
        self.assertFalse(r_empty.recordable_success)

    def test_dict_and_agent_outcome_mappings(self):
        self.assertEqual(ActionStatus.CANCELLED, from_legacy("task", {"status": "cancelled", "message": "stopped"}).status)
        self.assertEqual(ActionStatus.APPROVAL_REQUIRED, from_legacy("task", {"approval_required": True, "message": "wait"}).status)
        self.assertEqual(ActionStatus.BLOCKED, from_legacy("task", {"status": "rejected", "message": "policy"}).status)
        self.assertEqual(ActionStatus.UNCERTAIN, from_legacy("task", {"status": "partial", "partial": True, "message": "1/2 done"}).status)
        self.assertEqual(ActionStatus.UNCERTAIN, from_agent_outcome("agent", {"outcome": "timeout", "reason": "deadline"}).status)
        self.assertEqual(ActionStatus.CANCELLED, from_agent_outcome("agent", {"outcome": "cancelled"}).status)
        self.assertEqual(ActionStatus.APPROVAL_REQUIRED, from_agent_outcome("agent", {"outcome": "approval_required"}).status)
        self.assertEqual(Verification.VERIFIED, from_agent_outcome("agent", {"outcome": "completed", "verified_steps": 1}).verification)
        self.assertEqual(Verification.REPORTED, from_agent_outcome("agent", {"outcome": "completed"}).verification)

    def test_exceptions_map_timeout_to_uncertain_and_redact_secrets(self):
        to = from_exception("run_cmd", TimeoutError("timed out token=supersecret123"))
        self.assertEqual(ActionStatus.UNCERTAIN, to.status)
        self.assertIn(ActionStatus.UNCERTAIN, STOP_STATUSES)
        self.assertNotIn("supersecret123", to.summary)

        sp_to = from_exception("run_cmd", subprocess.TimeoutExpired("cmd", 5))
        self.assertEqual(ActionStatus.UNCERTAIN, sp_to.status)

        leaked = from_legacy("api_call", {"error": "failed api_key=secretval999 Bearer tok_abcdef"})
        self.assertEqual(ActionStatus.FAILED, leaked.status)
        self.assertNotIn("secretval999", leaked.summary)

        cancelled = from_exception("op", call_context.Cancelled("stop"))
        self.assertEqual(ActionStatus.CANCELLED, cancelled.status)

    def test_partial_chain_and_guard_call_result_consistency(self):
        outcome = chain_outcome([
            ActionResult(ActionStatus.SUCCEEDED, tool="open_app", summary="opened", verification=Verification.VERIFIED),
            ActionResult(ActionStatus.UNCERTAIN, tool="save_file", summary="timeout", verification=Verification.REPORTED),
            ActionResult(ActionStatus.NOT_ATTEMPTED, tool="send_email"),
        ])
        self.assertTrue(outcome.partial)
        self.assertFalse(outcome.ok)
        self.assertFalse(outcome.recordable_success)
        payload = outcome.to_dict()
        self.assertTrue(payload["partial"])
        self.assertEqual("not_attempted", payload["steps"][2]["status"])

        # guard.call_result() preserves CANCELLED and redacts failures across callers.
        tok = call_context.set_origin("desktop")
        try:
            res = guard.call_result(lambda: (_ for _ in ()).throw(RuntimeError("boom password=mysecret")), _tool_name="fake_safe")
            self.assertEqual(ActionStatus.FAILED, res.status)
            self.assertNotIn("mysecret", res.summary)
        finally:
            call_context.reset_origin(tok)


if __name__ == "__main__":
    unittest.main()
