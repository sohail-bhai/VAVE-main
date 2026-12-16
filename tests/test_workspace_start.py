"""Tests for 'start <workspace>' (assistant/workspace_start.py, roadmap R3a)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import workspace_start


class WorkspaceStartTests(unittest.TestCase):
    def setUp(self):
        from assistant import call_context
        # Phase 2D: workspace steps run through guard.call; ambient
        # origin is missing (deny-safe) by default. This command is
        # dispatched under the local voice principal.
        self._origin_token = call_context.set_origin("voice")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.notes = self.folder / "notes.txt"
        self.notes.write_text("remember this", encoding="utf-8")
        self.spec = {
            "app": "code",
            "folder": str(self.folder),
            "notes": str(self.notes),
            "tabs": ["https://example.com/a", "https://example.com/a",
                     "https://example.com/b"],
        }

    def tearDown(self):
        from assistant import call_context
        call_context.reset_origin(self._origin_token)

    def _settings(self, workspaces=None, routines=None):
        workspaces = {"work": self.spec} if workspaces is None else workspaces
        routines = routines or {}

        def setting(key, default=None):
            if key == "workspaces":
                return workspaces
            if key == "routines":
                return routines
            return default

        return setting

    def test_start_work_runs_each_step_once_through_guard(self):
        with mock.patch.object(workspace_start, "get_setting",
                               side_effect=self._settings()):
            with mock.patch("assistant.commands.get_setting",
                            side_effect=lambda key, default=None: default):
                with mock.patch.object(workspace_start, "_open_app",
                                       return_value="ok") as open_app:
                    with mock.patch.object(workspace_start, "_open_path",
                                           return_value="ok") as open_path:
                        with mock.patch.object(workspace_start, "webbrowser") as browser:
                            with mock.patch.object(
                                workspace_start.guard, "call",
                                side_effect=lambda fn, _tool_name=None, **kw: fn()) as guard_call:
                                with mock.patch("assistant.speech.speak") as speak:
                                    handled = workspace_start.handle_workspace_command(
                                        "start work")
        self.assertTrue(handled)
        open_app.assert_called_once_with("code")
        self.assertEqual(2, open_path.call_count)
        self.assertEqual(
            [str(self.folder), str(self.notes)],
            [str(call.args[0]) for call in open_path.call_args_list])
        self.assertEqual(
            ["https://example.com/a", "https://example.com/b"],
            [call.args[0] for call in browser.open.call_args_list])
        self.assertEqual(
            ["open_app", "open_workspace_path", "open_workspace_path",
             "open_website", "open_website"],
            [call.kwargs.get("_tool_name") for call in guard_call.call_args_list])
        self.assertIn("Workspace work:", speak.call_args.args[0])

    def test_one_failed_step_says_why_and_the_others_still_run(self):
        def fake_open_path(path):
            raise OSError("folder is gone")

        with mock.patch.object(workspace_start, "get_setting",
                               side_effect=self._settings()):
            with mock.patch("assistant.commands.get_setting",
                            side_effect=lambda key, default=None: default):
                with mock.patch.object(workspace_start, "_open_app",
                                       return_value="ok") as open_app:
                    with mock.patch.object(workspace_start, "_open_path",
                                           side_effect=fake_open_path):
                        with mock.patch.object(workspace_start, "webbrowser") as browser:
                            with mock.patch("assistant.speech.speak") as speak:
                                handled = workspace_start.handle_workspace_command(
                                    "start work")
        self.assertTrue(handled)
        open_app.assert_called_once()
        self.assertEqual(2, browser.open.call_count)
        spoken = speak.call_args.args[0]
        self.assertIn("failed: folder is gone", spoken)
        self.assertIn("the app", spoken)

    def test_reserved_phrase_is_refused(self):
        setting = self._settings(routines={"work": {"command": "anything"}})
        routines = {"work": {"command": "anything"}}
        with mock.patch.object(workspace_start, "get_setting", side_effect=setting):
            with mock.patch("assistant.commands.get_setting",
                            side_effect=lambda key, default=None: (
                                routines if key == "routines" else default)):
                with self.assertRaises(ValueError) as caught:
                    workspace_start.validate_workspace_name("work")
        self.assertIn("routine", str(caught.exception))
        with self.assertRaises(ValueError):
            workspace_start.validate_workspace_name("notepad")

    def test_unrelated_command_falls_through(self):
        with mock.patch.object(workspace_start, "get_setting",
                               side_effect=self._settings()):
            self.assertFalse(workspace_start.handle_workspace_command("start lunch"))


if __name__ == "__main__":
    unittest.main()
