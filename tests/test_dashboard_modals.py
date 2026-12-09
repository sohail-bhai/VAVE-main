"""Only one approval window at a time.

The same request could arrive from the event bus and again from the health
sweep; each arrival built another window, so a stack of white dialogs flashed
over the left of the screen.
"""
import unittest
from types import SimpleNamespace
from unittest import mock


class ApprovalWindowTests(unittest.TestCase):
    def test_a_repeat_request_does_not_build_a_second_window(self):
        from gui import app

        first = mock.Mock()
        first.winfo_exists.return_value = True
        dashboard = SimpleNamespace(_approval_modal=first)
        with mock.patch.object(app, "ApprovalModal") as modal:
            app.VaveDashboardApp._show_approval_modal(dashboard, {"req_id": "a"})

        modal.assert_not_called()
        self.assertIs(dashboard._approval_modal, first)

    def test_a_closed_window_is_replaced(self):
        from gui import app

        closed = mock.Mock()
        closed.winfo_exists.return_value = False
        dashboard = SimpleNamespace(_approval_modal=closed)
        with mock.patch.object(app, "ApprovalModal") as modal:
            app.VaveDashboardApp._show_approval_modal(dashboard, {"req_id": "b"})

        modal.assert_called_once_with(dashboard, {"req_id": "b"})
        self.assertIs(dashboard._approval_modal, modal.return_value)

    def test_the_first_request_builds_one_window(self):
        from gui import app

        dashboard = SimpleNamespace()
        with mock.patch.object(app, "ApprovalModal") as modal:
            app.VaveDashboardApp._show_approval_modal(dashboard, {"req_id": "c"})

        modal.assert_called_once_with(dashboard, {"req_id": "c"})


if __name__ == "__main__":
    unittest.main()
