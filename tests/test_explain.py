"""Tests for "why did you do that?", answered from the task journal."""

import importlib.util
import time
import unittest
from unittest import mock

from assistant import commands, explain


def _entry(**overrides):
    entry = {
        "ts": time.time(),
        "request": "open my project folder",
        "outcome": "completed",
        "tools_run": ["open_folder", "file_search"],
        "reason": "",
    }
    entry.update(overrides)
    return entry


class ExplainTests(unittest.TestCase):
    def test_no_record_means_no_invented_actions(self):
        with mock.patch("assistant.task_journal.recent_entries", return_value=[]):
            self.assertEqual([], explain.recent_actions())
            text = explain.explain_last_actions()
        self.assertIn("no record", text.lower())

    def test_entries_are_reported_with_request_outcome_and_tools(self):
        with mock.patch("assistant.task_journal.recent_entries",
                        return_value=[_entry()]):
            text = explain.explain_last_actions()
        self.assertIn("open my project folder", text)
        self.assertIn("completed", text)
        self.assertIn("open_folder", text)

    def test_reason_is_included_when_the_ledger_has_one(self):
        with mock.patch("assistant.task_journal.recent_entries",
                        return_value=[_entry(outcome="error",
                                             reason="permission denied")]):
            text = explain.explain_last_actions()
        self.assertIn("permission denied", text)

    def test_a_broken_ledger_reads_as_empty_not_as_an_exception(self):
        with mock.patch("assistant.task_journal.recent_entries",
                        side_effect=OSError("ledger locked")):
            self.assertEqual([], explain.recent_actions())

    def test_outcome_codes_are_spoken_in_plain_words(self):
        with mock.patch("assistant.task_journal.recent_entries",
                        return_value=[_entry(outcome="out_of_steps")]):
            text = explain.explain_last_actions()
        self.assertIn("ran out of steps", text)
        self.assertNotIn("out_of_steps", text)

    def test_an_unknown_outcome_code_is_readable(self):
        self.assertEqual("went sideways", explain.outcome_text("went_sideways"))

    def test_a_missing_timestamp_does_not_break_the_answer(self):
        with mock.patch("assistant.task_journal.recent_entries",
                        return_value=[_entry(ts=0)]):
            text = explain.explain_last_actions()
        self.assertIn("open my project folder", text)


FAILURE_CLASSES = ["out_of_steps", "stopped_short", "cancelled", "error", "failed"]


@unittest.skipUnless(importlib.util.find_spec("tkinter") is not None,
                     "tkinter is not installed on this machine")
class FailureParityTests(unittest.TestCase):
    """U2: the spoken failure line carries the same Why text as the card."""

    def _spoken(self, outcome, reason):
        with mock.patch("assistant.task_journal.recent_entries",
                        return_value=[_entry(outcome=outcome, reason=reason)]):
            return explain.explain_last_failure()

    def test_each_failure_class_speaks_the_card_line_with_a_reason(self):
        from gui.widgets.drawer import failure_why_row
        for outcome in FAILURE_CLASSES:
            with self.subTest(outcome=outcome):
                card = failure_why_row({"outcome": outcome, "reason": "disk full"})
                self.assertIn(card, self._spoken(outcome, "disk full"))

    def test_each_failure_class_speaks_the_card_line_without_a_reason(self):
        from gui.widgets.drawer import failure_why_row
        for outcome in FAILURE_CLASSES:
            with self.subTest(outcome=outcome):
                card = failure_why_row({"outcome": outcome, "reason": ""})
                self.assertEqual("No reason was recorded for it.", card)
                self.assertIn(card, self._spoken(outcome, ""))


class ExplainRoutingTests(unittest.TestCase):
    def test_question_phrases_are_handled_locally(self):
        for phrase in ("why did you do that", "What did you just do?",
                       "what have you been doing", "explain your last action"):
            with mock.patch.object(commands, "speak") as speak, \
                    mock.patch("assistant.task_journal.recent_entries",
                               return_value=[_entry()]):
                self.assertTrue(commands.handle_explain_command(phrase), phrase)
                speak.assert_called_once()

    def test_unrelated_commands_fall_through(self):
        with mock.patch.object(commands, "speak") as speak:
            self.assertFalse(commands.handle_explain_command("open chrome"))
            self.assertFalse(commands.handle_explain_command("volume up"))
        speak.assert_not_called()

    def test_the_router_answers_without_asking_the_brain(self):
        with mock.patch.object(commands, "speak"), \
                mock.patch("assistant.task_journal.recent_entries",
                           return_value=[_entry()]), \
                mock.patch("assistant.ai_brain.ask_ai") as brain:
            self.assertTrue(commands.execute_single_command("why did you do that"))
        brain.assert_not_called()


if __name__ == "__main__":
    unittest.main()
