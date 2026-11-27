"""U4: the Ctrl+/ shortcut sheet lists the hotkeys the app really registers."""
import importlib.util
import sys
import unittest
from unittest import mock

from assistant import hotkeys


class ShortcutRowsTests(unittest.TestCase):

    def _rows(self, push_to_talk):
        with mock.patch("assistant.config.get_setting",
                        side_effect=lambda key, default=None:
                        push_to_talk if key == "push_to_talk_hotkey" else default):
            return hotkeys.shortcut_rows()

    def test_text_includes_the_live_hotkey_strings(self):
        combos = [combo for combo, _ in self._rows("ctrl+alt+j")]
        for combo in (hotkeys.POINT_AT, hotkeys.PRESENCE, hotkeys.GUIDANCE,
                      hotkeys.INTERRUPT, hotkeys.KILL_SWITCH, "ctrl+alt+j"):
            self.assertIn(combo, combos)

    def test_a_changed_push_to_talk_setting_is_shown_not_the_default(self):
        combos = [combo for combo, _ in self._rows("ctrl+alt+j")]
        self.assertNotIn(hotkeys.PUSH_TO_TALK_DEFAULT, combos)

    def test_disabled_push_to_talk_is_stated(self):
        rows = self._rows("")
        self.assertEqual("(off)", rows[0][0])
        self.assertIn("disabled", rows[0][1])


class InterrupterUsesTheSameStringsTests(unittest.TestCase):
    """The keyboard hook registers the constants the sheet is built from."""

    def test_each_setup_function_registers_its_constant(self):
        fake_keyboard = mock.Mock()
        with mock.patch.dict(sys.modules, {"keyboard": fake_keyboard}):
            import assistant.interrupter as interrupter
        with mock.patch.object(interrupter, "keyboard", fake_keyboard), \
                mock.patch("assistant.config.get_setting",
                           side_effect=lambda key, default=None:
                           "ctrl+alt+j" if key == "push_to_talk_hotkey" else default), \
                mock.patch.object(interrupter, "_listener_started", False):
            interrupter.setup_point_at_hotkey(lambda: None)
            interrupter.setup_presence_hotkey(lambda: None)
            interrupter.setup_guidance_hotkey(lambda: None)
            interrupter.setup_push_to_talk(lambda: None)
            interrupter.setup_interrupter()

        registered = [c.args[0] for c in fake_keyboard.add_hotkey.call_args_list]
        for combo in (hotkeys.POINT_AT, hotkeys.PRESENCE, hotkeys.GUIDANCE,
                      hotkeys.INTERRUPT, hotkeys.KILL_SWITCH, "ctrl+alt+j"):
            self.assertIn(combo, registered)


@unittest.skipUnless(importlib.util.find_spec("tkinter") is not None,
                     "tkinter is not installed on this machine")
class ShortcutSheetWidgetTests(unittest.TestCase):

    def test_the_rendered_sheet_shows_the_live_strings(self):
        import tkinter as tk
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display available")
        self.addCleanup(root.destroy)
        root.withdraw()

        from gui.widgets.shortcut_sheet import ShortcutSheet
        with mock.patch("assistant.config.get_setting",
                        side_effect=lambda key, default=None:
                        "ctrl+alt+j" if key == "push_to_talk_hotkey" else default):
            sheet = ShortcutSheet(root)
        self.addCleanup(sheet.destroy)

        texts = []

        def walk(widget):
            try:
                texts.append(str(widget.cget("text")))
            except Exception:
                pass
            for child in widget.winfo_children():
                walk(child)

        walk(sheet)
        shown = " ".join(texts)
        for combo in (hotkeys.POINT_AT, hotkeys.KILL_SWITCH, "ctrl+alt+j"):
            self.assertIn(combo, shown)


if __name__ == "__main__":
    unittest.main()
