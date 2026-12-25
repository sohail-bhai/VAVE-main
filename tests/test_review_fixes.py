"""Regression tests for defects found by the whole-repo review.

Each class pins one finding: telemetry redirects, a silent audit failure, a
stored grant reaching every confirmation channel, a desktop origin that has no
policy block yet, URL scheme refusal, and an unreadable approval store.
"""
import os
import unittest
from pathlib import Path
from unittest import mock

from tests.support import VaveTestCase


class DataDirPrecedenceTests(VaveTestCase):
    def test_telemetry_writers_follow_the_redirect(self):
        # These three used to read a `vave_data_dir` setting that does not
        # exist, so a test run rewrote the user's real telemetry files.
        from assistant import latency, usefulness_eval
        from gui import palette_memory

        saved_results = usefulness_eval.RESULTS_PATH
        saved_override = palette_memory._path_override
        try:
            usefulness_eval.RESULTS_PATH = None
            palette_memory._path_override = None
            self.assertEqual(Path(self.temp_dir) / "latency.json",
                             latency._store_path())
            self.assertEqual(Path(self.temp_dir) / "usefulness_eval.json",
                             usefulness_eval._results_path())
            self.assertEqual(Path(self.temp_dir) / "palette_recents.json",
                             palette_memory._store_path())
        finally:
            usefulness_eval.RESULTS_PATH = saved_results
            palette_memory._path_override = saved_override


class AuditFailureTests(VaveTestCase):
    def test_a_failed_ledger_write_is_logged_not_swallowed(self):
        from assistant import audit

        audit.configure(Path(self.temp_dir) / "audit.jsonl", 5_000_000, 3)
        with mock.patch("builtins.open", side_effect=OSError("disk full")), \
                mock.patch.object(audit.logger, "warning") as warning:
            audit_id = audit.append({"event": "task_journal"})

        self.assertTrue(audit_id)
        warning.assert_called_once()


class AsyncGrantTests(unittest.TestCase):
    def test_a_stored_grant_answers_the_phone_without_prompting(self):
        from assistant import confirm

        broker = confirm.ConfirmationBroker()
        bus = mock.Mock()
        broker.configure(bus)
        with mock.patch("assistant.approvals.consume_grant",
                        return_value=True):
            allowed = broker.request_confirmation(
                "run_terminal_command (destructive) with ...", "mobile",
                tool="run_terminal_command")

        self.assertTrue(allowed)
        bus.emit.assert_not_called()

    def test_no_bus_does_not_burn_the_grant(self):
        # A process with nowhere to ask must not spend an approval it cannot
        # use; the grant has to survive for the next real prompt.
        from assistant import confirm

        broker = confirm.ConfirmationBroker()
        with mock.patch("assistant.approvals.consume_grant") as consume:
            self.assertFalse(broker._ask_async_channel(
                "delete a file", "mobile"))
        consume.assert_not_called()

    def test_a_timed_out_question_is_kept_for_a_person(self):
        import queue as queue_module

        from assistant import confirm

        broker = confirm.ConfirmationBroker()
        broker.configure(mock.Mock())
        with mock.patch.object(queue_module.Queue, "get",
                               side_effect=queue_module.Empty), \
                mock.patch("assistant.approvals.record") as record:
            allowed = broker._ask_async_channel(
                "format the drive", "mobile", tool="run_shell",
                tier="destructive")

        self.assertFalse(allowed)
        record.assert_called_once()
        self.assertEqual("format the drive", record.call_args[0][0])

    def test_no_grant_still_asks_the_channel(self):
        from assistant import confirm

        broker = confirm.ConfirmationBroker()
        bus = mock.Mock()
        broker.configure(bus)
        from assistant import events
        with mock.patch("assistant.approvals.consume_grant", return_value=False), \
                mock.patch.object(confirm, "WAIT_SECONDS", 0), \
                mock.patch("assistant.approvals.record") as record, \
                mock.patch.object(confirm, "_toast_stored_approval"):
            self.assertFalse(broker._ask_async_channel("delete a file", "mobile"))

        # Exactly one prompt. Expiration is a separate event for the same ID.
        request_id = bus.emit.call_args_list[0].kwargs["req_id"]
        self.assertEqual(bus.emit.call_args_list, [
            mock.call(events.EVENT_CONFIRM_REQUEST, "delete a file",
                      req_id=request_id, origin="mobile"),
            mock.call(events.EVENT_CONFIRM_EXPIRED, "Approval timed out",
                      req_id=request_id),
        ])
        record.assert_called_once()
        self.assertFalse(broker.resolve(request_id, True))


