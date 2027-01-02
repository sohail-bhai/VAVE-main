"""WP-3F.4 reliability re-audit — failing-first regression suite.

Covers real confirmed defects:
- DEF-78: data_backup secret exclusion (token_*.json, client_secret*.json, .env, *.pem, *.key),
          SQLite snapshot temp-path collision across subdirs, .sqlite3 integrity check,
          and ZIP symlink / dir handling on restore().
- DEF-79: chat_memory & site_memory silently downgrading future schema_version=2
          (or fractional 1.5 / renamed payload key) to v1.
- DEF-80: brief_push.due() failing open on future/unreadable brief_state.json,
          causing repeated daily-brief spam.
- DEF-81: store_recovery.write_versioned_json() silently truncating float 1.5 / bool.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from assistant import brief_push, chat_memory, data_backup, site_memory, store_recovery


class DataBackupHardeningTests(unittest.TestCase):
    """DEF-78: secret exclusions, subdir DB collisions, symlink/sqlite3 restore."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f4-bak-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_excludes_extra_credential_files_from_ordinary_archive(self):
        root = self.tmp / "data"
        root.mkdir()
        (root / "notes.txt").write_text("safe note", encoding="utf-8")
        for secret_name in ("token_gmail.json", "client_secret_123.json", ".env", "priv.pem", "signing.key"):
            (root / secret_name).write_text("TOP-SECRET-SYNTHETIC", encoding="utf-8")
        archive = data_backup.create(out=self.tmp / "out.zip", root=root)
        with zipfile.ZipFile(archive) as zf:
            names = set(zf.namelist())
        self.assertIn("notes.txt", names)
        for secret_name in ("token_gmail.json", "client_secret_123.json", ".env", "priv.pem", "signing.key"):
            self.assertNotIn(secret_name, names)

    def test_same_named_sqlite_dbs_in_subdirs_do_not_collide(self):
        root = self.tmp / "data"
        (root / "a").mkdir(parents=True)
        (root / "b").mkdir(parents=True)
        for sub, val in (("a", "ALPHA"), ("b", "BRAVO")):
            db = root / sub / "state.db"
            conn = sqlite3.connect(str(db))
            conn.execute("CREATE TABLE t (v TEXT)")
            conn.execute("INSERT INTO t VALUES (?)", (val,))
            conn.commit()
            conn.close()
        archive = data_backup.create(out=self.tmp / "sub.zip", root=root)
        restored = self.tmp / "restored"
        data_backup.restore(archive, restored)
        vals = {}
        for sub in ("a", "b"):
            conn = sqlite3.connect(str(restored / sub / "state.db"))
            vals[sub] = conn.execute("SELECT v FROM t").fetchone()[0]
            conn.close()
        self.assertEqual({"a": "ALPHA", "b": "BRAVO"}, vals)

    def test_restore_rejects_corrupt_sqlite3_and_symlinks(self):
        # 1. Corrupt .sqlite3 must fail integrity check.
        bad_zip = self.tmp / "corrupt_sqlite3.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("bad.sqlite3", b"not-a-sqlite-db")
            zf.writestr("backup-manifest.json", json.dumps({"files": [{"name": "bad.sqlite3", "bytes": 15}]}))
        with self.assertRaises(OSError):
            data_backup.restore(bad_zip, self.tmp / "into_bad_sq3")

        # 2. Symlink entry must be refused.
        sym_zip = self.tmp / "symlink.zip"
        with zipfile.ZipFile(sym_zip, "w") as zf:
            zi = zipfile.ZipInfo("evil_link")
            zi.create_system = 3  # Unix
            zi.external_attr = (0o120777 << 16)
            zf.writestr(zi, "/etc/passwd")
            zf.writestr("backup-manifest.json", json.dumps({"files": [{"name": "evil_link", "bytes": 11}]}))
        with self.assertRaises(OSError):
            data_backup.restore(sym_zip, self.tmp / "into_sym")


class VersionedSideStoreSchemaTests(unittest.TestCase):
    """DEF-79, DEF-80, DEF-81: chat_memory, site_memory, brief_push, write_versioned_json."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f4-rev-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_chat_memory_preserves_future_schema_v2(self):
        path = self.tmp / "chat_memory.json"
        v2 = {"schema_version": 2, "threads": {"c1": [{"role": "user", "text": "keep"}]}}
        path.write_text(json.dumps(v2), encoding="utf-8")
        with mock.patch.object(chat_memory, "DATA_PATH", str(path)):
            chat_memory.remember("c2", "user", "should not overwrite")
        after = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(v2, after)

    def test_site_memory_preserves_future_schema_v2(self):
        path = self.tmp / "site_notes.json"
        v2 = {"schema_version": 2, "entries": {"example.com": ["keep"]}}
        path.write_text(json.dumps(v2), encoding="utf-8")
        mem = site_memory.SiteMemory(path=path)
        mem.remember("https://example.org", "should not overwrite")
        after = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(v2, after)

    def test_brief_push_due_fails_closed_on_future_schema(self):
        import datetime
        state_file = self.tmp / "brief_state.json"
        state_file.write_text(json.dumps({"schema_version": 2, "state": {"last_date": "2026-01-01"}}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": str(self.tmp)}), \
             mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: True if k == "daily_brief_push_enabled" else (0 if k == "daily_brief_push_hour" else d)):
            self.assertFalse(brief_push.due(now=datetime.datetime(2027, 1, 2, 20, 0)))

    def test_write_versioned_json_rejects_float_and_bool_schema_version(self):
        target = self.tmp / "out.json"
        with self.assertRaises(ValueError):
            store_recovery.write_versioned_json(target, "items", [], schema_version=1.5)
        with self.assertRaises(ValueError):
            store_recovery.write_versioned_json(target, "items", [], schema_version=True)
        with self.assertRaises(ValueError):
            store_recovery.write_versioned_json(target, "items", [], schema_version=-1)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
