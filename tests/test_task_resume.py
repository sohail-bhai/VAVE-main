import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assistant import (
    activity, audit, call_context, commands, desktop_execution, files, netflix_task, system_tasks,
)
from tests.test_netflix_playback import MOVIE, PROFILE, NetflixFixture


class SwitchAway(NetflixFixture):
    def __init__(self, label, *, after_click=False):
        super().__init__()
        self.label = label
        self.after_click = after_click
        self.interrupted = False

    def call(self, function, _tool_name=None, **arguments):
        if (_tool_name == "choose_from_list" and arguments.get("name") == self.label
                and not self.interrupted):
            self.interrupted = True
            if self.after_click:
                result = function(**arguments)
                self.focus = 102
                return result
            self.focus = 102
        return super().call(function, _tool_name, **arguments)


class TaskResumeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(netflix_task, "_PAUSED", {}))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(folder).resolve()
        self.enterContext(patch.object(audit, "_audit_path", self.folder / "audit.jsonl"))
        token = call_context.set_origin("desktop")
        self.addCleanup(call_context.reset_origin, token)
        self.say = self.enterContext(patch.object(commands, "speak"))
        self.generic = self.enterContext(patch.object(commands, "ask_ai"))

    def run_command(self, phrase):
        self.assertTrue(commands.execute_command(phrase))
        return self.say.call_args.args[0]

    def test_same_chain_resumes_after_unrelated_file_task(self):
        (self.folder / "Agenda.txt").write_text("The demo is Friday.", encoding="utf-8")
        with SwitchAway(PROFILE) as host:
            self.assertIn("paused", self.run_command("open Netflix and open my profile"))
            self.assertEqual([], host.actions)
            parked = netflix_task._PAUSED[PROFILE.casefold()]
            chain = parked.execution.chain_id
            self.assertEqual("paused", activity.chain_items()[0]["outcome"])

            with patch.object(files, "shares", return_value=[self.folder]), \
                 patch("assistant.file_summary._summarize", return_value="Friday demo."):
                result = self.run_command("summarize Agenda.txt and save the summary")
            self.assertIn("Verified summary saved", result)
            self.assertEqual([], host.actions)

            self.assertIn("paused", self.run_command("continue"))
            self.assertEqual([], host.actions)
            host.focus = 101
            self.assertIn(PROFILE, self.run_command("yeah, continue the work you were doing"))

        self.assertEqual([("profiles", PROFILE)], host.actions)
        card = activity.chain_items()[0]
        self.assertEqual("completed", card["outcome"])
        self.assertEqual({chain}, {step["chain"] for step in card["steps"]})
        self.assertEqual(1, sum(step["name"].startswith("open ") for step in card["steps"]))
        self.generic.assert_not_called()
        self.assertEqual({}, netflix_task._PAUSED)

    def test_resume_verifies_a_profile_click_that_already_landed(self):
        with SwitchAway(PROFILE, after_click=True) as host:
            host.pages["home"] = (f"Current profile: {PROFILE}", "Movies")
            self.assertIn("paused", self.run_command("open Netflix and open my profile"))
            host.focus = 101
            self.assertIn("opened", self.run_command("continue Netflix"))
        self.assertEqual([("profiles", PROFILE)], host.actions)

    def test_resume_verifies_playback_without_toggling_it_again(self):
        with SwitchAway("Play", after_click=True) as host:
            self.assertIn("paused", self.run_command(
                "open Netflix and open my profile and play a new movie"))
            self.assertEqual("playing", host.state)
            host.focus = 101
            self.assertIn(f"playing '{MOVIE}'", self.run_command("resume"))
        self.assertEqual(1, sum(name == "Play" for _, name in host.actions))
        self.assertEqual(1, sum(name == PROFILE for _, name in host.actions))

    def test_same_handle_with_a_different_browser_tab_stays_paused(self):
        with SwitchAway(PROFILE) as host:
            self.assertIn("paused", self.run_command("open Netflix and open my profile"))
            host.focus = 101
            expected = host.windows[101]
            host.windows[101] = desktop_execution.Window(101, expected.process, "Other tab")
            self.assertIn("paused", self.run_command("continue Netflix"))
            self.assertEqual([], host.actions)
            host.windows[101] = expected
            self.assertIn("opened", self.run_command("continue Netflix"))
        self.assertEqual([("profiles", PROFILE)], host.actions)

    def test_a_paused_browser_scan_never_reclaims_focus(self):
        with NetflixFixture() as host:
            host.focus = 101
            execution = netflix_task.NetflixExecution()
            execution.bind(101)
            with execution.scope(), \
                 patch.object(system_tasks, "activate_window") as activate, \
                 patch.object(system_tasks, "_nudge_accessibility") as nudge, \
                 patch.object(system_tasks, "_is_chromium_window", return_value=True):
                window = type("Window", (), {"NativeWindowHandle": 101})()
                host.focus = 102
                with self.assertRaises(desktop_execution.DesktopFocusLost):
                    system_tasks._prepare_window_for_scan(window)
            activate.assert_not_called()
            nudge.assert_not_called()

    def test_a_replaced_window_cannot_receive_the_saved_action(self):
        with SwitchAway(PROFILE) as host:
            self.assertIn("paused", self.run_command("open Netflix and open my profile"))
            host.focus = 101
            host.windows[101] = desktop_execution.Window(101, 9000, "Netflix")
            self.assertIn("original Netflix window closed", self.run_command("continue"))
        self.assertEqual([], host.actions)
        self.assertEqual({}, netflix_task._PAUSED)

    def test_multiple_paused_tasks_require_a_profile(self):
        with SwitchAway(PROFILE) as host:
            self.assertIn("paused", self.run_command("open Netflix and open my profile"))
            host.label = "Guest"
            host.interrupted = False
            self.assertIn("paused", self.run_command("open Netflix and select Guest profile"))
            question = self.run_command("continue")
            self.assertIn("Which Netflix task", question)
            self.assertIn(PROFILE, question)
            self.assertIn("Guest", question)
            self.assertEqual([], host.actions)
            host.focus = 101
            self.assertIn("opened", self.run_command(f"continue Netflix for {PROFILE}"))
        self.assertEqual([("profiles", PROFILE)], host.actions)
        self.assertEqual({"guest"}, set(netflix_task._PAUSED))

    def test_another_app_chain_is_not_treated_as_a_profile_request(self):
        with NetflixFixture():
            self.assertFalse(netflix_task.handle_profile(
                "open Netflix and open Notepad", self.say))
        self.say.assert_not_called()
