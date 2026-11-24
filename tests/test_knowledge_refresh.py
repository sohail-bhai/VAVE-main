"""Tests for knowledge folder auto-refresh: opt-in, bounded, change-driven."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import knowledge_refresh as refresh


class SignatureTests(unittest.TestCase):
    def test_signature_changes_when_a_file_is_added(self):
        with tempfile.TemporaryDirectory() as tempdir:
            folder = Path(tempdir)
            (folder / "a.md").write_text("one", encoding="utf-8")
            before = refresh.folder_signature([folder])

            (folder / "b.md").write_text("two", encoding="utf-8")
            after = refresh.folder_signature([folder])

        self.assertNotEqual(before, after)

    def test_signature_changes_when_a_file_is_edited(self):
        with tempfile.TemporaryDirectory() as tempdir:
            folder = Path(tempdir)
            path = folder / "a.txt"
            path.write_text("one", encoding="utf-8")
            before = refresh.folder_signature([folder])

            path.write_text("one and more text", encoding="utf-8")
            after = refresh.folder_signature([folder])

        self.assertNotEqual(before, after)

    def test_non_text_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as tempdir:
            folder = Path(tempdir)
            before = refresh.folder_signature([folder])
            (folder / "movie.mp4").write_bytes(b"x" * 100)
            after = refresh.folder_signature([folder])

        self.assertEqual(before, after)

    def test_build_directories_are_not_scanned(self):
        with tempfile.TemporaryDirectory() as tempdir:
            folder = Path(tempdir)
            (folder / "node_modules").mkdir()
            (folder / "node_modules" / "dep.js").write_text("code", encoding="utf-8")
            signature = refresh.folder_signature([folder])

        self.assertEqual(((str(folder), 0, 0.0, 0, False),), signature)


class RefreshPassTests(unittest.TestCase):
    def setUp(self):
        refresh.reset_state()
        refresh._indexing.clear()

    def tearDown(self):
        refresh.reset_state()
        refresh._indexing.clear()

    def test_no_folders_means_no_work(self):
        with mock.patch.object(refresh, "configured_folders", return_value=[]):
            self.assertFalse(refresh.check_once())

    def test_unchanged_folders_are_not_reindexed(self):
        folder = Path("C:/somewhere")
        with mock.patch.object(refresh, "configured_folders", return_value=[folder]), \
                mock.patch.object(refresh, "folder_signature", return_value=(("x", 1, 1.0, 1),)), \
                mock.patch.object(refresh, "index_folder") as index:
            self.assertTrue(refresh.check_once())
            self.assertFalse(refresh.check_once())
        index.assert_called_once()

    def test_changed_folders_do_get_reindexed(self):
        folder = Path("C:/somewhere")
        signatures = [("one",), ("two",)]
        with mock.patch.object(refresh, "configured_folders", return_value=[folder]), \
                mock.patch.object(refresh, "folder_signature", side_effect=signatures), \
                mock.patch.object(refresh, "index_folder",
                                  return_value={"folder": str(folder), "files": 1}), \
                mock.patch.object(refresh, "_summarise", return_value="done"):
            self.assertTrue(refresh.check_once())
            self.assertTrue(refresh.check_once())

    def test_a_busy_index_blocks_the_auto_pass(self):
        refresh._indexing.set()
        try:
            with mock.patch.object(refresh, "configured_folders", return_value=[Path("C:/x")]), \
                    mock.patch.object(refresh, "folder_signature", return_value=("a",)), \
                    mock.patch.object(refresh, "index_folder") as index:
                self.assertFalse(refresh.check_once())
            index.assert_not_called()
        finally:
            refresh._indexing.clear()

    def test_a_change_seen_during_a_busy_pass_is_retried(self):
        # The signature must not be committed while another pass owns the
        # folder, or that change would never be indexed.
        refresh._indexing.set()
        try:
            with mock.patch.object(refresh, "configured_folders",
                                   return_value=[Path("C:/x")]), \
                    mock.patch.object(refresh, "folder_signature",
                                      return_value=("busy",)):
                self.assertFalse(refresh.check_once())
        finally:
            refresh._indexing.clear()

        with mock.patch.object(refresh, "configured_folders",
                               return_value=[Path("C:/x")]), \
                mock.patch.object(refresh, "folder_signature",
                                  return_value=("busy",)), \
                mock.patch.object(refresh, "index_folder",
                                  return_value={"folder": "C:/x"}) as index, \
                mock.patch.object(refresh, "_summarise", return_value="ok"):
            self.assertTrue(refresh.check_once())
        index.assert_called_once()

    def test_a_failed_pass_is_retried(self):
        folder = Path("C:/x")
        with mock.patch.object(refresh, "configured_folders", return_value=[folder]), \
                mock.patch.object(refresh, "folder_signature", return_value=("fail",)), \
                mock.patch.object(refresh, "index_folder",
                                  side_effect=RuntimeError("vector store down")):
            self.assertFalse(refresh.check_once())

        with mock.patch.object(refresh, "configured_folders", return_value=[folder]), \
                mock.patch.object(refresh, "folder_signature", return_value=("fail",)), \
                mock.patch.object(refresh, "index_folder",
                                  return_value={"folder": str(folder)}) as index, \
                mock.patch.object(refresh, "_summarise", return_value="ok"):
            self.assertTrue(refresh.check_once())
        index.assert_called_once()


class OptInTests(unittest.TestCase):
    def test_off_by_default(self):
        with mock.patch.object(refresh, "get_setting",
                               side_effect=lambda key, default=None:
                               default if key == refresh.INTERVAL_SETTING
                               else ["C:/docs"]):
            self.assertFalse(refresh.should_run())
            self.assertFalse(refresh.start())

    def test_enabled_only_with_folders(self):
        with mock.patch.object(refresh, "get_setting",
                               side_effect=lambda key, default=None:
                               30 if key == refresh.INTERVAL_SETTING else []):
            self.assertFalse(refresh.should_run())


if __name__ == "__main__":
    unittest.main()
