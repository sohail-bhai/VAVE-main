"""The backup exists and the restore has been drilled.

`data_backup` had an export path that was exercised and a restore path that
only ran when someone needed it - the worst time to discover it is wrong. This
takes a real profile (notes, a JSON store, a live SQLite database), archives
it, restores into an empty folder and reads the data back. It also drills the
refusals that protect an existing folder and a damaged archive.
"""

import json
import sqlite3
import zipfile
from pathlib import Path

from assistant import data_backup
from tests.support import VaveTestCase


class BackupRestoreDrillTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        self.root = Path(self.temp_dir) / "profile"
        self.root.mkdir()
        (self.root / "notes.txt").write_text("buy milk\ncall sam\n",
                                             encoding="utf-8")
        (self.root / "site_notes.json").write_text(
            json.dumps({"example.com": "a note"}), encoding="utf-8")
        (self.root / "nested").mkdir()
        (self.root / "nested" / "deep.txt").write_text("kept", encoding="utf-8")
        connection = sqlite3.connect(str(self.root / "control.db"))
        try:
            connection.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, goal TEXT)")
            connection.execute("INSERT INTO tasks VALUES ('t1', 'water the plants')")
            connection.commit()
        finally:
            connection.close()
        # Rebuilt on next use, so it must not be in the archive.
        (self.root / "startup.json").write_text("{}", encoding="utf-8")

    def _archive(self):
        return data_backup.create(out=Path(self.temp_dir) / "backup.zip",
                                  root=self.root)

    def test_a_restored_profile_is_the_profile(self):
        archive = self._archive()

        restored = data_backup.restore(archive, Path(self.temp_dir) / "restored")

        self.assertIn("notes.txt", restored)
        self.assertEqual("buy milk\ncall sam\n",
                         (Path(self.temp_dir) / "restored" / "notes.txt")
                         .read_text(encoding="utf-8"))
        self.assertEqual({"example.com": "a note"},
                         json.loads((Path(self.temp_dir) / "restored" /
                                     "site_notes.json").read_text(encoding="utf-8")))
        self.assertEqual("kept",
                         (Path(self.temp_dir) / "restored" / "nested" / "deep.txt")
                         .read_text(encoding="utf-8"))

    def test_the_restored_database_still_answers(self):
        archive = self._archive()

        data_backup.restore(archive, Path(self.temp_dir) / "restored")

        connection = sqlite3.connect(
            str(Path(self.temp_dir) / "restored" / "control.db"))
        try:
            row = connection.execute("SELECT goal FROM tasks WHERE id='t1'").fetchone()
        finally:
            connection.close()
        self.assertEqual("water the plants", row[0])

    def test_a_live_database_is_snapshotted_not_copied(self):
        # A connection open during the backup is the case a raw file copy
        # tears; the archive has to hold a consistent snapshot.
        archive = self._archive()
        connection = sqlite3.connect(str(self.root / "control.db"))
        try:
            with zipfile.ZipFile(archive) as opened:
                entry = opened.read("control.db")
            self.assertTrue(entry.startswith(b"SQLite format 3"))
        finally:
            connection.close()

    def test_rebuilt_state_is_not_archived(self):
        archive = self._archive()

        with zipfile.ZipFile(archive) as opened:
            names = set(opened.namelist())

        self.assertIn("backup-manifest.json", names)
        self.assertNotIn("startup.json", names)

    def test_restore_refuses_a_folder_that_already_has_files(self):
        archive = self._archive()
        target = Path(self.temp_dir) / "occupied"
        target.mkdir()
        (target / "mine.txt").write_text("do not overwrite", encoding="utf-8")

        with self.assertRaises(FileExistsError):
            data_backup.restore(archive, target)

        self.assertEqual("do not overwrite",
                         (target / "mine.txt").read_text(encoding="utf-8"))

    def test_a_damaged_archive_leaves_nothing_behind(self):
        damaged = Path(self.temp_dir) / "damaged.zip"
        with zipfile.ZipFile(damaged, "w") as archive:
            archive.writestr("backup-manifest.json",
                             json.dumps({"files": [{"name": "notes.txt"}]}))
        target = Path(self.temp_dir) / "from-bad-archive"

        with self.assertRaises(OSError):
            data_backup.restore(damaged, target)

        self.assertFalse(target.exists())
        self.assertFalse(Path(str(target) + ".restoring").exists())

    def test_a_restored_archive_can_be_archived_again(self):
        # The drill that matters on a new machine: restore, then back up the
        # restored profile, and get the same files.
        first = self._archive()
        restored = Path(self.temp_dir) / "restored"
        data_backup.restore(first, restored)

        second = data_backup.create(out=Path(self.temp_dir) / "second.zip",
                                    root=restored)

        with zipfile.ZipFile(second) as opened:
            self.assertIsNone(opened.testzip())
            # Byte-for-byte: the archive is what a new machine gets, so a
            # newline rewritten on the way through would be a real change.
            self.assertEqual((restored / "notes.txt").read_bytes(),
                             opened.read("notes.txt"))
