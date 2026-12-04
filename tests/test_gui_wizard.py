"""The first-run wizard walks its steps and offers one optional cloud key.

The cloud step is new: it must render, stay optional by default, and enable
its fields only once a provider is picked. This builds the real wizard in a
bare window so a bad widget argument fails here instead of on first launch.
"""

import importlib.util
import unittest
from unittest import mock

HAS_TKINTER = importlib.util.find_spec("tkinter") is not None

if HAS_TKINTER:
    import customtkinter as ctk

    from gui import wizard

_READY = {"ok": True, "detail": "qwen2.5:3b is ready",
          "model": "qwen2.5:3b", "reachable": True}


@unittest.skipUnless(HAS_TKINTER, "tkinter is not installed on this machine")
class WizardStepTests(unittest.TestCase):
    def _dialog(self):
        ctk.set_appearance_mode("dark")
        root = ctk.CTk()
        self.addCleanup(root.destroy)
        root.withdraw()
        with mock.patch.object(wizard, "check_brain", return_value=_READY), \
                mock.patch.object(wizard, "speech_choices", return_value={
                    "engine": "whisper", "local_available": True,
                    "local_label": "Local", "online_label": "Google"}):
            dialog = wizard.SetupWizard(root)
        self.addCleanup(lambda: dialog.winfo_exists() and dialog.destroy())
        return dialog

    @staticmethod
    def _title(dialog):
        """The step heading: the body's own label, not one inside its frame."""
        for child in dialog._body.winfo_children():
            if isinstance(child, ctk.CTkLabel) and child.cget("text"):
                return str(child.cget("text"))
        return ""

    def test_every_step_renders_and_the_last_one_finishes(self):
        dialog = self._dialog()
        titles = []
        for _ in range(dialog._LAST_STEP + 1):
            titles.append(self._title(dialog))
            if dialog._step < dialog._LAST_STEP:
                dialog._advance()
            dialog.update_idletasks()
        self.assertEqual(dialog._LAST_STEP + 1, len(titles))
        self.assertIn("Optional", " ".join(titles))

    def test_the_cloud_step_stays_off_until_a_provider_is_picked(self):
        dialog = self._dialog()
        while dialog._step < 3:
            dialog._advance()
        dialog.update_idletasks()

        self.assertEqual("", dialog._cloud_provider())
        self.assertEqual("disabled", str(dialog._cloud_save.cget("state")))
        self.assertEqual("disabled", str(dialog._cloud_entry.cget("state")))

        dialog._cloud_pick.set("Groq")
        dialog._cloud_choice_changed()
        self.assertEqual("groq", dialog._cloud_provider())
        self.assertEqual("normal", str(dialog._cloud_save.cget("state")))
        self.assertIn("console.groq.com", dialog._cloud_note.cget("text"))

    def test_a_result_that_arrives_after_next_is_dropped(self):
        # A check can finish after the step is gone. Configuring a destroyed
        # widget raised TclError and the answer was lost.
        dialog = self._dialog()
        while dialog._step < 3:
            dialog._advance()
        dialog.update_idletasks()

        dialog._show_brain_result(dict(_READY))
        dialog._show_cloud_test(True, "Groq answered: ready")

        # The drop is the point: a result that arrives after its step must
        # touch not one widget. A spy that looks destroyed is exactly what
        # the guard skips - and what a missing guard would configure.
        gone = mock.MagicMock()
        gone.winfo_exists.return_value = False
        dialog._brain_status = gone
        with mock.patch.object(dialog, "_pull_row", mock.MagicMock()) as row:
            dialog._show_brain_result(dict(_READY))
        gone.configure.assert_not_called()
        row.pack_forget.assert_not_called()
        dialog._show_mic_result({"ok": True, "detail": "heard", "heard": "x"})

    def test_saving_a_key_reports_the_outcome_in_the_step(self):
        dialog = self._dialog()
        while dialog._step < 3:
            dialog._advance()
        dialog._cloud_pick.set("Groq")
        dialog._cloud_choice_changed()
        dialog._cloud_entry.insert(0, "gsk_1234567890")
        with mock.patch("assistant.cloud_brain.duplicate_of",
                        return_value=""), \
                mock.patch("assistant.cloud_brain.set_key",
                           return_value=True):
            dialog._save_cloud()
        text = dialog._cloud_status.cget("text")
        self.assertIn("Saved the Groq key", text)
        # The field is cleared so a second paste cannot look like a new key.
        self.assertEqual("", dialog._cloud_entry.get())


if __name__ == "__main__":
    unittest.main()
