"""A real-window test must not fight another suite for the desktop."""

import os
import unittest
from pathlib import Path
from unittest import mock

from tests import desktop_quiet
from tests.support import VaveTestCase


class DesktopQuietTests(VaveTestCase):
    def test_a_run_started_by_the_runner_treats_the_desktop_as_free(self):
        with mock.patch.dict(os.environ, {"VAVE_TEST_UNDER_RUNNER": "1"}):
            self.assertFalse(desktop_quiet.another_run_holds_the_desktop())

    def test_a_free_lock_means_the_desktop_is_free(self):
        lock = Path(self.temp_dir) / "run.lock"
        with mock.patch.dict(os.environ, {"VAVE_TEST_RUN_LOCK": str(lock)}):
            os.environ.pop("VAVE_TEST_UNDER_RUNNER", None)
            self.assertFalse(desktop_quiet.another_run_holds_the_desktop())

    def test_a_held_lock_means_another_run_has_the_desktop(self):
        from assistant.filelock import hold

        lock = Path(self.temp_dir) / "run.lock"
        with mock.patch.dict(os.environ, {"VAVE_TEST_RUN_LOCK": str(lock)}):
            os.environ.pop("VAVE_TEST_UNDER_RUNNER", None)
            with hold(lock, timeout=1):
                self.assertTrue(desktop_quiet.another_run_holds_the_desktop())

    def test_the_skip_names_the_reason(self):
        case = mock.Mock()
        with mock.patch.object(desktop_quiet, "another_run_holds_the_desktop",
                               return_value=True):
            desktop_quiet.require_free_desktop(case)

        case.skipTest.assert_called_once_with(desktop_quiet.REASON)

    def test_a_free_desktop_does_not_skip(self):
        case = mock.Mock()
        with mock.patch.object(desktop_quiet, "another_run_holds_the_desktop",
                               return_value=False):
            desktop_quiet.require_free_desktop(case)

        case.skipTest.assert_not_called()


if __name__ == "__main__":
    unittest.main()
