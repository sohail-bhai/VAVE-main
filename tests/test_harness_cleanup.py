"""The test harness must close what it opens - by the right process name.

Windows 11's Calculator runs as CalculatorApp.exe; the atexit hook matched
only Calculator.exe, so the calculator every full suite run launched piled
up on the desktop. These tests pin the matching logic without touching any
real process.
"""

import os
import sys
import unittest
from unittest import mock

import tests


class _FakeProcess:
    def __init__(self, name, create_time):
        self.info = {"name": name, "create_time": create_time}
        self.terminated = False

    def terminate(self):
        self.terminated = True


class CleanupHookTests(unittest.TestCase):
    def _run_hook(self, processes):
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = processes
        fake_psutil.NoSuchProcess = Exception
        fake_psutil.AccessDenied = Exception
        with mock.patch.dict(sys.modules, {"psutil": fake_psutil}), \
                mock.patch.dict(os.environ, {}):
            tests._close_apps_opened_by_the_run()

    def test_windows_eleven_calculator_is_closed(self):
        ours = _FakeProcess("CalculatorApp.exe", tests._RUN_STARTED + 5)
        self._run_hook([ours])
        self.assertTrue(ours.terminated)

    def test_windows_ten_calculator_is_still_closed(self):
        ours = _FakeProcess("Calculator.exe", tests._RUN_STARTED + 5)
        self._run_hook([ours])
        self.assertTrue(ours.terminated)

    def test_notepad_is_closed(self):
        ours = _FakeProcess("Notepad.exe", tests._RUN_STARTED + 5)
        self._run_hook([ours])
        self.assertTrue(ours.terminated)

    def test_a_window_opened_before_the_run_is_never_touched(self):
        theirs = _FakeProcess("CalculatorApp.exe", tests._RUN_STARTED - 60)
        self._run_hook([theirs])
        self.assertFalse(theirs.terminated)

    def test_unrelated_processes_are_never_touched(self):
        browser = _FakeProcess("chrome.exe", tests._RUN_STARTED + 5)
        writer = _FakeProcess("Notepad++.exe", tests._RUN_STARTED + 5)
        self._run_hook([browser, writer])
        self.assertFalse(browser.terminated)
        self.assertFalse(writer.terminated)


if __name__ == "__main__":
    unittest.main()
