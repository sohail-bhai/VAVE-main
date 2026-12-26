"""Regression tests for RC4 create-only fallback integrity (Part 1A & 1B).

Covers edge cases in ``assistant.tasks_files._publish_create_only`` and
``_atomic_write_bytes`` when ``os.link`` is unsupported and the ``O_CREAT|O_EXCL``
fallback executes:

1. Temporary staging file cleanup on successful ``O_EXCL`` fallback (without
   touching unrelated files).
2. Ownership-safe rollback when destination ``fsync`` or write fails inside the
   ``O_EXCL`` fallback.
3. Preservation of concurrently replaced destination files with an explicit
   ``Uncertain publication`` error.
4. Explicit ``Uncertain publication`` error when inode identity cannot be verified.
"""

from __future__ import annotations

import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import tasks_files


class CreateOnlyFallbackIntegrityTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_enotsup_fallback_cleans_staging_tmp_and_keeps_unrelated_files(self):
        dest = self.root / "created.txt"
        unrelated = self.root / "keep.tmp"
        unrelated.write_text("unrelated", encoding="utf-8")

        enotsup = getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)
        with mock.patch("os.link", side_effect=OSError(enotsup, "hard links unsupported")):
            tasks_files._atomic_write_bytes(dest, b"payload", overwrite=False)

        self.assertEqual(b"payload", dest.read_bytes())
        self.assertEqual(["created.txt", "keep.tmp"], sorted(p.name for p in self.root.iterdir()))
        self.assertEqual("unrelated", unrelated.read_text(encoding="utf-8"))

    def test_attribute_error_fallback_cleans_staging_tmp(self):
        dest = self.root / "attr.txt"
        with mock.patch("os.link", side_effect=AttributeError("no link")):
            tasks_files._atomic_write_bytes(dest, b"hello", overwrite=False)
        self.assertEqual(b"hello", dest.read_bytes())
        self.assertEqual(["attr.txt"], [p.name for p in self.root.iterdir()])

    def test_failed_destination_fsync_rolls_back_partial_file(self):
        dest = self.root / "partial.txt"
        enotsup = getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)
        real_fsync = tasks_files._fsync_file
        calls = {"count": 0}

        def _fail_second_fsync(handle):
            calls["count"] += 1
            if calls["count"] == 1:
                return real_fsync(handle)
            raise OSError(errno.EIO, "destination fsync failed")

        with mock.patch("os.link", side_effect=OSError(enotsup, "unsupported")), \
                mock.patch.object(tasks_files, "_fsync_file", side_effect=_fail_second_fsync):
            with self.assertRaises(OSError) as ctx:
                tasks_files._atomic_write_bytes(dest, b"incomplete", overwrite=False)

        self.assertEqual(errno.EIO, ctx.exception.errno)
        self.assertEqual(2, calls["count"])
        self.assertFalse(dest.exists())
        self.assertEqual([], list(self.root.iterdir()))

    def test_failed_destination_fsync_does_not_delete_concurrent_replacement(self):
        dest = self.root / "replaced.txt"
        enotsup = getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)
        real_fsync = tasks_files._fsync_file
        real_stat = os.stat
        calls = {"count": 0, "swapped": False}

        def _fail_second_fsync(handle):
            calls["count"] += 1
            if calls["count"] == 1:
                return real_fsync(handle)
            raise OSError(errno.ENOSPC, "disk full")

        def _swap_before_rollback_stat(path, *args, **kwargs):
            # Runs after the failed fd is closed (NTFS allows replace now),
            # simulating another actor replacing dest before rollback checks identity.
            if not calls["swapped"] and Path(path) == dest and calls["count"] >= 2:
                calls["swapped"] = True
                other = self.root / "other_actor.tmp"
                other.write_bytes(b"concurrent-owner-data")
                os.replace(other, dest)
            return real_stat(path, *args, **kwargs)

        with mock.patch("os.link", side_effect=OSError(enotsup, "unsupported")), \
                mock.patch.object(tasks_files, "_fsync_file", side_effect=_fail_second_fsync), \
                mock.patch("os.stat", side_effect=_swap_before_rollback_stat):
            with self.assertRaises(RuntimeError) as ctx:
                tasks_files._atomic_write_bytes(dest, b"stale", overwrite=False)

        self.assertTrue(calls["swapped"])
        self.assertIn("Uncertain publication", str(ctx.exception))
        self.assertEqual(b"concurrent-owner-data", dest.read_bytes())
        self.assertEqual(["replaced.txt"], [p.name for p in self.root.iterdir()])

    def test_failed_fallback_with_unverifiable_inode_reports_uncertainty(self):
        dest = self.root / "noino.txt"
        enotsup = getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)
        real_fsync = tasks_files._fsync_file
        calls = {"count": 0}

        def _fail_second_fsync(handle):
            calls["count"] += 1
            if calls["count"] == 1:
                return real_fsync(handle)
            raise OSError(errno.EIO, "io failure")

        fake_stat = mock.Mock(st_ino=0, st_dev=1)
        with mock.patch("os.link", side_effect=OSError(enotsup, "unsupported")), \
                mock.patch("os.fstat", return_value=fake_stat), \
                mock.patch.object(tasks_files, "_fsync_file", side_effect=_fail_second_fsync):
            with self.assertRaises(RuntimeError) as ctx:
                tasks_files._atomic_write_bytes(dest, b"maybe-written", overwrite=False)

        self.assertIn("Uncertain publication", str(ctx.exception))
        # Must NOT unlink a file whose ownership could not be verified.
        self.assertTrue(dest.exists())


if __name__ == "__main__":
    unittest.main()
