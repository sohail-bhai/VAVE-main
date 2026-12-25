"""The headless approval queue reaches the dashboard, and answers honestly.

A scheduled run or `--text` stops on a destructive step and stores the
question. Before this, the desktop app counted only its own in-session
approval, so the one queue that needs a person showed zero waiting actions.
"""
import importlib.util
import time
import unittest
from unittest import mock

from tests.support import VaveTestCase

HAS_TKINTER = importlib.util.find_spec("tkinter") is not None

if HAS_TKINTER:
    import customtkinter as ctk

    from gui.pages.settings_page import SettingsPage
    from gui.store import store


class HeadlessApprovalTests(VaveTestCase):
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


@unittest.skipUnless(HAS_TKINTER, "tkinter is not installed on this machine")
class GuiConfirmQueueAndResyncTests(VaveTestCase):
    """GUI confirmation modal queueing, remote dismissal, and drop reconciliation."""

    @staticmethod
    def _build_harness(bus):
        from gui.app import VaveDashboardApp

        class _Harness(VaveDashboardApp):
            def __init__(self):
                ctk.CTk.__init__(self)
                self.withdraw()
                self._destroying = False
                self.event_bus = bus
                self._pending_confirms = set()
                self._approval_modal = None
                self._approval_queue = []
                self._last_dropped_events = getattr(bus, "dropped_events", 0)
                self._badge_ticks = 0
                self._poll_job = None
                self.presence = mock.MagicMock()
                self.sidebar = mock.MagicMock()
                self.controller = mock.MagicMock()
                self._screen_pointer = mock.MagicMock()
                self._closed_to_tray = False

            def destroy(self):
                self._destroying = True
                if getattr(self, "_poll_job", None) is not None:
                    try:
                        self.after_cancel(self._poll_job)
                    except Exception:
                        pass
                    self._poll_job = None
                super().destroy()

        ctk.set_appearance_mode("dark")
        return _Harness()

    def test_timeout_and_cancel_dismiss_card_on_next_poll(self):
        from assistant import confirm, events

        bus = events.EventBus()
        broker = confirm.ConfirmationBroker()
        broker.configure(bus)
        app = self._build_harness(bus)
        self.addCleanup(app.destroy)
        emit = bus.emit

        def show_before_deadline(kind, *args, **payload):
            emit(kind, *args, **payload)
            if kind == events.EVENT_CONFIRM_REQUEST:
                app._poll_events()
                self.assertIsNotNone(app._approval_modal)
                self.assertEqual([payload["req_id"]], broker.list_pending())
                seen.append(payload["req_id"])
                if cancel:
                    confirm.cancel_pending()

        with mock.patch.object(confirm, "_broker", broker), \
                mock.patch.object(confirm, "WAIT_SECONDS", 0), \
                mock.patch.object(confirm, "_toast_stored_approval"), \
                mock.patch("assistant.approvals.consume_grant", return_value=False), \
                mock.patch("assistant.approvals.record") as record, \
                mock.patch.object(bus, "emit", side_effect=show_before_deadline):
            for cancel in (False, True):
                seen = []
                self.assertFalse(broker.request_confirmation("Test request?", "desktop"))
                self.assertFalse(broker.resolve(seen[0], True))
                app._poll_events()
                self.assertIsNone(app._approval_modal)
                self.assertEqual(set(), app._pending_confirms)
            record.assert_called_once()

    def test_two_concurrent_confirm_requests_display_sequentially(self):
        from assistant import confirm, events

        bus = events.EventBus()
        app = self._build_harness(bus)
        self.addCleanup(app.destroy)

        bus.emit(events.EVENT_CONFIRM_REQUEST, "First action?", req_id="req111", origin="desktop")
        bus.emit(events.EVENT_CONFIRM_REQUEST, "Second action?", req_id="req222", origin="desktop")
        # Repeat of req111 must be deduplicated cleanly.
        bus.emit(events.EVENT_CONFIRM_REQUEST, "First action?", req_id="req111", origin="desktop")

        with mock.patch("assistant.confirm.list_pending", return_value=["req111", "req222"]), \
                mock.patch("assistant.confirm.resolve", return_value=True) as mock_resolve:
            app._poll_events()
            self.assertEqual({"req111", "req222"}, app._pending_confirms)
            self.assertIsNotNone(app._approval_modal)
            self.assertEqual("req111", app._approval_modal.approval_data.get("req_id"))
            self.assertEqual(1, len(app._approval_queue))
            self.assertEqual("req222", app._approval_queue[0].get("req_id"))

            # Approve first modal -> second queued modal appears immediately.
            app._approval_modal._approve()
            mock_resolve.assert_called_once_with("req111", True)
            self.assertEqual({"req222"}, app._pending_confirms)
            self.assertIsNotNone(app._approval_modal)
            self.assertEqual("req222", app._approval_modal.approval_data.get("req_id"))
            self.assertEqual([], app._approval_queue)

            app._approval_modal._reject()
            self.assertEqual(set(), app._pending_confirms)
            self.assertIsNone(app._approval_modal)

    def test_missed_confirm_resolved_reconciles_via_list_pending_on_bus_drop(self):
        from assistant import events

        bus = events.EventBus(maxsize=2)
        app = self._build_harness(bus)
        self.addCleanup(app.destroy)

        bus.emit(events.EVENT_CONFIRM_REQUEST, "Remote approval?", req_id="rem111", origin="desktop")
        with mock.patch("assistant.confirm.list_pending", return_value=["rem111"]):
            app._poll_events()
        self.assertEqual({"rem111"}, app._pending_confirms)
        self.assertIsNotNone(app._approval_modal)
        self.assertTrue(app._approval_modal.winfo_exists())

        # Simulate bus overflow dropping EVENT_CONFIRM_RESOLVED after phone answered rem111.
        for index in range(5):
            bus.emit(events.EVENT_STATUS, f"burst {index}")
        self.assertGreater(bus.dropped_events, 0)

        with mock.patch("assistant.confirm.list_pending", return_value=[]):
            app._poll_events()

        self.assertEqual(set(), app._pending_confirms)
        self.assertIsNone(app._approval_modal)

    def test_confirm_resolved_event_auto_dismisses_open_modal_and_advances_queue(self):
        from assistant import events

        bus = events.EventBus()
        app = self._build_harness(bus)
        self.addCleanup(app.destroy)

        bus.emit(events.EVENT_CONFIRM_REQUEST, "First remote?", req_id="r1", origin="desktop")
        bus.emit(events.EVENT_CONFIRM_REQUEST, "Second queued?", req_id="r2", origin="desktop")
        with mock.patch("assistant.confirm.list_pending", return_value=["r1", "r2"]):
            app._poll_events()
        self.assertEqual("r1", app._approval_modal.approval_data.get("req_id"))

        # Phone resolves r1 remotely -> EVENT_CONFIRM_RESOLVED auto-dismisses r1 and shows r2.
        bus.emit(events.EVENT_CONFIRM_RESOLVED, "Confirmation approved", req_id="r1", approved=True)
        with mock.patch("assistant.confirm.list_pending", return_value=["r2"]), \
                mock.patch("assistant.confirm.resolve") as mock_resolve:
            app._poll_events()
            mock_resolve.assert_not_called()

        self.assertEqual({"r2"}, app._pending_confirms)
        self.assertIsNotNone(app._approval_modal)
        self.assertEqual("r2", app._approval_modal.approval_data.get("req_id"))


if __name__ == "__main__":
    unittest.main()
