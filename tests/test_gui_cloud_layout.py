"""Layout guards for the Free Cloud Brain key rows in Settings.

The rows once grew their Remove button only after a key was saved: the control
was missing on every unsaved provider and saving one shrank the key field from
820px to 733px under the cursor. This builds the real SettingsPage in a bare
window and measures it, so that kind of regression fails here instead of being
found by eye.
"""

import importlib.util
import unittest
from unittest import mock

HAS_TKINTER = importlib.util.find_spec("tkinter") is not None

if HAS_TKINTER:
    import customtkinter as ctk

    from assistant import cloud_brain
    from gui import theme
    from gui.pages.settings_page import SettingsPage


@unittest.skipUnless(HAS_TKINTER, "tkinter is not installed on this machine")
class CloudKeyRowLayoutTests(unittest.TestCase):
    """Every provider row renders complete, intact and stable."""

    def _page(self, width, stored, expanded=True):
        ctk.set_appearance_mode("dark")
        root = ctk.CTk()
        self.addCleanup(root.destroy)
        root.geometry(f"{width}x900")
        root.configure(fg_color=theme.MAIN_BG)
        with mock.patch.object(cloud_brain, "keys", return_value=dict(stored)):
            page = SettingsPage(root)
            page.pack(fill="both", expand=True)
            page._show_all_cloud = expanded
            page._switch_section("AI Helpers")
            root.update_idletasks()
            root.update()
        return page

    def _rows(self, page):
        return {name: field.master
                for name, field in page._cloud_key_entries.items()}

    def _buttons(self, row):
        return {w.cget("text"): w for w in row.winfo_children()
                if isinstance(w, ctk.CTkButton)}

    @staticmethod
    def _label(widget):
        try:
            return str(widget.cget("text"))
        except Exception:
            return "entry"

    def test_every_provider_row_has_save_test_and_remove(self):
        page = self._page(880, {"groq": "gk"})
        rows = self._rows(page)
        self.assertEqual(set(cloud_brain.PRESETS), set(rows))
        for name, row in rows.items():
            buttons = self._buttons(row)
            self.assertIn("Save", buttons, name)
            self.assertIn("Test", buttons, name)
            self.assertIn("Remove", buttons, name)
            expected = "normal" if name == "groq" else "disabled"
            self.assertEqual(expected, buttons["Remove"].cget("state"), name)

    def test_nothing_is_squeezed_and_nothing_leaves_its_row(self):
        for width in (880, 620):
            page = self._page(width, {"groq": "gk", "gemini": "mk"})
            for name, row in self._rows(page).items():
                limit = row.winfo_width()
                for widget in row.winfo_children():
                    label = self._label(widget)
                    self.assertGreaterEqual(
                        widget.winfo_width(), widget.winfo_reqwidth(),
                        f"{name}: {label} squeezed at {width}px")
                    self.assertLessEqual(
                        widget.winfo_x() + widget.winfo_width(), limit + 1,
                        f"{name}: {label} past its row edge")

    def test_saving_a_key_keeps_the_field_where_it_was(self):
        empty = self._page(880, {})
        empty_width = empty._cloud_key_entries["groq"].winfo_width()
        saved = self._page(880, {"groq": "gk"})
        saved_width = saved._cloud_key_entries["groq"].winfo_width()
        self.assertEqual(empty_width, saved_width)

    def test_vision_is_offered_only_where_a_vision_model_exists(self):
        page = self._page(880, {"groq": "gk"})
        for name, row in self._rows(page).items():
            buttons = self._buttons(row)
            if cloud_brain.PRESETS[name].get("vision_model"):
                self.assertIn("Vision", buttons, name)
            else:
                self.assertNotIn("Vision", buttons, name)

    def test_collapsing_hides_the_unkeyed_providers(self):
        page = self._page(880, {"groq": "gk"}, expanded=False)
        self.assertEqual({"groq", "custom"}, set(page._cloud_key_entries))

    def test_first_run_shows_every_provider(self):
        page = self._page(880, {})
        self.assertEqual(set(cloud_brain.PRESETS), set(page._cloud_key_entries))


if __name__ == "__main__":
    unittest.main()
