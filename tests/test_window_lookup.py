"""The initial window lookup trusts apps, not titles.

A window's title is the easiest thing on the desktop to fake: a test app can
call its window "notepad", and a browser tab's title is whatever page is
open. The lookup must verify the app behind a name before pinning its
window, and when two windows plausibly match it must ask which one to use
rather than send input to a guess.
"""
import sys
import unittest
from unittest import mock


class Window:
    """The shape _find_window and focus_window read from a window."""

    def __init__(self, name, cls, proc, pid=4242, handle=7777):
        self.Name = name
        self.ClassName = cls
        self.ProcessId = pid
        self.NativeWindowHandle = handle
        self._proc = proc

    def GetWindowPattern(self):
        return None

    def SetActive(self):
        return None

    def SetTopmost(self, value):
        return None


class LookupCase(unittest.TestCase):
    def lookup(self, wanted, windows):
        from assistant import system_tasks

        auto = mock.MagicMock()
        root = mock.MagicMock()
        root.GetChildren.return_value = windows
        auto.GetRootControl.return_value = root
        for window in windows:
            window.ControlType = auto.ControlType.WindowControl
        with mock.patch.dict(sys.modules, {"uiautomation": auto}), \
             mock.patch("assistant.system_tasks._ensure_com"), \
             mock.patch("assistant.tasks_windows._process_name",
                        side_effect=lambda w: w._proc):
            return system_tasks._find_window(wanted)


class IdentityTests(LookupCase):
    """A matching title in the wrong app cannot win the lookup."""

    def test_a_matching_title_in_an_unrelated_app_cannot_win(self):
        # The incident this pins: a probe window that happened to be called
        # "notepad" won the lookup for the real Notepad's name.
        impostor = Window("notepad", "VaveGateFixture", "python.exe")
        self.assertIsNone(self.lookup("notepad", [impostor]))

    def test_the_real_app_wins_over_an_impostor_with_the_exact_title(self):
        impostor = Window("notepad", "VaveGateFixture", "python.exe")
        real = Window("notes - Notepad", "Notepad", "notepad.exe")
        self.assertIs(self.lookup("notepad", [impostor, real]), real)
        self.assertIs(self.lookup("notepad", [real, impostor]), real)

    def test_a_browser_tab_cannot_win_an_app_name(self):
        tab = Window("Netflix - Google Chrome", "Chrome_WidgetWin_1",
                     "chrome.exe")
        self.assertIsNone(self.lookup("netflix", [tab]))

    def test_a_browser_tab_cannot_win_even_from_the_right_browser(self):
        # The web app's own window is trusted (its title is anchored to the
        # app); a tab about Netflix is a page title and is not.
        web_app = Window("Netflix", "Chrome_WidgetWin_1", "msedge.exe")
        wiki = Window("Netflix Prices - Wikipedia - Microsoft Edge",
                      "Chrome_WidgetWin_1", "msedge.exe")
        self.assertIs(self.lookup("netflix", [wiki, web_app]), web_app)
        self.assertIsNone(self.lookup("netflix", [wiki]))

    def test_the_store_app_window_is_found(self):
        store_app = Window("Netflix", "ApplicationFrameWindow", "Netflix.exe")
        self.assertIs(self.lookup("netflix", [store_app]), store_app)

    def test_a_browser_tab_cannot_win_an_unknown_app_name(self):
        tab = Window("LeetCodeTracker - Google Chrome", "Chrome_WidgetWin_1",
                     "chrome.exe")
        real = Window("LeetCodeTracker", "LeetCodeTrackerWnd",
                      "leetcodetracker.exe")
        self.assertIs(self.lookup("leetcodetracker", [tab, real]), real)
        self.assertIsNone(self.lookup("leetcodetracker", [tab]))

    def test_an_exact_name_beats_a_loose_one(self):
        exact = Window("notepad", "Notepad", "notepad.exe")
        loose = Window("notes - Notepad", "Notepad", "notepad.exe")
        self.assertIs(self.lookup("notepad", [loose, exact]), exact)

    def test_a_window_that_cannot_be_verified_is_kept(self):
        # Identity can clear a title, never invent one: when the process
        # will not resolve, the title stands as it always did.
        unverified = Window("notes - Notepad", "Notepad", "")
        self.assertIs(self.lookup("notepad", [unverified]), unverified)


