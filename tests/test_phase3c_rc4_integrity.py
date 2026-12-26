"""RC4 independent review regression suite (DEF-38..DEF-42 + WP-3C.5 endurance)."""

from __future__ import annotations

import errno
import io
import os
import tempfile
import threading
import time
import tracemalloc
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from assistant import (
    call_context,
    execution_result,
    files as shared_files,
    guard,
    netflix_playback,
    tasks_files,
    vision,
    workspace_start,
)
from assistant.desktop_execution import Control, DesktopBlocked
from assistant.execution_result import ActionStatus
from assistant.overwatch import engine as ow_engine
from assistant.overwatch.rules import OverwatchRule


class ConcurrentCreateOnlyTests(unittest.TestCase):
    """DEF-38: overwrite=False must never clobber a file created during staging."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_atomic_write_refuses_destination_created_during_staging(self):
        dest = self.root / "race.txt"
        real_fsync = tasks_files._fsync_file

        def _create_during_fsync(handle):
            dest.write_text("newer owner file", encoding="utf-8")
            return real_fsync(handle)

        with mock.patch.object(tasks_files, "_fsync_file", side_effect=_create_during_fsync):
            with self.assertRaises(FileExistsError):
                tasks_files._atomic_write_bytes(dest, b"stale staged write", overwrite=False)
        self.assertEqual("newer owner file", dest.read_text(encoding="utf-8"))
        self.assertEqual(["race.txt"], [p.name for p in self.root.iterdir()])

    def test_guarded_update_refuses_deleted_destination(self):
        dest = self.root / "gone.txt"
        dest.write_text("v1", encoding="utf-8")
        st = dest.stat()
        real_fsync = tasks_files._fsync_file

        def _delete_during_fsync(handle):
            dest.unlink()
            return real_fsync(handle)

        with mock.patch.object(tasks_files, "_fsync_file", side_effect=_delete_during_fsync):
            with self.assertRaises(RuntimeError):
                tasks_files._atomic_write_bytes(
                    dest, b"v2", overwrite=True, expected_mtime_ns=st.st_mtime_ns, expected_size=st.st_size
                )
        self.assertFalse(dest.exists())

    def test_save_upload_create_only_retries_on_concurrent_collision(self):
        share = self.root / "Shared"
        share.mkdir()
        real_pub = shared_files._publish_create_only
        first_seen = {"flag": False}

        def _collide_once(tmp_name, target_path, data=None):
            if not first_seen["flag"]:
                first_seen["flag"] = True
                Path(target_path).write_bytes(b"existing concurrent upload")
            return real_pub(tmp_name, target_path, data=data)

        with mock.patch.object(shared_files, "shares", return_value=[share.resolve()]), \
                mock.patch.object(shared_files, "_publish_create_only", side_effect=_collide_once):
            entry = shared_files.save_upload("Shared", "pic.bin", io.BytesIO(b"mine"), overwrite=False)
        self.assertEqual(b"existing concurrent upload", (share / "pic.bin").read_bytes())
        self.assertEqual(b"mine", Path(entry["path"]).read_bytes())
        self.assertNotEqual("pic.bin", entry["name"])

    def test_compress_to_zip_overwrite_false_refuses_concurrent_archive(self):
        src = self.root / "note.txt"
        src.write_text("hello", encoding="utf-8")
        dest = self.root / "note.zip"
        real_fsync = tasks_files._fsync_file

        def _create_zip_midway(handle):
            dest.write_bytes(b"newer archive")
            return real_fsync(handle)

        with mock.patch.object(tasks_files, "_fsync_file", side_effect=_create_zip_midway):
            res = tasks_files.compress_to_zip(str(src), str(dest), overwrite=False)
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("compress_to_zip", res).status)
        self.assertEqual(b"newer archive", dest.read_bytes())


class CrossVolumeMoveIntegrityTests(unittest.TestCase):
    """DEF-39: equal-length source edits and dir additions must preserve originals."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.share = Path(self._tmp.name) / "Shared"
        self.share.mkdir()
        self.addCleanup(self._tmp.cleanup)

    def _xdev_stat(self, real_stat, marker):
        def _fake(p, *args, **kwargs):
            st = real_stat(p, *args, **kwargs)
            fake_dev = 1 if marker in str(p) else 2
            return types.SimpleNamespace(
                st_dev=fake_dev, st_ino=st.st_ino, st_size=st.st_size,
                st_mode=st.st_mode, st_mtime=st.st_mtime, st_mtime_ns=st.st_mtime_ns,
                st_atime=st.st_atime, st_atime_ns=st.st_atime_ns,
            )
        return _fake

    def test_equal_length_edit_during_cross_volume_move_preserves_source(self):
        src = self.share / "data.txt"
        src.write_text("old", encoding="utf-8")
        dest = self.share / "moved.txt"
        real_stat = os.stat
        real_fsync = shared_files._fsync_file

        def _edit_equal_length(handle):
            # Exactly same byte length (3 bytes) as "old"!
            src.write_text("new", encoding="utf-8")
            return real_fsync(handle)

        with mock.patch.object(shared_files, "shares", return_value=[self.share.resolve()]), \
                mock.patch("assistant.files.os.stat", side_effect=self._xdev_stat(real_stat, "data.txt")), \
                mock.patch.object(shared_files, "_fsync_file", side_effect=_edit_equal_length):
            with self.assertRaises(shared_files.FileAccessError):
                shared_files.move("Shared/data.txt", "Shared/moved.txt")
        self.assertEqual("new", src.read_text(encoding="utf-8"))
        self.assertFalse(dest.exists())

    def test_directory_move_with_new_entry_added_preserves_source(self):
        src_dir = self.share / "folder_a"
        src_dir.mkdir()
        (src_dir / "one.txt").write_text("1", encoding="utf-8")
        real_stat = os.stat
        real_copytree = shared_files.shutil.copytree

        def _add_entry_during_copy(s, d, *args, **kwargs):
            out = real_copytree(s, d, *args, **kwargs)
            (src_dir / "two.txt").write_text("2", encoding="utf-8")
            return out

        with mock.patch.object(shared_files, "shares", return_value=[self.share.resolve()]), \
                mock.patch("assistant.files.os.stat", side_effect=self._xdev_stat(real_stat, "folder_a")), \
                mock.patch.object(shared_files.shutil, "copytree", side_effect=_add_entry_during_copy):
            with self.assertRaises(shared_files.FileAccessError):
                shared_files.move("Shared/folder_a", "Shared/folder_b")
        self.assertTrue((src_dir / "two.txt").exists())
        self.assertFalse((self.share / "folder_b").exists())


