"""Tests for the crash-report path: hooks installed, dialogs never fatal."""
import sys
import threading
import unittest
from unittest import mock

from tests.support import TejasTestCase


class CrashReportTests(TejasTestCase):
    def test_install_sets_both_hooks(self):
        from assistant import crash_report
        original_sys = sys.excepthook
        original_thread = threading.excepthook
        try:
            crash_report.install()
            self.assertIs(sys.excepthook, crash_report._cli_excepthook)
            self.assertIs(threading.excepthook,
                          crash_report._thread_excepthook)
        finally:
            sys.excepthook = original_sys
            threading.excepthook = original_thread

    def test_cli_hook_logs_then_calls_default(self):
        from assistant import crash_report
        logged = []
        with mock.patch.object(crash_report.logger, "error",
                               side_effect=lambda *a, **k: logged.append(a)):
            with mock.patch("sys.__excepthook__") as default_hook:
                try:
                    raise ValueError("boom")
                except ValueError:
                    crash_report._cli_excepthook(*sys.exc_info())
        self.assertEqual(1, len(logged))
        default_hook.assert_called_once()

    def test_thread_hook_logs_without_raising(self):
        from assistant import crash_report
        logged = []
        with mock.patch.object(crash_report.logger, "error",
                               side_effect=lambda *a, **k: logged.append(a)):
            crash_report._thread_excepthook(mock.Mock(
                exc_type=RuntimeError, exc_value=RuntimeError("no model"),
                exc_traceback=None, thread=mock.Mock(name="worker")))
        self.assertEqual(1, len(logged))

    def test_report_includes_version_and_traceback(self):
        from assistant import crash_report
        try:
            raise KeyError("missing")
        except KeyError:
            report = crash_report.format_report(*sys.exc_info())
        self.assertIn("KeyError", report)
        self.assertIn("TEJAS", report)
        self.assertIn("Python", report)

    def test_callback_exception_logs_and_opens_dialog_safely(self):
        from assistant import crash_report
        opened = []
        raised = []

        def opener(report):
            opened.append(report)
            raise RuntimeError("dialog is broken too")

        crash_report.set_dialog_opener(opener)
        try:
            with mock.patch.object(crash_report.logger, "error",
                                   side_effect=lambda *a, **k:
                                   raised.append(a)):
                try:
                    raise TypeError("tk callback blew up")
                except TypeError:
                    crash_report.report_callback_exception(
                        TypeError, TypeError("tk callback blew up"),
                        None)
        finally:
            crash_report.set_dialog_opener(None)
        self.assertEqual(1, len(opened))
        # A failing dialog must itself be logged, never propagate.
        self.assertEqual(2, len(raised))


if __name__ == "__main__":
    unittest.main()
