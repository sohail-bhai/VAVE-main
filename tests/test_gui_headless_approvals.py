"""The headless approval queue reaches the dashboard, and answers honestly.

A scheduled run or `--text` stops on a destructive step and stores the
question. Before this, the desktop app counted only its own in-session
approval, so the one queue that needs a person showed zero waiting actions.
"""
import importlib.util
import time
import unittest
from unittest import mock

from tests.support import TejasTestCase

HAS_TKINTER = importlib.util.find_spec("tkinter") is not None

if HAS_TKINTER:
    import customtkinter as ctk

    from gui.pages.settings_page import SettingsPage
    from gui.store import store


class HeadlessApprovalTests(TejasTestCase):
    def test_waiting_count_covers_both_queues(self):
        from gui.pages import settings_page
        waiting = [{"id": "a147bc"}, {"id": "d4d9f1"}]
        with mock.patch("assistant.approvals.entries", return_value=waiting):
            self.assertEqual(3, settings_page.actions_waiting(1))
            self.assertEqual(2, settings_page.actions_waiting(0))

    def test_an_unreadable_store_reads_as_nothing_waiting(self):
        # A locked or half-written JSON file must not break the Security page.
        from gui.pages import settings_page
        with mock.patch("assistant.approvals.entries",
                        side_effect=OSError("file is locked")):
            self.assertEqual([], settings_page.headless_waiting())
            self.assertEqual(0, settings_page.actions_waiting(0))

    def test_approve_once_reruns_the_stored_request(self):
        from gui.pages import settings_page
        entry = {"id": "abc123", "action": "Delete the build folder",
                 "instruction": "delete the build folder"}
        ran = []
        with mock.patch("assistant.approvals.approve",
                        return_value=entry) as approve:
            ok, message = settings_page.approve_waiting(
                "abc123", "once", on_command=ran.append)
        approve.assert_called_once_with("abc123", "once")
        self.assertTrue(ok)
        self.assertEqual(["delete the build folder"], ran)
        self.assertIn("re-running", message)

    def test_allow_tool_does_not_rerun_and_names_the_tool(self):
        from gui.pages import settings_page
        entry = {"id": "t1", "action": "Delete the build folder",
                 "tool": "run_terminal_command"}
        ran = []
        with mock.patch("assistant.approvals.approve", return_value=entry):
            ok, message = settings_page.approve_waiting(
                "t1", "tool", on_command=ran.append)
        self.assertTrue(ok)
        self.assertEqual([], ran)
        self.assertIn("run_terminal_command", message)
        self.assertIn("next hour", message)

    def test_an_approval_with_no_stored_request_says_so(self):
        # Claiming "re-running" when nothing was stored would be a lie the
        # user only discovers later.
        from gui.pages import settings_page
        entry = {"id": "n1", "action": "Format the drive", "instruction": ""}
        ran = []
        with mock.patch("assistant.approvals.approve", return_value=entry):
            ok, message = settings_page.approve_waiting(
                "n1", "once", on_command=ran.append)
        self.assertTrue(ok)
        self.assertEqual([], ran)
        self.assertIn("started again", message)

    def test_an_expired_approval_is_reported_not_claimed(self):
        from gui.pages import settings_page
        with mock.patch("assistant.approvals.approve", return_value=None):
            ok, message = settings_page.approve_waiting("gone")
        self.assertFalse(ok)
        self.assertIn("already answered", message)

    def test_deny_names_what_was_denied(self):
        from gui.pages import settings_page
        entry = {"id": "d1", "action": "Format the drive"}
        with mock.patch("assistant.approvals.deny", return_value=entry):
            ok, message = settings_page.deny_waiting("d1")
        self.assertTrue(ok)
        self.assertIn("Format the drive", message)

    def test_broker_round_trip_through_the_page_helpers(self):
        # Real store, real grant: recorded, visible, approved, consumed once.
        from assistant import approvals
        from gui.pages import settings_page

        entry = approvals.record(
            "Delete the build folder", origin="cli",
            instruction="delete the build folder",
            tool="run_terminal_command", tier="destructive")
        try:
            ids = [row["id"] for row in settings_page.headless_waiting()]
            self.assertIn(entry["id"], ids)

            ok, _message = settings_page.approve_waiting(entry["id"], "once")
            self.assertTrue(ok)
            self.assertNotIn(
                entry["id"],
                [row["id"] for row in approvals.entries()])
            self.assertTrue(approvals.consume_grant(
                "Delete the build folder", "run_terminal_command"))
            # One exact action: the grant is used up by that call.
            self.assertFalse(approvals.consume_grant(
                "Delete the build folder", "run_terminal_command"))
        finally:
            approvals.deny(entry["id"])


