"""WP-3B.2 behavioural tests: routing order, guard coverage, chains, routines, shortcuts."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import (
    call_context,
    command_chain,
    command_handlers,
    command_routines,
    command_shortcuts,
    commands,
    config,
    guard,
    routines,
)
from assistant.execution_result import ActionStatus


class RoutingAndHandlerSafetyTests(unittest.TestCase):
    def test_open_website_runs_before_app_command_and_checks_failure(self):
        with mock.patch.object(config, "get_setting", side_effect=lambda k, d=None: {"gmail": "https://mail.google.com"} if k == "websites" else d), \
                mock.patch.object(commands.webbrowser, "open", return_value=True) as wb, \
                mock.patch.object(commands, "open_app") as open_app, \
                mock.patch.object(commands, "speak") as speak:
            commands.execute_single_command("open gmail")
            wb.assert_called_once_with("https://mail.google.com")
            open_app.assert_not_called()
            speak.assert_called_with("Opening gmail")

        with mock.patch.object(config, "get_setting", side_effect=lambda k, d=None: {"gmail": "https://mail.google.com"} if k == "websites" else d), \
                mock.patch.object(commands.webbrowser, "open", return_value=False), \
                mock.patch.object(commands, "speak") as speak:
            command_handlers.open_website("open gmail")
            self.assertIn("couldn't open", speak.call_args[0][0].lower())

        with mock.patch.object(commands.webbrowser, "open", side_effect=OSError("no browser")), \
                mock.patch.object(commands, "speak") as speak:
            command_handlers.google_search("search google for python")
            self.assertIn("couldn't open", speak.call_args[0][0].lower())

    def test_pronoun_followups_do_not_launch_or_close_fake_apps(self):
        with mock.patch.object(commands, "open_app") as open_app, \
                mock.patch.object(commands, "close_app") as close_app:
            for phrase in ("open it", "open that", "open this", "open the previous project", "close it", "close that", "kill the other browser"):
                self.assertFalse(command_handlers.handle_app_command(phrase), phrase)
            open_app.assert_not_called()
            close_app.assert_not_called()

    def test_google_search_does_not_hijack_local_or_personal_searches(self):
        with mock.patch.object(commands.webbrowser, "open", return_value=True) as wb, \
                mock.patch.object(commands, "speak"):
            for local_q in (
                "search my files for notes",
                "search the folder for budget",
                "search emails for flight",
                "search drive for roadmap",
                "search clipboard for key",
            ):
                self.assertFalse(command_handlers.google_search(local_q), local_q)
            wb.assert_not_called()

            self.assertTrue(command_handlers.google_search("search python tutorials"))
            wb.assert_called_once()

    def test_command_chain_preserves_corrections_and_negation_pronouns(self):
        self.assertEqual(
            ["open Chrome then actually use Brave instead"],
            command_chain.split_chain("open Chrome then actually use Brave instead"),
        )
        self.assertEqual(
            ["Don't delete the file; rename it"],
            command_chain.split_chain("Don't delete the file; rename it"),
        )
        self.assertEqual(
            ["open notepad", "open calculator"],
            command_chain.split_chain("open notepad then open calculator"),
        )

    def test_five_previously_unguarded_commands_now_use_guard(self):
        guard.register_name("sensitive", "take_screenshot")
        guard.register_name("sensitive", "lock_laptop")
        guard.register_name("sensitive", "git_auto_commit_and_push")
        guard.register_name("destructive", "deep_test_project")
        guard.register_name("safe", "scrape_project_ideas")

        shipped = config.DEFAULT_CONFIG["safety"]
        tok = call_context.set_origin("routine")
        try:
            with mock.patch.object(config, "get_setting", side_effect=lambda k, d=None: shipped if k == "safety" else d), \
                    mock.patch.object(guard.confirm, "ask", return_value=False), \
                    mock.patch.object(commands, "take_screenshot") as ss, \
                    mock.patch.object(commands, "lock_laptop") as lock, \
                    mock.patch.object(commands, "git_auto_commit_and_push") as git_cmd, \
                    mock.patch.object(commands, "deep_test_project") as deep, \
                    mock.patch.object(commands, "speak"):
                for cmd in ("take a screenshot", "lock laptop", "commit and push my code", "deep test the project"):
                    outcome = commands.execute_single_command_detailed(cmd)
                    self.assertTrue(outcome.handled, cmd)
                    self.assertEqual(ActionStatus.APPROVAL_REQUIRED, outcome.effective_result.status, cmd)
                ss.assert_not_called()
                lock.assert_not_called()
                git_cmd.assert_not_called()
                deep.assert_not_called()
        finally:
            call_context.reset_origin(tok)


class RoutineAndShortcutContractTests(unittest.TestCase):
    def test_custom_allow_all_routine_cannot_bypass_hard_deny_or_taint(self):
        guard.register_name("destructive", "write_file")
        guard.register_name("destructive", "run_terminal_command")
        allow_all = {
            "mode": "allow", "allow_safe": True, "allow_sensitive": True,
            "allow_destructive": True, "confirm_sensitive": False, "confirm_destructive": False,
        }
        policy = {"routine": allow_all}
        with mock.patch.object(config, "get_setting", side_effect=lambda k, d=None: policy if k == "safety" else d):
            self.assertFalse(guard._evaluate_policy("run_terminal_command", {"command": "rm -rf /"}, "routine"))
            self.assertFalse(guard._evaluate_policy("update_setting", {"key": "self_evolution_enabled", "value": True}, "routine"))
            call_context.mark_tainted("web page")
            try:
                with mock.patch.object(guard.confirm, "ask", return_value=False) as ask:
                    self.assertFalse(guard._evaluate_policy("write_file", {"path": "docs/x.txt", "content": "hi"}, "routine"))
                    ask.assert_called_once()
            finally:
                call_context.clear_taint()

    def test_routine_cancellation_stops_remaining_steps_and_records_cancelled(self):
        ran = []
        def fake_exec(cmd, auto_confirm=False):
            ran.append(cmd)
            from assistant.execution_result import ActionResult, CommandOutcome
            return CommandOutcome(handled=True, result=ActionResult(ActionStatus.SUCCEEDED, tool=cmd))

        with mock.patch.object(commands, "get_setting", side_effect=lambda k, d=None: {"test routine": ["step one", "step two"]} if k == "routines" else d), \
                mock.patch.object(commands, "execute_command_detailed", side_effect=fake_exec), \
                mock.patch.object(commands, "ask_ai", side_effect=AssertionError("should not fall through to ask_ai")), \
                mock.patch.object(commands, "speak"), \
                mock.patch.object(call_context, "check_cancelled", side_effect=call_context.Cancelled("stop")):
            outcome = commands.execute_single_command_detailed("run test routine")
        self.assertEqual([], ran)
        self.assertEqual(ActionStatus.CANCELLED, outcome.effective_result.status)

    def test_shortcut_depth_limit_and_chain_dispatch(self):
        fake_store = mock.MagicMock()
        fake_store.get_command_shortcut.return_value = {"trigger": "loop", "expansion": "loop"}
        with mock.patch.object(command_shortcuts, "_shortcut_store", return_value=fake_store), \
                mock.patch.object(commands, "speak") as speak:
            token = command_shortcuts._shortcut_depth.set(command_shortcuts.MAX_SHORTCUT_DEPTH)
            try:
                self.assertTrue(command_shortcuts.apply_shortcut("loop"))
                self.assertIn("loops back", speak.call_args[0][0].lower())
            finally:
                command_shortcuts._shortcut_depth.reset(token)

        fake_store.get_command_shortcut.return_value = {"trigger": "morning", "expansion": "time then date"}
        with mock.patch.object(command_shortcuts, "_shortcut_store", return_value=fake_store), \
                mock.patch.object(commands, "execute_command_detailed") as exec_det, \
                mock.patch.object(commands, "speak"):
            exec_det.return_value = mock.MagicMock(should_continue=True)
            self.assertTrue(command_shortcuts.apply_shortcut("morning"))
            exec_det.assert_called_once_with("time then date")

    def test_scheduled_routines_load_due_and_run_once_per_interval(self):
        with tempfile.TemporaryDirectory(prefix="alina-wp3b2-sched-") as tmp:
            sample = [
                {"name": "morning check", "command": "battery", "every_minutes": 30},
                {"name": "disabled", "command": "date", "every_minutes": 30, "enabled": False},
                {"name": "bad", "command": "time", "every_minutes": 0},
            ]
            with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": tmp}), \
                    mock.patch.object(config, "get_setting", side_effect=lambda k, d=None: sample if k == "scheduled_routines" else d):
                loaded = routines.load_routines()
                self.assertEqual(["morning check"], [r["name"] for r in loaded])
                dispatched = []
                self.assertEqual(["morning check"], routines.run_due(dispatched.append, now=1000.0))
                self.assertEqual([], routines.run_due(dispatched.append, now=1100.0))
                self.assertEqual(["morning check"], routines.run_due(dispatched.append, now=2900.0))
                self.assertEqual(["battery", "battery"], dispatched)

    def test_restricted_origin_cannot_escalate_to_routine_origin(self):
        from assistant.execution_result import ActionResult, CommandOutcome
        for outer in ("mobile", "mcp", "sms", "whatsapp", "overwatch", ""):
            seen = []
            def capture(cmd, auto_confirm=False):
                seen.append(call_context.get_origin())
                return CommandOutcome(handled=True, result=ActionResult(ActionStatus.SUCCEEDED, tool=cmd))

            tok = call_context.set_origin(outer)
            try:
                with mock.patch.object(commands, "get_setting",
                                       side_effect=lambda k, d=None: {"morning": ["deep test the project"]} if k == "routines" else d), \
                        mock.patch.object(commands, "execute_command_detailed", side_effect=capture), \
                        mock.patch.object(commands, "speak"):
                    self.assertTrue(commands.check_routines("run morning"))
                self.assertEqual([outer], seen, f"origin {outer!r} escalated")
                self.assertEqual(outer, call_context.get_origin())
            finally:
                call_context.reset_origin(tok)

        # Local interactive origins (and nested routines) still transition cleanly
        for outer in ("voice", "desktop", "routine"):
            seen = []
            def capture_local(cmd, auto_confirm=False):
                seen.append(call_context.get_origin())
                return CommandOutcome(handled=True, result=ActionResult(ActionStatus.SUCCEEDED, tool=cmd))

            tok = call_context.set_origin(outer)
            try:
                with mock.patch.object(commands, "get_setting",
                                       side_effect=lambda k, d=None: {"morning": ["battery"]} if k == "routines" else d), \
                        mock.patch.object(commands, "execute_command_detailed", side_effect=capture_local), \
                        mock.patch.object(commands, "speak"):
                    self.assertTrue(commands.check_routines("run morning"))
                self.assertEqual(["routine"], seen, f"origin {outer!r} should enter routine")
                self.assertEqual(outer, call_context.get_origin())
            finally:
                call_context.reset_origin(tok)


if __name__ == "__main__":
    unittest.main()
