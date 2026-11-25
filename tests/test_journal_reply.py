"""B4: the journal records what TEJAS said, not only what it ran."""
import unittest
from unittest import mock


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


if __name__ == "__main__":
    unittest.main()
