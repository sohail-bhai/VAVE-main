"""Direct unit tests for assistant/notes.py.

REL-04: no data/ folder must not crash note capture or reading.
EDGE-03: read_notes opens the file once and survives it vanishing.
"""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock


class NotesFileTests(unittest.TestCase):
    def setUp(self):
        import assistant.notes as notes
        self.notes = notes
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("VAVE_DATA_DIR", None)
        self.settings = self.enterContext(mock.patch.object(
            notes, "get_setting", side_effect=lambda key, default: default))
        self.tmp = TemporaryDirectory(prefix="vave-notes-test-")
        self.addCleanup(self.tmp.cleanup)
        self.missing_dir = Path(self.tmp.name) / "fresh" / "clone"
        self.patch_file = mock.patch.object(
            notes, "NOTES_FILE", self.missing_dir / "notes.txt")
        self.patch_file.start()
        self.addCleanup(self.patch_file.stop)
        # add_note records an undo receipt beside the data root. With
        # VAVE_DATA_DIR unset (the point of these tests) that is the real
        # data folder, which the test harness treats as a leak.
        from assistant import receipts
        self.patch_receipts = mock.patch.object(
            receipts, "_path",
            return_value=Path(self.tmp.name) / "receipts.jsonl")
        self.patch_receipts.start()
        self.addCleanup(self.patch_receipts.stop)
        self.spoken = []
        self.patch_speak = mock.patch.object(
            notes, "speak", side_effect=self.spoken.append)
        self.patch_speak.start()
        self.addCleanup(self.patch_speak.stop)

    def test_add_note_writes_given_text_without_listening(self):
        # The brain's tool route: "note that the wifi password is falcon9"
        # passes the words in. No second listen, and it lands in the same
        # file "read my notes back" reads.
        with mock.patch.object(self.notes, "listen") as listened:
            self.notes.add_note("wifi password is falcon9")
        listened.assert_not_called()
        content = (self.missing_dir / "notes.txt").read_text(encoding="utf-8")
        self.assertIn("wifi password is falcon9", content)
        self.assertIn("Note saved.", self.spoken)

    def test_add_note_with_blank_text_adds_nothing(self):
        self.notes.add_note("   ")
        self.assertIn("No note was added.", self.spoken)

    def test_add_note_creates_missing_data_dir(self):
        with mock.patch.object(self.notes, "listen", return_value="buy milk"):
            self.notes.add_note()
        content = (self.missing_dir / "notes.txt").read_text(encoding="utf-8")
        self.assertIn("buy milk", content)
        self.assertIn("Note saved.", self.spoken)

    def test_read_notes_missing_file_says_empty(self):
        self.notes.read_notes()
        self.assertEqual(["You have no notes."], self.spoken)

    def test_read_notes_reads_back_what_was_added(self):
        with mock.patch.object(self.notes, "listen", return_value="buy milk"):
            self.notes.add_note()
        self.spoken.clear()
        self.notes.read_notes()
        self.assertEqual("Reading your notes.", self.spoken[0])
        self.assertTrue(any("buy milk" in line for line in self.spoken[1:]))

    def test_read_notes_survives_file_vanishing_mid_read(self):
        with mock.patch("builtins.open",
                        side_effect=FileNotFoundError("gone")):
            self.notes.read_notes()
        self.assertEqual(["You have no notes."], self.spoken)

    def test_clear_notes_creates_missing_data_dir(self):
        self.notes.clear_notes()
        self.assertTrue((self.missing_dir / "notes.txt").exists())
        self.assertIn("All notes cleared.", self.spoken)

    def test_profile_override_applies_to_all_operations_and_wins_over_config(self):
        default_notes = self.missing_dir / "notes.txt"
        default_notes.parent.mkdir(parents=True)
        default_notes.write_text("Existing default note", encoding="utf-8")
        env_profile = Path(self.tmp.name) / "env-profile"
        config_profile = Path(self.tmp.name) / "config-profile"
        self.settings.return_value = str(config_profile)
        self.settings.side_effect = None
        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": str(env_profile)}):
            self.notes.add_note("Café Ω-418")
            self.notes.read_notes()
            self.assertTrue(any("Café Ω-418" in line for line in self.spoken))
            self.notes.clear_notes()

        self.assertEqual("", (env_profile / "notes.txt").read_text(encoding="utf-8"))
        self.assertEqual("Existing default note", default_notes.read_text(encoding="utf-8"))
        self.assertFalse(config_profile.exists())

    def test_configured_data_folder_is_used_without_the_environment_override(self):
        profile = Path(self.tmp.name) / "configured-profile"
        self.settings.return_value = str(profile)
        self.settings.side_effect = None
        self.notes.add_note("Keep this note in the configured profile")

        content = (profile / "notes.txt").read_text(encoding="utf-8")
        self.assertIn("Keep this note in the configured profile", content)
        self.assertFalse(self.missing_dir.exists())


if __name__ == "__main__":
    unittest.main()
