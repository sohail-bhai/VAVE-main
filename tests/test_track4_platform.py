"""Tests for Track 4: Linux/macOS parity for system tasks.

Everything runs mocked: get_os() is faked per test, helper binaries are
faked, and no window is ever touched. Nothing here depends on the machine
running the suite.
"""

import unittest
from unittest import mock


class PlatformHelperTests(unittest.TestCase):
    def setUp(self):
        from assistant import system_tasks
        system_tasks._TOOL_CACHE.clear()
        self.addCleanup(system_tasks._TOOL_CACHE.clear)

    def test_have_tool_caches_lookups(self):
        from assistant import system_tasks
        with mock.patch("shutil.which", return_value="/usr/bin/x") as mock_which:
            self.assertTrue(system_tasks._have_tool("wmctrl"))
            self.assertTrue(system_tasks._have_tool("wmctrl"))
        mock_which.assert_called_once_with("wmctrl")

    def test_run_capture_never_raises(self):
        from assistant import system_tasks
        with mock.patch("subprocess.run", side_effect=FileNotFoundError()):
            self.assertEqual((127, ""), system_tasks._run_capture(["nope"]))
        with mock.patch("subprocess.run", side_effect=TimeoutError()):
            self.assertEqual((1, ""), system_tasks._run_capture(["slow"]))

    def test_applescript_quoting_escapes(self):
        from assistant import system_tasks
        self.assertEqual('say \\"hi\\" \\\\ done',
                         system_tasks._as_quote('say "hi" \\ done'))


class ListWindowsTests(unittest.TestCase):
    def setUp(self):
        from assistant import system_tasks
        system_tasks._TOOL_CACHE.clear()
        self.addCleanup(system_tasks._TOOL_CACHE.clear)

    def test_macos_lists_applescript_windows(self):
        from assistant import system_tasks
        names = "Safari, Terminal, Calendar"
        with mock.patch("assistant.system_tasks.get_os", return_value="darwin"), \
             mock.patch("assistant.system_tasks._osascript",
                        side_effect=[(0, names), (0, "Terminal")]):
            result = system_tasks.list_windows()
        self.assertIn("- 'Safari'", result)
        self.assertIn("- 'Terminal'  <- currently in focus", result)

    def test_macos_reports_permission_problem(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="darwin"), \
             mock.patch("assistant.system_tasks._osascript",
                        return_value=(1, "")):
            result = system_tasks.list_windows()
        self.assertIn("Accessibility", result)

    def test_linux_parses_wmctrl(self):
        from assistant import system_tasks
        out = ("0x01 0 host One App\n"
               "0x02 1 host Two App\n")
        with mock.patch("assistant.system_tasks.get_os", return_value="linux"), \
             mock.patch("assistant.system_tasks._have_tool",
                        side_effect=lambda name: name == "wmctrl"), \
             mock.patch("assistant.system_tasks._run_capture",
                        return_value=(0, out)):
            result = system_tasks.list_windows()
        self.assertIn("- 'One App'", result)
        self.assertIn("- 'Two App'", result)

    def test_linux_without_tools_explains_itself(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="linux"), \
             mock.patch("assistant.system_tasks._have_tool",
                        return_value=False):
            result = system_tasks.list_windows()
        self.assertIn("wmctrl", result)


class FocusCloseTests(unittest.TestCase):
    def test_macos_focus_escapes_title(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="darwin"), \
             mock.patch("assistant.system_tasks._osascript",
                        return_value=(0, "")) as mock_osa:
            result = system_tasks.focus_window('Say "hi"')
        self.assertIn("Focused", result)
        first_script = mock_osa.call_args_list[0][0][0]
        self.assertIn('\\"hi\\"', first_script)

    def test_linux_focus_prefers_wmctrl(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="linux"), \
             mock.patch("assistant.system_tasks._have_tool",
                        side_effect=lambda name: True), \
             mock.patch("assistant.system_tasks._run_capture",
                        return_value=(0, "")) as mock_run:
            result = system_tasks.focus_window("Terminal")
        self.assertIn("Terminal", result)
        self.assertEqual(["wmctrl", "-a", "Terminal"],
                         mock_run.call_args[0][0])

    def test_linux_close_uses_windowclose(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="linux"), \
             mock.patch("assistant.system_tasks._have_tool",
                        side_effect=lambda name: name == "xdotool"), \
             mock.patch("assistant.system_tasks._run_capture",
                        return_value=(0, "")) as mock_run:
            result = system_tasks.close_window("Terminal")
        self.assertIn("Closed", result)
        args = mock_run.call_args[0][0]
        self.assertIn("windowclose", args)

    def test_macos_close_missing_window_reports(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="darwin"), \
             mock.patch("assistant.system_tasks._osascript",
                        return_value=(1, "")):
            result = system_tasks.close_window("Nope")
        self.assertIn("No open window matches", result)


