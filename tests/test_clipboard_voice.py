"""B2: clipboard voice - "read this aloud" and "add this to my notes"."""
import unittest
from unittest import mock


class ReadAloudMatchTests(unittest.TestCase):
    def test_exact_phrases_match_clipboard(self):
        from assistant.fast_path import match
        for phrase in ("read this aloud", "read that aloud", "read it aloud",
                       "read my clipboard", "read the clipboard aloud",
                       "read this aloud to me", "read that out loud"):
            with self.subTest(phrase=phrase):
                self.assertEqual(("read_clipboard", {}), match(phrase))

    def test_ambiguous_phrases_fall_through(self):
        from assistant.fast_path import match
        # "open the clipboard" names no app the launcher knows; the model
        # judges. "read the report" names a file, not the clipboard.
        for phrase in ("open the clipboard", "read the report",
                       "read my notes back", "read this and summarize"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(match(phrase))


class ReadAloudRunTests(unittest.TestCase):
    def _run(self, clipboard_value, text="read this aloud"):
        import assistant.fast_path as fast_path
        with mock.patch.object(fast_path, "enabled", return_value=True), \
                mock.patch.object(fast_path, "match",
                                  return_value=("read_clipboard", {})):
            def call(function, _tool_name=None, **kwargs):
                return clipboard_value
            with mock.patch("assistant.guard.call", side_effect=call):
                return fast_path.run(text)

    def test_spoken_back_in_full_when_short(self):
        self.assertEqual("hello world", self._run("hello world"))

    def test_empty_clipboard_is_said_plainly(self):
        self.assertIn("clipboard is empty", self._run("Clipboard is empty."))

    def test_long_clipboard_is_truncated_honestly(self):
        out = self._run("word " * 300)
        self.assertIn("more characters still on the clipboard", out)
        self.assertLess(len(out), 600)

    def test_read_failure_passes_through(self):
        out = self._run("Failed to read clipboard: no access")
        self.assertIn("Failed", out)


class NotesRouteTests(unittest.TestCase):
    def test_add_this_to_my_notes_offers_clipboard_first(self):
        from assistant.tool_registry import select_tools
        names = [t["function"]["name"]
                 for t in select_tools("add this to my notes")]
        self.assertEqual(["add_note", "read_clipboard"], names[:2])

    def test_variants_route_the_same(self):
        from assistant.tool_registry import select_tools
        for phrase in ("save this to my notes", "add that to the notes",
                        "put it in my notes", "put this in the notes"):
            with self.subTest(phrase=phrase):
                names = [t["function"]["name"] for t in select_tools(phrase)]
                self.assertEqual(["add_note", "read_clipboard"], names[:2])

    def test_plain_note_request_is_unchanged(self):
        from assistant.tool_registry import select_tools
        names = [t["function"]["name"] for t in
                 select_tools("note that the wifi password is falcon9")]
        self.assertEqual("add_note", names[0])


if __name__ == "__main__":
    unittest.main()


class BatchFastPathTests(unittest.TestCase):
    """B6: a batched exact request runs without a model call."""

    def _run_sequence(self, instruction, execute_results=None):
        import assistant.fast_path as fast_path
        results = iter(execute_results or [])
        with mock.patch.object(fast_path, "enabled", return_value=True), \
                mock.patch("assistant.desktop_execution.supported", return_value=False), \
                mock.patch("assistant.fast_path._execute",
                           side_effect=lambda t, a: next(results)):
            return fast_path.run_sequence(instruction)

    def test_two_exact_steps_run_without_a_model(self):
        with mock.patch("assistant.agent_loop.split_steps",
                        return_value=["open notepad", "take a screenshot"]), \
                mock.patch("assistant.fast_path.match",
                           side_effect=[("open_app", {"app_name": "notepad"}),
                                        ("take_screenshot", {})]):
            out = self._run_sequence("open notepad and take a screenshot",
                                     execute_results=["Notepad is open.",
                                                      "Screenshot saved."])
        self.assertIn("open notepad", out)
        self.assertIn("take a screenshot", out)

    def test_one_unmatched_step_abandons_everything(self):
        # match() is pure and runs for every step first, so nothing has
        # executed when the third step turns out to be judgement work.
        with mock.patch("assistant.agent_loop.split_steps",
                        return_value=["open notepad", "take a screenshot",
                                      "explain the error"]), \
                mock.patch("assistant.fast_path.match",
                           side_effect=[("open_app", {}),
                                        ("take_screenshot", {}),
                                        None]), \
                mock.patch("assistant.fast_path._execute") as ex:
            out = self._run_sequence("irrelevant")
        self.assertIsNone(out)
        ex.assert_not_called()

    def test_single_step_is_not_a_sequence(self):
        with mock.patch("assistant.agent_loop.split_steps",
                        return_value=["open notepad"]):
            self.assertIsNone(self._run_sequence("open notepad"))

    def test_too_many_steps_go_to_the_brain(self):
        with mock.patch("assistant.agent_loop.split_steps",
                        return_value=["a", "b", "c", "d", "e"]):
            self.assertIsNone(self._run_sequence("irrelevant"))

    def test_ask_ai_tries_sequence_after_single_miss(self):
        from assistant import ai_brain
        conv = [{"role": "system", "content": "s"}]
        with mock.patch("assistant.ai_brain.fast_path" if False else "assistant.fast_path.run", return_value=None), \
                mock.patch("assistant.fast_path.run_sequence",
                           return_value="did both") as seq, \
                mock.patch("assistant.ai_brain.speak") as sp:
            ai_brain.ask_ai("open notepad and take a screenshot")
        seq.assert_called_once()
        sp.assert_called_once_with("did both")
