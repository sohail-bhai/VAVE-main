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