class OpenAppAliasesTests(unittest.TestCase):
    def test_macos_safari_launches(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="darwin"), \
             mock.patch("assistant.system_tasks.speak"), \
             mock.patch("os.system") as mock_os:
            result = system_tasks.open_app("safari")
        mock_os.assert_called_once_with("open -a Safari")
        self.assertIn("Successfully opened", result)

    def test_linux_firefox_launches(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="linux"), \
             mock.patch("assistant.system_tasks.speak"), \
             mock.patch("subprocess.Popen") as mock_popen:
            result = system_tasks.open_app("firefox")
        mock_popen.assert_called_once_with(["firefox"])
        self.assertIn("Successfully opened", result)


class NotifyTests(unittest.TestCase):
    def test_macos_notification_command(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="darwin"), \
             mock.patch("assistant.system_tasks._osascript",
                        return_value=(0, "")) as mock_osa:
            result = system_tasks.notify_user("Hi", "there")
        self.assertIn("Showed notification", result)
        self.assertIn("display notification", mock_osa.call_args[0][0])

    def test_linux_notification_command(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="linux"), \
             mock.patch("assistant.system_tasks._have_tool",
                        return_value=True), \
             mock.patch("assistant.system_tasks._run_capture",
                        return_value=(0, "")) as mock_run:
            result = system_tasks.notify_user("Hi", "there")
        self.assertIn("Showed notification", result)
        self.assertEqual(["notify-send", "Hi", "there"],
                         mock_run.call_args[0][0])

    def test_linux_without_notify_send_explains(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="linux"), \
             mock.patch("assistant.system_tasks._have_tool",
                        return_value=False):
            result = system_tasks.notify_user("Hi", "there")
        self.assertIn("libnotify", result)

    def test_windows_toast_success_and_fallback(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="windows"), \
             mock.patch("assistant.system_tasks._notify_windows",
                        return_value=True):
            self.assertIn("Showed notification",
                          system_tasks.notify_user("Hi", "there"))
        with mock.patch("assistant.system_tasks.get_os", return_value="windows"), \
             mock.patch("assistant.system_tasks._notify_windows",
                        return_value=False):
            self.assertIn("logged instead",
                          system_tasks.notify_user("Hi", "there"))

