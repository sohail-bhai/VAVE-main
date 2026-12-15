"""Unit tests for packaging: the `vave` subcommand spellings in main.py."""

import os
import sys
import unittest
from unittest import mock

import main as vave_main


class SubcommandTests(unittest.TestCase):
    def test_expand_subcommand(self):
        self.assertEqual(["--gui"], vave_main._expand_subcommand(["gui"]))
        self.assertEqual(["--server"], vave_main._expand_subcommand(["serve"]))
        self.assertEqual(["--once"], vave_main._expand_subcommand(["once"]))
        self.assertEqual(["--smoke-test"], vave_main._expand_subcommand(["smoke"]))

    def test_expand_keeps_trailing_options(self):
        self.assertEqual(["--server", "--port", "9000"],
                         vave_main._expand_subcommand(["serve", "--port", "9000"]))
        self.assertEqual(["--gui", "--no-speech"],
                         vave_main._expand_subcommand(["gui", "--no-speech"]))

    def test_flags_and_unknown_words_pass_through(self):
        self.assertEqual(["--gui"], vave_main._expand_subcommand(["--gui"]))
        self.assertEqual([], vave_main._expand_subcommand([]))
        self.assertEqual(["frobnicate"], vave_main._expand_subcommand(["frobnicate"]))
        self.assertEqual(["pair"], vave_main._expand_subcommand(["pair"]))

    def test_pair_args_keeps_only_port(self):
        self.assertEqual(["--port", "9000"],
                         vave_main._pair_args(["--port", "9000"]))
        self.assertEqual([], vave_main._pair_args(["--host", "0.0.0.0"]))
        self.assertEqual(["--port", "9000"],
                         vave_main._pair_args(["--port", "9000", "--verbose"]))
        self.assertEqual([], vave_main._pair_args(["--port"]))

    def test_expanded_forms_parse(self):
        args = vave_main.build_parser().parse_args(
            vave_main._expand_subcommand(["serve", "--port", "9000"]))
        self.assertTrue(args.server)
        self.assertEqual(9000, args.port)

        args = vave_main.build_parser().parse_args(
            vave_main._expand_subcommand(["smoke"]))
        self.assertTrue(args.smoke_test)

    def test_pair_routes_to_api_entry_point(self):
        with mock.patch("assistant.api.app.main", return_value=7) as api_main:
            self.assertEqual(7, vave_main.main(["pair"]))
            api_main.assert_called_once_with(["--pair"])

    def test_pair_forwards_port(self):
        with mock.patch("assistant.api.app.main", return_value=0) as api_main:
            vave_main.main(["pair", "--port", "9000"])
            api_main.assert_called_once_with(["--pair", "--port", "9000"])

    def test_smoke_subcommand_runs_smoke_suite(self):
        with mock.patch("main.run_smoke_tests", return_value=True):
            self.assertEqual(0, vave_main.main(["smoke"]))

    def test_console_script_target_is_callable(self):
        from main import main
        self.assertTrue(callable(main))


@mock.patch.dict(os.environ, {"VAVE_ALLOW_MULTI": "0"})
@mock.patch("assistant.crash_report.install")
class StartupTests(unittest.TestCase):
    def test_direct_and_cli_dashboard_launches_share_the_gui_lock(self, _install):
        import vave_gui
        from assistant import instance_guard
        from assistant.reliability.instance import InstanceLock

        blocked = instance_guard.Lease("gui", acquired=False, holder_pid=42)
        with (mock.patch.object(sys, "argv", ["vave_gui.py"]),
              mock.patch.object(InstanceLock, "acquire", return_value=True),
              mock.patch.object(instance_guard, "acquire", return_value=blocked) as acquire,
              mock.patch("assistant.bootstrap.warm_start") as warm_start):
            self.assertEqual(1, vave_gui.main())
            self.assertEqual(1, vave_main.main(["--gui"]))
            self.assertEqual([mock.call("gui"), mock.call("gui")], acquire.call_args_list)
            warm_start.assert_not_called()

    def test_direct_and_cli_server_launches_share_the_server_lock(self, _install):
        from assistant import instance_guard
        from assistant.api import app
        from assistant.reliability.instance import InstanceLock

        blocked = instance_guard.Lease("server", acquired=False, holder_pid=42)
        with (mock.patch.object(InstanceLock, "acquire", return_value=True),
              mock.patch.object(instance_guard, "acquire", return_value=blocked) as acquire,
              mock.patch.object(vave_main, "_port_in_use", return_value=False),
              mock.patch.object(app, "_port_available") as port_available):
            self.assertEqual(1, app.main([]))
            self.assertEqual(1, vave_main.main(["--server"]))
            self.assertEqual([mock.call("server"), mock.call("server")], acquire.call_args_list)
            port_available.assert_not_called()

    def test_one_shot_commands_dont_take_the_voice_lock(self, _install):
        with (mock.patch("assistant.instance_guard.acquire") as acquire,
              mock.patch("assistant.bootstrap.bootstrap_safety"),
              mock.patch("assistant.approvals.format_pending", return_value="None waiting"),
              mock.patch("assistant.approvals.entries", return_value=[]),
              mock.patch("assistant.confirm.set_interactive"),
              mock.patch("assistant.confirm.set_instruction"),
              mock.patch.object(vave_main, "AssistantController") as controller):
            self.assertEqual(0, vave_main.main(["--approvals"]))
            self.assertEqual(0, vave_main.main(["--text", "", "--no-speech"]))
            self.assertEqual(0, vave_main.main(["--once"]))
            acquire.assert_not_called()
            controller.return_value.handle_text_command.assert_called_once_with("")
            controller.return_value.run_once.assert_called_once_with()
            controller.return_value.run_forever.assert_not_called()

    def test_zero_signal_probe_is_never_used_on_windows(self, _install):
        from assistant import instance_guard

        with (mock.patch.dict(sys.modules, {"psutil": None}),
              mock.patch.object(instance_guard.os, "name", "nt"),
              mock.patch.object(instance_guard.os, "kill") as kill):
            self.assertTrue(instance_guard._alive(42))
            kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()
