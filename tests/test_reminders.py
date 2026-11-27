"""Reminders: parsing when, storing what, firing once (or daily).

Nothing here reaches the network; the firing policy is tested at the
store level - a reminder exists only because someone asked for it.
"""

import os
import tempfile
import time
import unittest
from unittest import mock

from assistant import reminders


class ParseWhenTests(unittest.TestCase):

    def test_in_minutes(self):
        with mock.patch.object(reminders, "_now", return_value=1000000.0):
            when, rest = reminders.parse_when("in 20 minutes boil the kettle")
        self.assertEqual(1000000.0 + 20 * 60, when["fire_at"])
        self.assertEqual("", when["repeat"])
        self.assertEqual("boil the kettle", rest)

    def test_in_hours(self):
        when, rest = reminders.parse_when("in 2 hours check the oven")
        self.assertIn("check the oven", rest)

    def test_clock_time_later_today(self):
        now = time.localtime()
        later = f"{(now.tm_hour + 2) % 24:02d}:30"
        when, rest = reminders.parse_when(f"at {later} call mom")
        fire = time.localtime(when["fire_at"])
        self.assertEqual((now.tm_hour + 2) % 24, fire.tm_hour)
        self.assertEqual(30, fire.tm_min)
        self.assertEqual("call mom", rest)

    def test_clock_time_in_the_past_means_tomorrow(self):
        now = time.localtime()
        earlier = f"{(now.tm_hour - 2) % 24:02d}:00"
        when, _ = reminders.parse_when(f"at {earlier} stretch")
        self.assertGreater(when["fire_at"], time.time())

    def test_every_day_sets_repeat(self):
        when, rest = reminders.parse_when("in 10 minutes meds every day")
        self.assertEqual("daily", when["repeat"])
        self.assertEqual("meds", rest)

    def test_no_time_recognised_returns_none(self):
        when, rest = reminders.parse_when("buy milk")
        self.assertIsNone(when)
        self.assertEqual("buy milk", rest)


class StoreTests(unittest.TestCase):

    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self.path)
        patcher = mock.patch.object(reminders, "DATA_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def _add(self, text="tea", offset=60, chat_id="42", repeat=""):
        return reminders.add(chat_id, text,
                             {"fire_at": time.time() + offset, "repeat": repeat})

    def test_add_due_fire_clears(self):
        entry = self._add(offset=-5)
        due = reminders.due()
        self.assertIn(entry["id"], [e["id"] for e in due])
        reminders.fire(entry)
        self.assertEqual([], reminders.due())

    def test_daily_rolls_forward_not_off(self):
        entry = self._add(offset=-5, repeat="daily")
        reminders.fire(entry)
        after = reminders.pending()
        self.assertEqual(1, len(after))
        self.assertGreater(after[0]["fire_at"], time.time())

    def test_cancel_scopes_to_the_chat(self):
        entry = self._add(chat_id="42")
        self.assertIsNone(reminders.cancel(entry["id"], chat_id="99"))
        self.assertIsNotNone(reminders.cancel(entry["id"], chat_id="42"))
        self.assertEqual([], reminders.pending())

    def test_pending_is_scoped_and_sorted(self):
        self._add(text="first", offset=120, chat_id="42")
        self._add(text="soon", offset=30, chat_id="42")
        self._add(text="other chat", offset=10, chat_id="99")
        mine = reminders.pending("42")
        self.assertEqual(["soon", "first"], [e["text"] for e in mine])
        self.assertEqual(3, len(reminders.pending()))

    def test_empty_text_is_refused(self):
        self.assertIsNone(reminders.add("42", "   ", time.time() + 60))


if __name__ == "__main__":
    unittest.main()
