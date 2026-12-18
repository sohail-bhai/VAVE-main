"""A backup is published only after it verifies; the last good one stays readable."""

import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from assistant import approvals, data_backup
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


class BackupPublishTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.root = Path(self._dir.name) / "data"
        self.root.mkdir()
        (self.root / "notes.txt").write_text("keep me", encoding="utf-8")
        with contextlib.closing(sqlite3.connect(str(self.root / "journal.db"))) as db:
            db.execute("create table entries (text)")
            db.execute("insert into entries values ('first day')")
            db.commit()
        self.out = Path(self._dir.name) / "archives"

    def _good_archive(self):
        return data_backup.create(out=self.out, root=self.root, keep=0)

    def test_a_failed_backup_leaves_the_last_good_archive_readable(self):
        good = self._good_archive()
        (self.root / "notes.txt").write_text("changed", encoding="utf-8")
        real_write = zipfile.ZipFile.write
        calls = {"n": 0}

        def fail_midway(archive, filename, arcname=None, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] > 1:
                raise OSError("disk went away")
            return real_write(archive, filename, arcname, *args, **kwargs)

        with mock.patch.object(zipfile.ZipFile, "write", fail_midway):
            with self.assertRaises(OSError):
                data_backup.create(out=self.out, root=self.root, keep=0)

        with zipfile.ZipFile(good) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual("keep me", archive.read("notes.txt").decode("utf-8"))
        self.assertEqual([good.name], sorted(p.name for p in self.out.glob("data-*.zip")))

    def test_an_archive_that_does_not_verify_is_never_published(self):
        with mock.patch.object(zipfile.ZipFile, "testzip", return_value="notes.txt"):
            with self.assertRaises(OSError):
                data_backup.create(out=self.out, root=self.root, keep=0)

        self.assertEqual([], list(self.out.glob("data-*.zip")))
        self.assertEqual([], list(self.out.glob("*.partial")))

    def test_a_damaged_newest_archive_does_not_push_out_a_good_one(self):
        good = self._good_archive()
        with mock.patch.object(zipfile.ZipFile, "testzip", return_value="journal.db"):
            with self.assertRaises(OSError):
                data_backup.create(out=self.out, root=self.root, keep=1)

        self.assertTrue(good.exists())

    def test_a_store_that_cannot_be_snapshotted_fails_and_is_named(self):
        good = self._good_archive()
        (self.root / "journal.db").write_bytes(b"this is not sqlite" * 100)

        with self.assertRaises(OSError) as raised:
            data_backup.create(out=self.out, root=self.root, keep=0)

        self.assertIn("journal.db", str(raised.exception))
        self.assertTrue(good.exists())
        self.assertEqual([], list(self.out.glob("*.partial")))

    def test_a_truncated_archive_is_never_published(self):
        real_write_archive = data_backup._write_archive

        def truncated_write(partial, root):
            real_write_archive(partial, root)
            data = partial.read_bytes()
            partial.write_bytes(data[: len(data) // 2])

        with mock.patch.object(data_backup, "_write_archive", truncated_write):
            with self.assertRaises(OSError):
                data_backup.create(out=self.out, root=self.root, keep=0)

        self.assertEqual([], list(self.out.glob("data-*.zip")))
        self.assertEqual([], list(self.out.glob("*.partial")))

    def test_an_unwritable_destination_fails_without_touching_the_good_archive(self):
        good = self._good_archive()
        blocker = Path(self._dir.name) / "blocker"
        blocker.write_text("a file, not a folder", encoding="utf-8")

        with self.assertRaises(OSError):
            data_backup.create(out=blocker / "archives", root=self.root, keep=0)

        self.assertTrue(good.exists())

    def test_a_live_writer_with_an_open_transaction_is_not_captured(self):
        writer = sqlite3.connect(str(self.root / "journal.db"))
        self.addCleanup(writer.close)
        writer.execute("insert into entries values ('uncommitted')")

        archive_path = self._good_archive()
        writer.rollback()

        with tempfile.TemporaryDirectory() as scratch:
            with zipfile.ZipFile(archive_path) as archive:
                archive.extract("journal.db", scratch)
            with contextlib.closing(sqlite3.connect(str(Path(scratch) / "journal.db"))) as db:
                self.assertEqual([("first day",)], db.execute("select text from entries").fetchall())

    def _add_control_state(self):
        """Synthetic tasks, a permission, a vault entry and an approval in self.root."""
        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": str(self.root)}):
            plane = ControlPlane(store=ControlStore(self.root / "control.db"))
            try:
                task = plane.create_task("file the quarterly report")
                plane.grant("data/report.txt", ["read"], task_id=task.id)
                plane.secrets.put("mail_password", "hunter2")
            finally:
                plane.close()
            approvals.record("voice wants to run write_file with {'path': 'data/x.txt'}.",
                             "voice", "save the file")

    def test_restore_into_a_new_profile_brings_back_everything_and_it_opens(self):
        self._add_control_state()
        archive_path = self._good_archive()
        new_profile = Path(self._dir.name) / "restored" / "data"

        files = data_backup.restore(archive_path, new_profile)

        self.assertLessEqual({"notes.txt", "journal.db", "control.db",
                              "pending_approvals.json"}, set(files))
        # Phase 2G D6/L8: the vault key and vault rows stay out of an
        # ordinary archive; credentials recover from secrets_backup only.
        self.assertNotIn("secret.key", files)
        self.assertEqual("keep me", (new_profile / "notes.txt").read_text(encoding="utf-8"))
        with contextlib.closing(sqlite3.connect(str(new_profile / "control.db"))) as db:
            self.assertEqual([], db.execute("select name from secrets").fetchall())
        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": str(new_profile)}):
            plane = ControlPlane(store=ControlStore(new_profile / "control.db"))
            try:
                self.assertIn("file the quarterly report",
                              [task.goal for task in plane.list_tasks()])
                self.assertIn("data/report.txt",
                              [perm.resource for perm in plane.list_permissions()])
            finally:
                plane.close()
            self.assertTrue(any("write_file" in entry["action"] for entry in approvals.entries()))
        for db_name in ("journal.db", "control.db"):
            with contextlib.closing(sqlite3.connect(str(new_profile / db_name))) as db:
                self.assertEqual("ok", db.execute("pragma integrity_check").fetchone()[0])

    def test_restore_refuses_a_folder_that_already_has_files(self):
        archive_path = self._good_archive()
        target = Path(self._dir.name) / "occupied"
        target.mkdir()
        (target / "keep.txt").write_text("mine", encoding="utf-8")

        with self.assertRaises(FileExistsError):
            data_backup.restore(archive_path, target)
        self.assertEqual("mine", (target / "keep.txt").read_text(encoding="utf-8"))

    def test_restore_refuses_a_member_that_would_escape_the_folder(self):
        evil = Path(self._dir.name) / "evil.zip"
        manifest = {"files": [{"name": "../escaped.txt"}]}
        with zipfile.ZipFile(evil, "w") as archive:
            archive.writestr("backup-manifest.json", json.dumps(manifest))
            archive.writestr("../escaped.txt", "outside")
        target = Path(self._dir.name) / "restored"

        with self.assertRaisesRegex(OSError, "unsafe path"):
            data_backup.restore(evil, target)
        self.assertFalse((Path(self._dir.name) / "escaped.txt").exists())
        self.assertFalse(target.exists())

    def test_restore_refuses_a_database_that_fails_its_integrity_check(self):
        bad = Path(self._dir.name) / "bad.zip"
        manifest = {"files": [{"name": "control.db"}]}
        with zipfile.ZipFile(bad, "w") as archive:
            archive.writestr("backup-manifest.json", json.dumps(manifest))
            archive.writestr("control.db", b"this is not a database" * 100)
        target = Path(self._dir.name) / "restored"

        with self.assertRaisesRegex(OSError, "control.db failed its integrity check"):
            data_backup.restore(bad, target)
        self.assertFalse(target.exists())

    def test_a_truncated_archive_is_not_restored(self):
        good = self._good_archive()
        cut = Path(self._dir.name) / "cut.zip"
        cut.write_bytes(good.read_bytes()[: good.stat().st_size // 2])
        target = Path(self._dir.name) / "restored"

        with self.assertRaises((OSError, zipfile.BadZipFile)):
            data_backup.restore(cut, target)
        self.assertFalse(target.exists())

    def test_the_vault_key_is_not_archived_and_the_note_says_so(self):
        (self.root / "secret.key").write_bytes(b"k" * 44)
        (self.root / "browser_profile").mkdir()
        (self.root / "browser_profile" / "Cookies").write_text("cookie", encoding="utf-8")
        (self.root / "token.json").write_text("{\"token\": \"legacy\"}", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = data_backup.main(["--out", str(self.out), "--root", str(self.root), "--keep", "0"])
        self.assertEqual(0, code)
        with zipfile.ZipFile(next(self.out.glob("data-*.zip"))) as archive:
            names = set(archive.namelist())
        self.assertNotIn("secret.key", names)
        self.assertNotIn("token.json", names)
        self.assertFalse(any(name.startswith("browser_profile/") for name in names))
        self.assertIn("secrets_backup", out.getvalue())


if __name__ == "__main__":
    unittest.main()
