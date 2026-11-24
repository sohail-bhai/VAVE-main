"""Tests for "you keep failing at this, want help?" detection."""

import unittest
from unittest import mock

from assistant import commands, stuck


def _entry(request, outcome):
    return {"request": request, "outcome": outcome, "ts": 0,
            "tools_run": [], "step_count": 1, "reason": ""}


class RepeatedFailureTests(unittest.TestCase):
    def test_nothing_recorded_is_not_a_pattern(self):
        with mock.patch("assistant.task_journal.recent_entries", return_value=[]):
            self.assertIsNone(stuck.repeated_failure())

    def test_a_success_is_not_a_pattern(self):
        entries = [_entry("open chrome", "completed"), _entry("open chrome", "error")]
        with mock.patch("assistant.task_journal.recent_entries", return_value=entries):
            self.assertIsNone(stuck.repeated_failure())

    def test_the_same_failure_twice_is_a_pattern(self):
        entries = [_entry("save my notes", "error"), _entry("save my notes", "error")]
        with mock.patch("assistant.task_journal.recent_entries", return_value=entries):
            info = stuck.repeated_failure()
        self.assertEqual("save my notes", info["request"])
        self.assertEqual(2, info["count"])

    def test_one_failure_is_not_a_pattern(self):
        entries = [_entry("save my notes", "error"), _entry("open chrome", "completed")]
        with mock.patch("assistant.task_journal.recent_entries", return_value=entries):
            self.assertIsNone(stuck.repeated_failure())

    def test_a_broken_ledger_is_not_a_pattern(self):
        with mock.patch("assistant.task_journal.recent_entries",
                        side_effect=OSError("locked")):
            self.assertIsNone(stuck.repeated_failure())


class SuggestionTests(unittest.TestCase):
    def test_walkthrough_is_offered_when_one_matches(self):
        entries = [_entry("save a file", "error"), _entry("save a file", "error")]
        with mock.patch("assistant.task_journal.recent_entries", return_value=entries), \
                mock.patch("assistant.guidance.find_walkthrough",
                           return_value={"title": "Save a file in Notepad"}):
            text = stuck.suggestion_text()
        self.assertIn("walk me through", text)
        self.assertIn("Save a file in Notepad", text)

    def test_without_a_walkthrough_it_asks_for_context(self):
        entries = [_entry("deploy my site", "error"), _entry("deploy my site", "error")]
        with mock.patch("assistant.task_journal.recent_entries", return_value=entries), \
                mock.patch("assistant.guidance.find_walkthrough", return_value=None):
            text = stuck.suggestion_text()
        self.assertIn("different approach", text)

    def test_no_pattern_means_nothing_to_say(self):
        with mock.patch("assistant.task_journal.recent_entries", return_value=[]):
            self.assertEqual("", stuck.suggestion_text())


class UnhandledRepeatTests(unittest.TestCase):
    def setUp(self):
        stuck.forget_unhandled()

    def tearDown(self):
        stuck.forget_unhandled()

    def test_a_request_that_never_reached_the_ai_is_still_noticed(self):
        with mock.patch("assistant.task_journal.recent_entries", return_value=[]):
            stuck.note_unhandled("restart my printer")
            self.assertIsNone(stuck.repeated_failure())
            stuck.note_unhandled("Restart my printer.")
            info = stuck.repeated_failure()
        self.assertEqual("restart my printer", info["request"])
        self.assertEqual(2, info["count"])

    def test_the_offer_is_cleared_after_it_is_made(self):
        stuck.note_unhandled("do the thing")
        stuck.note_unhandled("do the thing")
        self.assertIsNotNone(stuck.repeated_failure())
        stuck.forget_unhandled()
        with mock.patch("assistant.task_journal.recent_entries", return_value=[]):
            self.assertIsNone(stuck.repeated_failure())


class StuckRoutingTests(unittest.TestCase):
    def test_stuck_phrases_are_answered(self):
        for phrase in ("I'm stuck", "this isn't working", "help me with this"):
            with mock.patch.object(commands, "speak") as speak:
                self.assertTrue(commands.handle_stuck_command(phrase), phrase)
                speak.assert_called_once()

    def test_unrelated_commands_fall_through(self):
        with mock.patch.object(commands, "speak") as speak:
            self.assertFalse(commands.handle_stuck_command("open chrome"))
        speak.assert_not_called()


if __name__ == "__main__":
    unittest.main()
