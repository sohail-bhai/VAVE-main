"""Tests for the pure logic in tasks_windows.py.

The GUI-touching functions (open_app, click_at, etc.) need a real Windows
desktop and are covered by the manual runbook.  These tests pin the text
processing and key normalisation that everything else depends on.
"""

import unittest

from assistant.tasks_windows import (
    _looks_like_shortcut,
    _normalise_keys,
    _shortcut_sequence,
)


class ShortcutSequenceTests(unittest.TestCase):
    def test_ctrl_c_becomes_a_chord(self):
        seq = _shortcut_sequence("ctrl+c")
        self.assertEqual(1, len(seq))

    def test_plain_text_is_not_a_shortcut(self):
        self.assertEqual([], _shortcut_sequence("hello world"))

    def test_empty_text_returns_nothing(self):
        self.assertEqual([], _shortcut_sequence(""))

    def test_multi_chord_newlines(self):
        seq = _shortcut_sequence("ctrl+a\nctrl+delete")
        self.assertEqual(2, len(seq))

    def test_too_many_lines_is_rejected(self):
        lines = "\n".join(["ctrl+a"] * 5)
        self.assertEqual([], _shortcut_sequence(lines))


class LooksLikeShortcutTests(unittest.TestCase):
    def test_ctrl_c_is_a_shortcut(self):
        self.assertTrue(_looks_like_shortcut("ctrl+c"))

    def test_plain_words_are_not(self):
        self.assertFalse(_looks_like_shortcut("hello world"))

    def test_alt_f4_is_a_shortcut(self):
        self.assertTrue(_looks_like_shortcut("alt+f4"))

    def test_empty_string_is_not(self):
        self.assertFalse(_looks_like_shortcut(""))

    def test_no_plus_sign_is_not(self):
        self.assertFalse(_looks_like_shortcut("enter"))

    def test_too_long_is_not(self):
        self.assertFalse(_looks_like_shortcut("ctrl+shift+alt+super+a+very+long+thing"))


class NormaliseKeysTests(unittest.TestCase):
    def test_single_key(self):
        result = _normalise_keys("a")
        self.assertEqual(["a"], result)

    def test_plus_separated_keys(self):
        result = _normalise_keys("ctrl+c")
        self.assertIn("ctrl", result)
        self.assertIn("c", result)

    def test_list_input(self):
        result = _normalise_keys(["ctrl", "s"])
        self.assertEqual(["ctrl", "s"], result)

    def test_whitespace_is_stripped(self):
        result = _normalise_keys(" ctrl + s ")
        self.assertEqual(["ctrl", "s"], result)

    def test_empty_string_returns_empty(self):
        self.assertEqual([], _normalise_keys(""))

    def test_aliases_are_resolved(self):
        result = _normalise_keys("control-s")
        self.assertIn("ctrl", result)


if __name__ == "__main__":
    unittest.main()