class ActionToastTests(unittest.TestCase):
    """A toast button opens a vave:// link, so the click answers a question."""

    def test_the_action_pairs_are_encoded_for_the_toast_script(self):
        from assistant import system_tasks
        pairs = system_tasks._action_pairs([
            ("Approve", "vave://approval/approve/3f9a1c"),
            ("Deny", "vave://approval/deny/3f9a1c"),
        ])
        self.assertEqual(
            "Approve|vave://approval/approve/3f9a1c;"
            "Deny|vave://approval/deny/3f9a1c", pairs)

    def test_a_label_cannot_change_the_shape_of_the_message(self):
        from assistant import system_tasks
        pairs = system_tasks._action_pairs([("Ye;s|now", "vave://x|y;rm")])
        self.assertEqual("Ye s now|vave://x y rm", pairs)
        self.assertEqual("", system_tasks._action_pairs([("", "vave://x")]))

    def test_the_toast_script_carries_protocol_buttons(self):
        from assistant import system_tasks
        script = system_tasks._WINDOWS_TOAST_ACTIONS_PS1
        self.assertIn('activationType=`"protocol`"', script)
        self.assertIn("<actions>$buttons</actions>", script)
        self.assertIn("CreateToastNotifier(\"VAVE\")", script)

    def test_action_toasts_are_windows_only(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os", return_value="linux"):
            self.assertFalse(system_tasks.notify_actions(
                "Hi", "there", [("Approve", "vave://approval/approve/1")]))

    def test_the_toast_script_is_written_and_run(self):
        from assistant import system_tasks
        with mock.patch("assistant.system_tasks.get_os",
                        return_value="windows"), \
                mock.patch("subprocess.run",
                           return_value=mock.Mock(returncode=0)) as run:
            shown = system_tasks.notify_actions(
                "Hi", "there", [("Approve", "vave://approval/approve/1")])
        self.assertTrue(shown)
        argv = run.call_args[0][0]
        self.assertIn("-Actions", argv)
        self.assertIn("Approve|vave://approval/approve/1", argv)

class UriActionTests(unittest.TestCase):
    """The link names one approval and one answer, and nothing else."""

    def test_an_action_link_round_trips(self):
        from assistant import uri_actions
        # The id and the nonce are written exactly as given: the lookup that
        # finds the entry is case-insensitive, but a nonce is compared byte
        # for byte later. (This used to expect the link lowercased both.)
        self.assertEqual("vave://approval/approve/3f9A1C/9F2C41AA06B7",
                         uri_actions.build_uri("approve", "3f9A1C",
                                               "9F2C41AA06B7"))
        self.assertEqual(("approve", "3f9A1C", "9F2C41AA06B7"),
                         uri_actions.parse_uri(
                             "vave://approval/approve/3f9A1C/9F2C41AA06B7"))
        self.assertEqual(("deny", "3f9a1c", ""),
                         uri_actions.parse_uri("VAVE://approval/deny/3f9a1c"))

    def test_anything_else_in_the_link_is_refused(self):
        from assistant import uri_actions
        for uri in ("vave://approval/approve/../../etc",
                    "vave://approval/run/3f9a1c",
                    "vave://approval/approve/3f9a1c/n0nce/more",
                    "vave://approval/approve/3f9a1c/not a nonce",
                    "vave://approval/approve/",
                    "https://evil.example/approve/3f9a1c",
                    "",
                    None):
            with self.subTest(uri=uri):
                self.assertIsNone(uri_actions.parse_uri(uri))

    def test_an_answer_is_approve_or_deny(self):
        from assistant import uri_actions
        with self.assertRaises(ValueError):
            uri_actions.build_uri("run", "3f9a1c")
        with self.assertRaises(ValueError):
            uri_actions.build_uri("approve", "not an id")
        with self.assertRaises(ValueError):
            uri_actions.build_uri("approve", "3f9a1c", "not a nonce")

    def test_the_toast_script_registers_the_types_it_builds(self):
        # Every WinRT type is resolved by name and assembly before it is
        # used. Without that line, New-Object Windows.Data.Xml.Dom.XmlDocument
        # is a TypeNotFound and - ErrorActionPreference being Stop - the
        # actionable toast silently degrades to the plain one. That is how the
        # Approve/Deny buttons went missing once already.
        from assistant import system_tasks
        script = system_tasks._WINDOWS_TOAST_ACTIONS_PS1
        registration = ("[Windows.Data.Xml.Dom.XmlDocument, "
                        "Windows.Data.Xml.Dom.XmlDocument, "
                        "ContentType = WindowsRuntime]")
        self.assertIn(registration, script)
        self.assertLess(script.index(registration),
                        script.index("$doc = New-Object Windows.Data.Xml.Dom.XmlDocument"))
        self.assertIn("[Windows.UI.Notifications.ToastNotification, "
                      "Windows.UI.Notifications, ContentType = WindowsRuntime]",
                      script)

    def test_registering_the_protocol_is_windows_only(self):
        from assistant import uri_actions
        with mock.patch.object(uri_actions.sys, "platform", "linux"):
            self.assertFalse(uri_actions.ensure_registered())


class UriCaseTests(unittest.TestCase):
    """The id and the nonce are case-sensitive; the words around them are not."""

    def test_the_id_and_nonce_keep_their_case(self):
        # The nonce is compared with hmac.compare_digest against the value
        # the entry stores, so the link must carry it byte for byte. The
        # parser used to lowercase the whole URI: a mixed-case nonce quietly
        # stopped matching and the link stopped answering its question.
        from assistant import uri_actions

        nonce = "NnZz" * 8
        uri = uri_actions.build_uri("approve", "AbC123", nonce=nonce)
        self.assertEqual(("approve", "AbC123", nonce),
                         uri_actions.parse_uri(uri))
        self.assertEqual(("deny", "AbC123", ""),
                         uri_actions.parse_uri(
                             uri_actions.build_uri("deny", "AbC123")))
        self.assertEqual(("deny", "AbC123", ""),
                         uri_actions.parse_uri("VAVE://Approval/DENY/AbC123"))


class UriValidationTests(unittest.TestCase):
    """The parts of the link machinery that say no - and the launcher line.

    The coverage gate caught uri_actions slipping under its floor after the
    case fix; these pin the refusals that were going untested, which is what
    the floor is for.
"""

    def test_an_answer_must_be_approve_or_deny(self):
        from assistant import uri_actions

        for kind in ("maybe", "", None, "APPROVE ME"):
            with self.subTest(kind=kind):
                with self.assertRaises(ValueError):
                    uri_actions.build_uri(kind, "3f9a1c")

    def test_an_id_that_is_not_an_id_is_refused(self):
        from assistant import uri_actions

        for bad in ("", None, "has space", "a/b", "exclaim!"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    uri_actions.build_uri("approve", bad)

    def test_a_nonce_that_is_not_a_nonce_is_refused(self):
        from assistant import uri_actions

        with self.assertRaises(ValueError):
            uri_actions.build_uri("approve", "3f9a1c", "x" * 65)
        with self.assertRaises(ValueError):
            uri_actions.build_uri("approve", "3f9a1c", "not a nonce")
        # Short alphanumerics with the two extra punctuation marks are fine.
        self.assertIn("Ab-1_2", uri_actions.build_uri("deny", "3f9a1c", "Ab-1_2"))

    def test_the_parser_refuses_everything_that_is_not_one_answer(self):
        from assistant import uri_actions

        refused = (
            "https://approval/approve/3f9a1c",       # not our scheme
            "vave://approval/approve",               # no id
            "vave://approval/approve/3f9a1c/x/y",    # one part too many
            "vave://other/approve/3f9a1c",           # not an approval
            "vave://approval/maybe/3f9a1c",          # not an answer kind
            "vave://approval/approve/not valid",     # id with a space
            "vave://approval/approve/3f9a1c/" + "x" * 65,  # nonce too long
            "",                                      # nothing at all
        )
        for uri in refused:
            with self.subTest(uri=uri):
                self.assertIsNone(uri_actions.parse_uri(uri))

    def test_the_launcher_line_names_the_entry_point(self):
        from assistant import uri_actions

        line = uri_actions._launcher()
        self.assertIn("main.py", line)
        self.assertIn("--toast-action", line)
        self.assertIn('"%1"', line)
        # The frozen build is its own executable and needs no interpreter.
        import sys
        with mock.patch.object(sys, "frozen", True, create=True):
            frozen = uri_actions._launcher()
        self.assertIn("--toast-action", frozen)
        self.assertNotIn("main.py", frozen)

    def test_registration_failure_is_reported_not_raised(self):
        # Best effort: without the protocol the buttons do nothing, which is
        # a worse notification rather than a broken run.
        import sys
        import types
        from assistant import uri_actions

        broken = types.ModuleType("winreg")
        broken.HKEY_CURRENT_USER = object()
        def boom(*a, **k):
            raise OSError("registry says no")
        broken.CreateKey = boom
        broken.REG_SZ = 1
        with mock.patch.dict(sys.modules, {"winreg": broken}):
            self.assertIs(False, uri_actions.ensure_registered())

        good = types.ModuleType("winreg")
        good.HKEY_CURRENT_USER = object()
        good.CreateKey = mock.MagicMock()
        good.SetValueEx = mock.MagicMock()
        good.REG_SZ = 1
        with mock.patch.dict(sys.modules, {"winreg": good}):
            self.assertIs(True, uri_actions.ensure_registered())
        self.assertTrue(good.SetValueEx.called)


if __name__ == "__main__":
    unittest.main()
