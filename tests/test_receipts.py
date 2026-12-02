"""Undo has to survive the process that did the damage.

The in-memory undo stack forgets everything on restart, which is exactly when
"put my notes back" is asked. These pin the durable receipt and its honest
failure modes.
"""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from assistant import receipts, undo


class ReceiptStoreTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="vave-receipts-"))
        patcher = mock.patch.dict("os.environ", {"VAVE_DATA_DIR": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)
        undo.clear()

    def test_a_receipt_restores_the_previous_text(self):
        target = self.root / "notes.txt"
        target.write_text("first\n", encoding="utf-8")

        receipts.record_restore_file(target, "the note I added")
        target.write_text("first\nsecond\n", encoding="utf-8")
        ok, detail = receipts.undo_last()

        self.assertTrue(ok, detail)
        self.assertEqual("first\n", target.read_text(encoding="utf-8"))

    def test_a_file_that_did_not_exist_is_removed_again(self):
        target = self.root / "fresh.txt"
        receipts.record_restore_file(target, "creating a file")
        target.write_text("new\n", encoding="utf-8")

        ok, _detail = receipts.undo_last()

        self.assertTrue(ok)
        self.assertFalse(target.exists())

    def test_one_receipt_is_consumed_once(self):
        target = self.root / "notes.txt"
        target.write_text("a\n", encoding="utf-8")
        receipts.record_restore_file(target, "change")
        target.write_text("b\n", encoding="utf-8")

        self.assertTrue(receipts.undo_last()[0])
        self.assertIsNone(receipts.latest())

    def test_an_expired_receipt_is_not_offered(self):
        target = self.root / "notes.txt"
        target.write_text("a\n", encoding="utf-8")
        receipts.record_restore_file(target, "change")
        path = self.root / "receipts.jsonl"
        row = json.loads(path.read_text(encoding="utf-8"))
        row["at"] = time.time() - receipts.MAX_AGE_SECONDS - 60
        path.write_text(json.dumps(row) + "\n", encoding="utf-8")

        self.assertIsNone(receipts.latest())

    def test_a_torn_line_does_not_hide_the_rest(self):
        target = self.root / "notes.txt"
        target.write_text("a\n", encoding="utf-8")
        receipts.record_restore_file(target, "change")
        path = self.root / "receipts.jsonl"
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("{not json\n")

        self.assertIsNotNone(receipts.latest())

    def test_a_relocated_profile_keeps_its_receipt_beside_the_file(self):
        profile = self.root / "configured-profile"
        profile.mkdir()
        target = profile / "notes.txt"
        target.write_text("keep\n", encoding="utf-8")

        receipts.record_restore_file(target, "the note I added",
                                     directory=profile)
        target.write_text("", encoding="utf-8")
        ok, _detail = receipts.undo_last(directory=profile)

        self.assertTrue(ok)
        self.assertEqual("keep\n", target.read_text(encoding="utf-8"))
        self.assertTrue((profile / "receipts.jsonl").exists())

    def test_an_undo_with_no_receipt_says_nothing_was_done(self):
        ok, detail = receipts.undo_last()

        self.assertFalse(ok)
        self.assertEqual("", detail)

    def test_a_large_existing_file_is_never_deleted_on_undo(self):
        target = self.root / "notes.txt"
        target.write_text("x" * 500_005, encoding="utf-8")

        receipts.record_restore_file(target, "large file change")
        ok, _detail = receipts.undo_last()

        self.assertFalse(ok)
        self.assertTrue(target.is_file(), "undo must never delete an oversized file")


class UndoFallbackTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="vave-undo-"))
        patcher = mock.patch.dict("os.environ", {"VAVE_DATA_DIR": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)
        undo.clear()

    def test_the_command_falls_back_to_a_durable_receipt(self):
        target = self.root / "notes.txt"
        target.write_text("keep me\n", encoding="utf-8")
        receipts.record_restore_file(target, "clearing your notes")
        target.write_text("", encoding="utf-8")

        sentence = undo.undo_last()

        self.assertIn("Undid", sentence)
        self.assertEqual("keep me\n", target.read_text(encoding="utf-8"))

    def test_nothing_to_undo_says_so_plainly(self):
        self.assertIn("nothing I can undo", undo.undo_last())


class NotesReceiptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="vave-notes-"))
        patcher = mock.patch.dict("os.environ", {"VAVE_DATA_DIR": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)
        undo.clear()
        receipts.clear()

    def test_adding_a_note_is_undoable(self):
        from assistant import notes

        notes.add_note("buy milk")

        self.assertIn("buy milk",
                      (self.root / "notes.txt").read_text(encoding="utf-8"))
        self.assertTrue(receipts.latest())

    def test_clearing_notes_is_undoable(self):
        from assistant import notes

        notes_file = self.root / "notes.txt"
        notes_file.write_text("[today] keep this\n", encoding="utf-8")

        with mock.patch.object(notes, "speak"):
            notes.clear_notes()

        self.assertEqual("", notes_file.read_text(encoding="utf-8"))
        ok, _detail = receipts.undo_last()
        self.assertTrue(ok)
        self.assertEqual("[today] keep this\n",
                         notes_file.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
