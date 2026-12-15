"""Tests for the downloads inbox preview and move (roadmap R3b)."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import downloads_inbox, receipts


class DownloadsInboxTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.downloads = self.root / "Downloads"
        self.downloads.mkdir()
        self.share = self.root / "Share"
        self.share.mkdir()
        patcher = mock.patch.dict(os.environ,
                                  {"VAVE_DOWNLOADS_DIR": str(self.downloads)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(receipts.clear, None)
        self._files = mock.patch(
            "assistant.files.get_setting",
            side_effect=self._files_setting)
        self._files.start()
        self.addCleanup(self._files.stop)
        self._inbox = mock.patch.object(
            downloads_inbox, "get_setting",
            side_effect=lambda key, default=None: default)
        self._inbox.start()
        self.addCleanup(self._inbox.stop)
        self._receipts = mock.patch.object(
            receipts, "_path", side_effect=lambda directory=None: (
                self.root / "receipts.jsonl"))
        self._receipts.start()
        self.addCleanup(self._receipts.stop)

    @staticmethod
    def _files_setting(key, default=None, share=None):
        return default

    def _patch_share(self):
        share = self.share

        def setting(key, default=None):
            if key == "file_shares":
                return [str(share)]
            return default

        self._files.stop()
        self._files = mock.patch("assistant.files.get_setting",
                                 side_effect=setting)
        self._files.start()

    def _download(self, name, text="new"):
        path = self.downloads / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_preview_suggests_folder_and_moves_nothing(self):
        self._patch_share()
        source = self._download("report.pdf", "hello")
        rows = downloads_inbox.preview()
        self.assertEqual(1, len(rows))
        self.assertTrue(rows[0]["ok"])
        self.assertEqual("report.pdf", rows[0]["destination_name"])
        self.assertEqual((self.share / "Documents").resolve(),
                         Path(rows[0]["target_folder"]).resolve())
        self.assertTrue(source.exists())
        self.assertFalse((self.share / "Documents" / "report.pdf").exists())

    def test_move_happens_and_receipt_undo_moves_it_back(self):
        self._patch_share()
        source = self._download("notes.txt", "content")
        row = downloads_inbox.preview()[0]
        ok, message = downloads_inbox.apply_download(row)
        self.assertTrue(ok, message)
        moved = self.share / "Documents" / "notes.txt"
        self.assertFalse(source.exists())
        self.assertEqual("content", moved.read_text(encoding="utf-8"))
        undone, detail = receipts.undo_last()
        self.assertTrue(undone, detail)
        self.assertTrue(source.exists())
        self.assertFalse(moved.exists())

    def test_name_clash_gets_a_numbered_name_never_an_overwrite(self):
        self._patch_share()
        folder = self.share / "Documents"
        folder.mkdir()
        (folder / "report.pdf").write_text("old", encoding="utf-8")
        self._download("report.pdf", "new")
        row = downloads_inbox.preview()[0]
        self.assertEqual("report-2.pdf", row["destination_name"])
        ok, message = downloads_inbox.apply_download(row)
        self.assertTrue(ok, message)
        self.assertEqual("old", (folder / "report.pdf").read_text(encoding="utf-8"))
        self.assertEqual("new", (folder / "report-2.pdf").read_text(encoding="utf-8"))

    def test_unknown_file_type_is_suggested_into_other(self):
        self._patch_share()
        self._download("mystery.xyz", "data")
        row = downloads_inbox.preview()[0]
        self.assertTrue(row["ok"])
        self.assertEqual("other", row["kind"])
        self.assertEqual((self.share / "Other").resolve(),
                         Path(row["target_folder"]).resolve())
        ok, message = downloads_inbox.apply_download(row)
        self.assertTrue(ok, message)
        self.assertTrue((self.share / "Other" / "mystery.xyz").exists())

    def test_locked_file_fails_cleanly_and_stays_in_downloads(self):
        self._patch_share()
        source = self._download("notes.txt", "content")
        row = downloads_inbox.preview()[0]
        with mock.patch.object(downloads_inbox.shutil, "move",
                               side_effect=PermissionError("locked")):
            ok, message = downloads_inbox.apply_download(row)
        self.assertFalse(ok)
        self.assertIn("locked", message)
        self.assertTrue(source.exists())
        self.assertIsNone(receipts.latest(),
                         "a failed move must not leave its receipt behind")

    def test_missing_downloads_folder_is_reported_not_raised(self):
        missing = self.root / "NoSuchDownloads"
        with mock.patch.dict(os.environ, {"VAVE_DOWNLOADS_DIR": str(missing)}):
            self.assertEqual([], downloads_inbox.preview())
            self.assertIn("No Downloads folder", downloads_inbox.preview_message())

    def test_move_outside_shared_folder_is_refused(self):
        self._patch_share()
        outside = self.root / "Outside"
        outside.mkdir()
        self._download("report.pdf", "secret")
        with mock.patch.object(
                downloads_inbox, "get_setting",
                side_effect=lambda key, default=None: (
                    {"documents": str(outside)}
                    if key == "downloads_inbox_folders" else default)):
            row = downloads_inbox.preview()[0]
        self.assertFalse(row["ok"])
        self.assertIn("outside", row["reason"].lower())
        ok, message = downloads_inbox.apply_download(row)
        self.assertFalse(ok)
        self.assertFalse((outside / "report.pdf").exists())

    def test_voice_preview_speaks_and_moves_nothing(self):
        self._patch_share()
        source = self._download("report.pdf", "hello")
        with mock.patch("assistant.speech.speak") as speak:
            handled = downloads_inbox.handle_downloads_command(
                "preview my downloads")
        self.assertTrue(handled)
        self.assertIn("report.pdf", speak.call_args.args[0])
        self.assertTrue(source.exists())

    def test_voice_sort_asks_yes_first_and_denial_moves_nothing(self):
        self._patch_share()
        source = self._download("report.pdf", "hello")
        with mock.patch.object(downloads_inbox, "_confirm_move",
                               return_value=False) as asked:
            with mock.patch("assistant.speech.speak") as speak:
                handled = downloads_inbox.handle_downloads_command(
                    "sort my downloads")
        self.assertTrue(handled)
        self.assertTrue(asked.called)
        self.assertIn("Nothing moved", speak.call_args.args[0])
        self.assertTrue(source.exists())

    def test_clean_up_my_downloads_is_recognised(self):
        self._patch_share()
        source = self._download("report.pdf", "hello")
        with mock.patch.object(downloads_inbox, "_confirm_move",
                               return_value=False) as asked:
            with mock.patch("assistant.speech.speak"):
                handled = downloads_inbox.handle_downloads_command(
                    "clean up my downloads")
        self.assertTrue(handled)
        self.assertTrue(asked.called)
        self.assertTrue(source.exists())
        self.assertFalse(downloads_inbox.handle_downloads_command(
            "what are downloads"))

    def test_voice_sort_with_yes_moves_the_files(self):
        self._patch_share()
        source = self._download("report.pdf", "hello")
        with mock.patch.object(downloads_inbox, "_confirm_move",
                               return_value=True):
            with mock.patch("assistant.speech.speak") as speak:
                handled = downloads_inbox.handle_downloads_command(
                    "sort my downloads")
        self.assertTrue(handled)
        self.assertIn("Moved 1", speak.call_args.args[0])
        self.assertFalse(source.exists())
        self.assertTrue((self.share / "Documents" / "report.pdf").exists())


if __name__ == "__main__":
    unittest.main()
