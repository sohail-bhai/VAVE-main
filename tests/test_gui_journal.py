"""Unit tests for the Activity page Journal view."""

import importlib.util
import unittest
from unittest import mock

from tests.support import TejasTestCase

HAS_TKINTER = importlib.util.find_spec("tkinter") is not None

if HAS_TKINTER:
    from gui.app import TejasDashboardApp
    from gui.pages.activity_page import journal_items, _journal_item


@unittest.skipUnless(HAS_TKINTER, "tkinter is not installed on this machine")
class ActivityJournalTests(TejasTestCase):
    def test_journal_item_shapes_timeline_row(self):
        item = _journal_item({
            "ts": 0, "request": "what time is it", "origin": "voice",
            "tools_run": ["tell_time"], "step_count": 1,
            "outcome": "completed", "reason": "",
        })
        self.assertEqual("Journal", item["category"])
        self.assertIn("what time is it", item["title"])
        self.assertIn("completed", item["detail"])
        self.assertIn("tell_time", item["detail"])

    def test_a_failure_with_no_reason_names_the_tool_that_stopped(self):
        # Every red card must name what broke; a bare "failed" sends the
        # user to guess.
        item = _journal_item({
            "ts": 0, "request": "open netflix", "tools_run":
            ["browse", "browser_click"], "outcome": "out_of_steps",
            "reason": "",
        })
        self.assertIn("stopped at browser_click", item["detail"])
        self.assertEqual("out_of_steps", item["outcome"])

    def test_a_failure_before_any_tool_names_that(self):
        item = _journal_item({
            "ts": 0, "request": "open netflix", "tools_run": [],
            "outcome": "error", "reason": "",
        })
        self.assertIn("stopped before any tool ran", item["detail"])

    def test_a_recorded_reason_is_shown_verbatim(self):
        item = _journal_item({
            "ts": 0, "request": "open netflix", "tools_run": ["browse"],
            "outcome": "error", "reason": "browser died",
        })
        self.assertIn("browser died", item["detail"])
        self.assertEqual("browser died", item["reason"])

    def test_activity_module_failed_items_carry_reason_and_outcome(self):
        from assistant import activity
        import assistant.task_journal as journal_module
        entries = [{
            "ts": 0, "request": "open netflix",
            "tools_run": ["browse"], "step_count": 1,
            "outcome": "out_of_steps", "reason": "",
        }]
        with mock.patch.object(journal_module, "recent_entries",
                               return_value=entries):
            items = activity.journal_items()
        self.assertEqual(1, len(items))
        self.assertEqual("out_of_steps", items[0]["outcome"])
        self.assertIn("stopped at browse", items[0]["detail"])

    def test_activity_page_renders_journal_filter(self):
        from pathlib import Path

        from assistant import audit, task_journal

        # Bootstrap (inside the app) points the ledger at TEJAS_DATA_DIR,
        # which TejasTestCase already aimed at this test's temp dir. Match
        # that filename so the probe lands where the page reads.
        audit.configure(Path(self.temp_dir) / "audit.jsonl",
                        max_bytes=1_000_000, backup_count=3)

        app = TejasDashboardApp(reveal=False)
        try:
            task_journal.record_task_attempt(request="gui journal probe",
                                             outcome="completed", tools_run=["tell_time"])
            app.navigate_to("activity")
            page = app.pages["activity"]
            page._set_filter("Journal")
            app.update_idletasks()
            cards = page.timeline_container.winfo_children()
            self.assertTrue(cards)

            page._set_filter("Conversation")
            app.update_idletasks()
            self.assertTrue(page.timeline_container.winfo_children())
            self.assertIn("Conversation", page.filter_buttons)
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
