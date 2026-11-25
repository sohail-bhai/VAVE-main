"""Unit tests for gui/a11y.py and the high-contrast text setting.

Tk has no accessibility tree, so the checks here are the concrete ones the
helper promises: a named control carries its name, fires with Enter and
Space, and the contrast setting swaps the quiet text tones.
"""

import importlib.util
import unittest

from tests.support import TejasTestCase

HAS_TKINTER = importlib.util.find_spec("tkinter") is not None

if HAS_TKINTER:
    import customtkinter as ctk
    from gui import a11y


@unittest.skipUnless(HAS_TKINTER, "tkinter is not installed on this machine")
class NameButtonTests(TejasTestCase):
    def setUp(self):
        super().setUp()
        self.root = ctk.CTk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_named_button_carries_its_name(self):
        button = ctk.CTkButton(self.root, text="")
        a11y.name_button(button, "Voice input")
        self.assertEqual("Voice input", button._a11y_name)

    def test_named_button_fires_on_enter(self):
        pressed = []
        button = ctk.CTkButton(self.root, text="",
                               command=lambda: pressed.append(1))
        a11y.name_button(button, "Send")
        # CTkButton.bind lands on the internal canvas. A key event cannot be
        # dispatched inside a withdrawn test window (nothing is viewable to
        # take focus), so pin the wiring: the canvas must carry an Enter
        # binding, which is what a focused canvas sees.
        self.assertTrue(button._canvas.bind("<Return>"))
        self.assertTrue(button._canvas.bind("<space>"))
        button.invoke()
        self.assertTrue(pressed)


class ContrastTests(TejasTestCase):
    def test_high_contrast_setting_darkens_the_quiet_tones(self):
        from assistant import config
        from gui import theme

        config.update_setting("high_contrast", True)
        theme.apply_contrast()
        self.assertEqual(theme._CONTRAST_MUTED, theme.TEXT_MUTED)

        config.update_setting("high_contrast", False)
        theme.apply_contrast()
        self.assertEqual(theme._COMFORT_MUTED, theme.TEXT_MUTED)

    def test_contrast_setting_exists_in_config(self):
        from assistant import config
        self.assertIn("high_contrast", config.DEFAULT_CONFIG)
        self.assertFalse(config.DEFAULT_CONFIG["high_contrast"])


if __name__ == "__main__":
    unittest.main()
