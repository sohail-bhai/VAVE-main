"""B4: the journal records what TEJAS said, not only what it ran."""
import unittest
from unittest import mock

from tests.support import TejasTestCase


class ReplyRecordingTests(unittest.TestCase):
    def test_record_task_attempt_stores_a_redacted_reply(self):
        from assistant import task_journal
        with mock.patch("assistant.task_journal.audit.redact",
                        side_effect=lambda text, max_len=0: str(text)[:max_len]), \
                mock.patch("assistant.task_journal.audit.append") as append:
            task_journal.record_task_attempt(
                request="what is the wifi password",
                reply="The password is hunter2 and much more text",
                origin="voice")
            entry = append.call_args[0][0]
        self.assertIn("hunter2", entry["reply"])
        self.assertLessEqual(len(entry["reply"]), 400)

    def test_empty_reply_is_stored_empty(self):
        from assistant import task_journal
        with mock.patch("assistant.task_journal.audit.redact",
                        side_effect=lambda text, max_len=0: str(text)[:max_len]), \
                mock.patch("assistant.task_journal.audit.append") as append:
            task_journal.record_task_attempt(request="time", reply="")
            entry = append.call_args[0][0]
        self.assertEqual("", entry["reply"])


class TranscriptSurfaceTests(unittest.TestCase):
    def _entry(self, **extra):
        entry = {"ts": 1700000000.0, "request": "what time is it",
                 "outcome": "completed", "tools_run": [], "step_count": 0,
                 "reason": ""}
        entry.update(extra)
        return entry

    def test_activity_item_carries_the_reply(self):
        from assistant.activity import journal_items
        with mock.patch("assistant.task_journal.recent_entries",
                        return_value=[self._entry(reply="It is 9 in the evening.")]):
            items = journal_items(10)
        self.assertEqual("It is 9 in the evening.", items[0]["reply"])
        self.assertIn("Replied: It is 9 in the evening.", items[0]["detail"])

    def test_activity_page_card_shows_the_reply(self):
        from gui.pages import activity_page
        item = activity_page._journal_item(
            self._entry(reply="The wifi password is saved in notes."))
        self.assertIn("Replied:", item["detail"])

    def test_no_reply_is_no_reply_row(self):
        from gui.pages import activity_page
        item = activity_page._journal_item(self._entry())
        self.assertNotIn("Replied:", item["detail"])


class ConversationTabTests(TejasTestCase):
    """U1: the Activity Conversation tab reads the real ledger."""

    def setUp(self):
        super().setUp()
        from pathlib import Path
        from assistant import audit
        audit.configure(Path(self.temp_dir) / "audit.jsonl",
                        max_bytes=1_000_000, backup_count=3)

    def test_recent_entries_returns_the_stored_reply(self):
        from assistant import task_journal
        task_journal.record_task_attempt(
            request="what time is it", reply="It is nine in the evening.",
            outcome="completed", tools_run=["tell_time"])
        entries = task_journal.recent_entries(5)
        self.assertEqual("It is nine in the evening.", entries[0]["reply"])

    def test_a_planted_secret_never_reaches_the_conversation_rows(self):
        from assistant import activity, task_journal
        secret = "sk-PLANTEDSECRET1234567890ABCDEF"
        task_journal.record_task_attempt(
            request=f"use key {secret} to call the api",
            reply=f"Done, the key is {secret}.", outcome="completed")
        rows = activity.conversation_items(10)
        self.assertEqual(1, len(rows))
        self.assertNotIn("PLANTEDSECRET", repr(rows))
        self.assertIn("TEJAS:", rows[0]["detail"])

    def test_row_names_tools_and_outcome_when_no_reply_was_kept(self):
        from assistant import activity, task_journal
        task_journal.record_task_attempt(
            request="open netflix", reply="", outcome="out_of_steps",
            tools_run=["browse", "browser_click"])
        row = activity.conversation_items(10)[0]
        self.assertEqual("Conversation", row["category"])
        self.assertIn("No reply recorded", row["detail"])
        self.assertIn("used browse, browser_click", row["detail"])
        self.assertIn("out of steps", row["detail"])

    def test_rows_are_newest_first_and_capped(self):
        from assistant import activity, task_journal
        for name in ("first", "second", "third"):
            task_journal.record_task_attempt(request=name, reply=f"reply {name}")
        rows = activity.conversation_items(2)
        self.assertEqual(["third", "second"], [row["title"] for row in rows])


if __name__ == "__main__":
    unittest.main()