class AmbiguityTests(LookupCase):
    """Two plausible matches are a question, not a guess."""

    def test_two_plausible_matches_ask_which_window(self):
        from assistant.tasks_windows import AmbiguousWindow

        first = Window("notes - Notepad", "Notepad", "notepad.exe")
        second = Window("todo - Notepad", "Notepad", "notepad.exe")
        with self.assertRaises(AmbiguousWindow) as caught:
            self.lookup("notepad", [first, second])
        message = str(caught.exception)
        self.assertIn("'notes - Notepad'", message)
        self.assertIn("'todo - Notepad'", message)
        self.assertIn("Which window", message)

    def test_two_windows_with_the_same_title_ask_too(self):
        from assistant.tasks_windows import AmbiguousWindow

        first = Window("Untitled - Notepad", "Notepad", "notepad.exe")
        second = Window("Untitled - Notepad", "Notepad", "notepad.exe")
        with self.assertRaises(AmbiguousWindow):
            self.lookup("notepad", [first, second])

    def test_focus_window_asks_instead_of_picking(self):
        # The ask reaches the user through the words focus_window returns.
        from assistant import system_tasks

        first = Window("notes - Notepad", "Notepad", "notepad.exe")
        second = Window("todo - Notepad", "Notepad", "notepad.exe")
        auto = mock.MagicMock()
        root = mock.MagicMock()
        root.GetChildren.return_value = [first, second]
        auto.GetRootControl.return_value = root
        for window in (first, second):
            window.ControlType = auto.ControlType.WindowControl
        with mock.patch.dict(sys.modules, {"uiautomation": auto}), \
             mock.patch("assistant.system_tasks._ensure_com"), \
             mock.patch("assistant.tasks_windows._process_name",
                        side_effect=lambda w: w._proc):
            answer = system_tasks.focus_window("notepad")
        self.assertIn("Which window", answer)
        self.assertNotIn("Focused", answer)

    def test_one_match_still_focuses(self):
        from assistant import system_tasks

        only = Window("notes - Notepad", "Notepad", "notepad.exe")
        auto = mock.MagicMock()
        root = mock.MagicMock()
        root.GetChildren.return_value = [only]
        auto.GetRootControl.return_value = root
        only.ControlType = auto.ControlType.WindowControl
        with mock.patch.dict(sys.modules, {"uiautomation": auto}), \
             mock.patch("assistant.system_tasks._ensure_com"), \
             mock.patch("assistant.tasks_windows._process_name",
                        side_effect=lambda w: w._proc), \
             mock.patch("assistant.system_tasks.activate_window"), \
             mock.patch("assistant.tasks_windows.record_activation"), \
             mock.patch("time.sleep"):
            answer = system_tasks.focus_window("notepad")
        self.assertIn("notes - Notepad", answer)

class WindowProbeTests(unittest.TestCase):
    """A window that will not answer is skipped, never waited on forever.

    UIA asks the window's own process for its provider; a wedged window never
    answers, and a lookup that waits on it hangs a voice command or the
    release gate with it. The probe gives up instead.
    """

    def test_a_wedged_window_yields_no_control_within_the_timeout(self):
        import time
        import uiautomation as auto
        from assistant import desktop_execution

        def wedged(handle):
            time.sleep(10)

        started = time.monotonic()
        with mock.patch.object(auto, "ControlFromHandle", wedged):
            control = desktop_execution.probe_control(1, timeout=0.2)
        self.assertIsNone(control)
        self.assertLess(time.monotonic() - started, 3.0)

    def test_an_answering_window_is_returned(self):
        import uiautomation as auto
        from assistant import desktop_execution

        class Fake:
            ProcessId = 7

        with mock.patch.object(auto, "ControlFromHandle", lambda handle: Fake()):
            self.assertIsInstance(desktop_execution.probe_control(1, timeout=1.0), Fake)