@unittest.skipUnless(HAS_TKINTER, "tkinter is not installed on this machine")
class WaitingCardTests(unittest.TestCase):
    """The card exists in the real Security section, not only in helpers."""

    @staticmethod
    def _texts(widget):
        found = []
        for child in widget.winfo_children():
            try:
                text = str(child.cget("text"))
            except Exception:
                text = ""
            if text:
                found.append(text)
            found.extend(WaitingCardTests._texts(child))
        return found

    def test_security_section_shows_a_waiting_question_and_its_buttons(self):
        entry = {"id": "a1b2c3", "action": "Delete the build folder",
                 "instruction": "delete the build folder",
                 "tool": "run_terminal_command", "tier": "destructive",
                 "created": time.time()}
        ctk.set_appearance_mode("dark")
        root = ctk.CTk()
        self.addCleanup(root.destroy)
        root.withdraw()
        with mock.patch("assistant.approvals.entries", return_value=[entry]), \
                mock.patch.object(store, "refresh_devices",
                                  lambda *a, **k: None):
            page = SettingsPage(root)
            page.pack(fill="both", expand=True)
            page._switch_section("Security")
            root.update_idletasks()
            texts = self._texts(page)

        self.assertIn("Waiting for your answer", texts)
        self.assertIn("Delete the build folder", texts)
        self.assertIn("Approve & run", texts)
        self.assertIn("Allow 1 hour", texts)
        self.assertIn("Deny", texts)

    def test_a_long_action_is_shown_in_full(self):
        # Approving a truncated prefix of a destructive command is approving
        # something nobody read.
        long_action = "run_terminal_command with " + "x" * 300
        entry = {"id": "long1", "action": long_action,
                 "instruction": "", "created": time.time()}
        ctk.set_appearance_mode("dark")
        root = ctk.CTk()
        self.addCleanup(root.destroy)
        root.withdraw()
        with mock.patch("assistant.approvals.entries", return_value=[entry]), \
                mock.patch.object(store, "refresh_devices",
                                  lambda *a, **k: None):
            page = SettingsPage(root)
            page.pack(fill="both", expand=True)
            page._switch_section("Security")
            root.update_idletasks()
            texts = self._texts(page)

        self.assertIn(long_action, texts)

    def test_an_unreadable_store_is_shown_as_a_problem(self):
        ctk.set_appearance_mode("dark")
        root = ctk.CTk()
        self.addCleanup(root.destroy)
        root.withdraw()
        with mock.patch("assistant.approvals.entries", return_value=[]), \
                mock.patch("assistant.approvals.load_error",
                           return_value="pending_approvals.json could not be "
                                        "read: bad json"), \
                mock.patch.object(store, "refresh_devices",
                                  lambda *a, **k: None):
            page = SettingsPage(root)
            page.pack(fill="both", expand=True)
            page._switch_section("Security")
            root.update_idletasks()
            texts = self._texts(page)

        self.assertIn("Waiting for your answer", texts)
        self.assertTrue(any("could not be read" in text for text in texts))

    def test_nothing_waiting_draws_no_card(self):
        ctk.set_appearance_mode("dark")
        root = ctk.CTk()
        self.addCleanup(root.destroy)
        root.withdraw()
        with mock.patch("assistant.approvals.entries", return_value=[]), \
                mock.patch.object(store, "refresh_devices",
                                  lambda *a, **k: None):
            page = SettingsPage(root)
            page.pack(fill="both", expand=True)
            page._switch_section("Security")
            root.update_idletasks()
            texts = self._texts(page)

        self.assertNotIn("Waiting for your answer", texts)


if __name__ == "__main__":
    unittest.main()