class DesktopOriginTests(unittest.TestCase):
    def test_an_origin_missing_from_config_inherits_the_voice_policy(self):
        from assistant import guard

        policy = {"voice": {"mode": "allow", "allow_safe": True,
                            "allow_sensitive": False,
                            "confirm_sensitive": True,
                            "confirm_destructive": True}}

        def setting(key, default=None):
            return policy if key == "safety" else default

        with mock.patch.object(guard.config, "get_setting",
                               side_effect=setting), \
                mock.patch.object(guard.confirm, "ask",
                                  return_value=True) as ask:
            allowed = guard._evaluate_policy(
                "run_terminal_command", {"command": "echo hi"}, "desktop")

        self.assertTrue(allowed)
        ask.assert_called_once()

    def test_an_unknown_origin_with_no_policy_at_all_still_denies(self):
        from assistant import guard

        with mock.patch.object(guard.config, "get_setting",
                               side_effect=lambda key, default=None:
                               {} if key == "safety" else default):
            allowed = guard._evaluate_policy(
                "run_terminal_command", {"command": "echo hi"}, "desktop")

        self.assertFalse(allowed)


class MobileOriginTests(unittest.TestCase):
    def test_the_mobile_policy_is_not_the_voice_policy(self):
        # API/phone work must not inherit voice's allow_sensitive.
        from assistant import config

        safety = config.DEFAULT_CONFIG["safety"]
        self.assertIn("mobile", safety)
        self.assertFalse(safety["mobile"]["allow_sensitive"])
        self.assertTrue(safety["mobile"]["confirm_sensitive"])


    def test_a_step_less_task_also_runs_as_mobile(self):
        # A goal that never split into steps still comes from the API or the
        # phone; without its own origin it inherited voice's allow_sensitive.
        from assistant import call_context
        from assistant.control.executor import TaskExecutor

        seen = {}

        def runner(goal, context, agent=None, token=None, task_id=""):
            seen["origin"] = call_context.get_origin()
            return "done"

        plane = mock.Mock()
        plane.get_helper.return_value = None
        plane.complete_task.return_value = "done"
        task = mock.Mock(helper_id=None, id="task-1", origin="")
        executor = TaskExecutor(plane=plane, runner=runner)

        pending = call_context.set_origin("voice")
        try:
            executor._run_single(task, mock.Mock(cancelled=False))
            self.assertEqual("mobile", seen["origin"])
            # The caller's own origin comes back, not the executor's.
            self.assertEqual("voice", call_context.get_origin())
        finally:
            call_context.reset_origin(pending)


class JournalHealthTests(VaveTestCase):
    def test_a_fresh_ledger_is_ok_and_the_check_is_registered(self):
        from pathlib import Path

        from assistant import audit, doctor

        audit.configure(Path(self.temp_dir) / "audit.jsonl", 5_000_000, 3)
        self.assertIn(doctor.check_journal_health, doctor.CHECKS)
        result = doctor.check_journal_health()
        self.assertEqual(doctor.OK, result["status"])


class EndpointSchemeTests(unittest.TestCase):
    def test_cloud_refuses_a_non_http_endpoint(self):
        from assistant import cloud_brain

        candidate = {"base": "file:///etc", "key": "", "model": "x",
                     "entry": {"label": "x"}}
        with self.assertRaises(cloud_brain._Refused):
            cloud_brain._post(candidate, {})

    def test_ollama_refuses_a_non_http_url(self):
        from assistant import ai_brain

        def setting(key, default=None):
            if key == "ollama_url":
                return "file:///etc/passwd"
            return default

        with mock.patch.object(ai_brain, "get_setting", side_effect=setting):
            with self.assertRaises(ValueError):
                ai_brain.query_local_llm_chat(
                    [{"role": "user", "content": "hi"}])


class ApprovalStoreErrorTests(VaveTestCase):
    def _store(self):
        return Path(os.environ["VAVE_DATA_DIR"]) / "pending_approvals.json"

    def test_a_corrupt_store_is_reported(self):
        from assistant import approvals

        self._store().write_text("{not json", encoding="utf-8")

        self.assertTrue(approvals.load_error())
        self.assertEqual([], approvals.entries())

    def test_an_absent_store_is_not_an_error(self):
        from assistant import approvals

        self.assertEqual("", approvals.load_error())

    def test_doctor_warns_about_a_corrupt_store(self):
        from assistant import doctor

        self._store().write_text("{not json", encoding="utf-8")

        result = doctor.check_pending_approvals()
        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("could not be read", result["detail"])

    def test_the_settings_page_shows_the_same_problem(self):
        from gui.pages import settings_page

        self._store().write_text("{not json", encoding="utf-8")
        self.assertTrue(settings_page.headless_error())


if __name__ == "__main__":
    unittest.main()