class ArchiveCollisionAndFsyncTests(unittest.TestCase):
    """DEF-40 & DEF-41: zip collisions, skipped protected count, and strict fsync."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_zip_source_collisions_refused(self):
        existing_zip = self.root / "doc.zip"
        with zipfile.ZipFile(existing_zip, "w") as zf:
            zf.writestr("inner.txt", "original")
        orig_bytes = existing_zip.read_bytes()

        res1 = tasks_files.compress_to_zip(str(existing_zip))
        self.assertIn("already a .zip", res1)
        self.assertEqual(orig_bytes, existing_zip.read_bytes())

        res2 = tasks_files.compress_to_zip(str(existing_zip), str(existing_zip))
        self.assertIn("cannot be the same", res2)
        self.assertEqual(orig_bytes, existing_zip.read_bytes())

        folder = self.root / "proj"
        folder.mkdir()
        (folder / "a.txt").write_text("alpha", encoding="utf-8")
        res3 = tasks_files.compress_to_zip(str(folder), str(folder / "nested.zip"))
        self.assertIn("cannot be inside source folder", res3)
        self.assertFalse((folder / "nested.zip").exists())

    def test_zip_reports_skipped_protected_entries(self):
        folder = self.root / "mixed"
        folder.mkdir()
        (folder / "ok.txt").write_text("keep", encoding="utf-8")
        (folder / "secret.env").write_text("TOKEN=1", encoding="utf-8")

        def _fake_protected(path):
            return "env secret" if str(path).endswith("secret.env") else None

        out_zip = self.root / "mixed.zip"
        with mock.patch.object(guard, "is_protected_read_path", side_effect=_fake_protected):
            res = tasks_files.compress_to_zip(str(folder), str(out_zip))
        self.assertIn("skipped 1 protected", res)
        with zipfile.ZipFile(out_zip, "r") as zf:
            self.assertTrue(any(n.endswith("ok.txt") for n in zf.namelist()))
            self.assertFalse(any(n.endswith("secret.env") for n in zf.namelist()))

    def test_fsync_distinguishes_unsupported_vs_real_io_errors(self):
        target = self.root / "safe.txt"
        target.write_text("keep-me", encoding="utf-8")

        # Genuine I/O errors (EIO, ENOSPC, EROFS) MUST fail and preserve original.
        for code in (errno.EIO, errno.ENOSPC, errno.EROFS):
            with self.subTest(code=code):
                with mock.patch("os.fsync", side_effect=OSError(code, "storage error")):
                    res = tasks_files.write_file(str(target), "new-data")
                self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("write_file", res).status)
                self.assertEqual("keep-me", target.read_text(encoding="utf-8"))
                self.assertEqual(["safe.txt"], [p.name for p in self.root.iterdir()])

        # Explicitly unsupported errno (EINVAL/ENOSYS) logs debug and proceeds without claiming durability.
        with mock.patch("os.fsync", side_effect=OSError(errno.EINVAL, "not supported")):
            res_ok = tasks_files.write_file(str(target), "updated")
        self.assertIn("Successfully wrote", res_ok)
        self.assertEqual("updated", target.read_text(encoding="utf-8"))


class VisionScopeTighteningTests(unittest.TestCase):
    """DEF-42: region + active_window=True must never dump full UIA document."""

    def test_region_plus_active_window_stays_pixel_scoped(self):
        fake_auto = types.SimpleNamespace(
            ControlType=types.SimpleNamespace(DocumentControl=2, EditControl=3),
            GetForegroundControl=lambda: types.SimpleNamespace(Name="Editor"),
            WalkControl=lambda win, maxDepth=6: [(types.SimpleNamespace(
                ControlType=2, ClassName="Edit",
                GetTextPattern=lambda: types.SimpleNamespace(DocumentRange=types.SimpleNamespace(GetText=lambda n: "FULL_DOC_SECRET")),
            ), 1)],
        )
        with mock.patch.object(vision, "_find_tesseract", return_value=None), \
                mock.patch.dict("sys.modules", {"uiautomation": fake_auto}), \
                mock.patch.object(vision, "ocr_screen", return_value=[("SUBREGION_ONLY", [(0, 0), (10, 0), (10, 10), (0, 10)], 0.99)]):
            out = vision.read_screen_text(region=(10, 10, 100, 50), active_window=True)
        self.assertEqual("SUBREGION_ONLY", out)
        self.assertNotIn("FULL_DOC_SECRET", out)

    def test_active_window_switch_mid_read_discards_stale_text(self):
        fake_auto = types.SimpleNamespace(
            ControlType=types.SimpleNamespace(DocumentControl=2, EditControl=3),
            GetForegroundControl=lambda: types.SimpleNamespace(Name="Editor"),
            WalkControl=lambda win, maxDepth=6: [(types.SimpleNamespace(
                ControlType=2, ClassName="Edit",
                GetTextPattern=lambda: types.SimpleNamespace(DocumentRange=types.SimpleNamespace(GetText=lambda n: "SWITCHED_SECRET")),
            ), 1)],
        )
        with mock.patch.object(vision, "_find_tesseract", return_value=None), \
                mock.patch("assistant.system_tasks._foreground_window_bounds", return_value=(0, 0, 500, 400)), \
                mock.patch("assistant.desktop_execution.foreground_handle", side_effect=[111, 222]), \
                mock.patch.dict("sys.modules", {"uiautomation": fake_auto}):
            out = vision.read_screen_text(active_window=True)
        self.assertEqual("", out)


class OverwatchEnduranceAndGenerationTests(unittest.TestCase):
    """Part 3A/3B: strict _active, generation fences, endurance measurements."""

    def test_inactive_stopped_and_stale_generation_cannot_click(self):
        eng = ow_engine.OverwatchEngine()
        rule = OverwatchRule("Submit", auto_click=True, require_focus=False, pattern="exact")
        ctrl = mock.MagicMock()
        ctrl.IsOffscreen = False
        ctrl.IsEnabled = True
        el = {"name": "Submit", "runtime_id": (1, 2), "control": ctrl}

        # Inactive by default — must NOT click.
        with mock.patch.object(guard, "call") as gcall:
            eng._handle_match(el, rule)
        gcall.assert_not_called()

        # Start session (gen=1), then stop (gen=2) and restart (gen=3).
        with mock.patch.object(ow_engine, "scan_windows", return_value=[]), \
                mock.patch.object(ow_engine, "get_setting", return_value={"scan_interval": 0.25, "rules": []}):
            self.assertTrue(eng.start())
            old_gen = eng._generation
            eng.stop()
            self.assertTrue(eng.start())
            try:
                # Stale worker carrying old_gen MUST be dropped!
                with mock.patch.object(guard, "call") as gcall:
                    eng._handle_match(el, rule, generation=old_gen)
                gcall.assert_not_called()
                self.assertGreaterEqual(eng.status()["stats"]["stale_worker_drops"], 1)
            finally:
                eng.stop()

    def test_endurance_cycles_concurrent_starts_exceptions_and_bounds(self):
        eng = ow_engine.OverwatchEngine()
        calls = {"n": 0}
        def _flaky_scan(max_z_order=3):
            calls["n"] += 1
            if calls["n"] % 3 == 0:
                raise RuntimeError("transient uia error")
            return [{"name": f"El-{calls['n']}", "runtime_id": (calls["n"],), "control": None}]

        tracemalloc.start()
        t_cpu0 = time.process_time()
        shutdowns = []
        with mock.patch.object(ow_engine, "scan_windows", side_effect=_flaky_scan), \
                mock.patch.object(ow_engine, "get_setting", return_value={"scan_interval": 0.25, "rules": []}):
            for _cycle in range(5):
                starts = []
                threads = [threading.Thread(target=lambda: starts.append(eng.start())) for _ in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=2.0)
                self.assertEqual(1, sum(1 for s in starts if s))
                time.sleep(0.35)
                ts = time.perf_counter()
                self.assertTrue(eng.stop())
                shutdowns.append((time.perf_counter() - ts) * 1000.0)
                self.assertFalse(eng.status()["running"])
        cpu_ms = (time.process_time() - t_cpu0) * 1000.0
        cur_b, peak_b = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        st = eng.status()
        self.assertLessEqual(st["tracked_clicks"], ow_engine.MAX_TRACKED_IDS)
        self.assertLess(max(shutdowns), 2000.0)
        self.assertLess(peak_b, 5 * 1024 * 1024)
        self.assertGreaterEqual(st["stats"]["scans"], 1)
        self.assertGreaterEqual(cpu_ms, 0.0)


class WorkspaceAndNetflixRecoveryTests(unittest.TestCase):
    """Part 3C/3D: vanished skip_completed path + Netflix failure branches."""

    def test_skip_completed_does_not_suppress_vanished_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            gone = Path(tmp) / "deleted.md"
            spec = {"work": {"notes": str(gone)}}
            with mock.patch.object(workspace_start, "workspaces", return_value=spec), \
                    mock.patch.object(guard, "call", side_effect=lambda fn, **kw: fn()):
                res = workspace_start.run_workspace("work", skip_completed={"the notes"})
            self.assertFalse(res[0]["ok"])
            self.assertIn("not found", res[0]["detail"].lower())

    def test_netflix_unavailable_profile_and_failed_navigation_block(self):
        fake_exec = mock.MagicMock()
        fake_exec.blocked.side_effect = lambda msg: DesktopBlocked(msg)
        fake_exec.observe.return_value = [Control("Guest", "Button", (10, 10))]
        with self.assertRaises(DesktopBlocked):
            netflix_playback.open_profile(fake_exec, "NonexistentProfile")

        fake_exec.choose.return_value = types.SimpleNamespace(status="failed", controls=[])
        with self.assertRaises(DesktopBlocked):
            netflix_playback.play_after_profile(fake_exec, [Control("Movies", "Button", (10, 10))], "play Any")


if __name__ == "__main__":
    unittest.main()
