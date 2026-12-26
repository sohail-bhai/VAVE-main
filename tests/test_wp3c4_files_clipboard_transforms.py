"""WP-3C.4: Isolated temp-dir behavioural tests for local/shared files,
atomic writes, data-loss prevention, clipboard integrity/history, and data transforms.

Directly exercises the 4 previously E1/UNVERIFIED WP-3C.4 tools:
  - T-070 list_directory
  - T-088 read_clipboard
  - T-094 recall_clipboard_history
  - T-142 write_clipboard (DEF-10 gap)
plus multi-step synthetic workflows and error/rollback paths.
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from assistant import (
    call_context,
    clipboard_guard,
    clipboard_history,
    execution_result,
    files as shared_files,
    system_tasks,
    tasks_files,
)
from assistant.execution_result import ActionStatus


class LocalFilesAndAtomicWriteTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_list_directory_behaviours(self):
        empty_dir = self.root / "empty"
        empty_dir.mkdir()
        self.assertEqual("Directory is empty.", tasks_files.list_directory(str(empty_dir)))

        sample = self.root / "notes.txt"
        sample.write_text("hi", encoding="utf-8")
        listing = tasks_files.list_directory(str(self.root))
        self.assertIn("notes.txt", listing)
        self.assertIn("empty", listing)

        missing = tasks_files.list_directory(str(self.root / "nope"))
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("list_directory", missing).status)

        not_dir = tasks_files.list_directory(str(sample))
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("list_directory", not_dir).status)

    def test_read_file_handles_utf8_bom_binary_bad_encoding_and_dir(self):
        bom_file = self.root / "bom.txt"
        bom_file.write_bytes("\ufeffCafé Ω".encode("utf-8"))
        self.assertEqual("Café Ω", tasks_files.read_file(str(bom_file)))

        bin_file = self.root / "data.bin"
        bin_file.write_bytes(b"PK\x03\x04\x00\x00payload")
        res_bin = tasks_files.read_file(str(bin_file))
        self.assertIn("binary", res_bin.lower())
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("read_file", res_bin).status)

        bad_utf8 = self.root / "latin.txt"
        bad_utf8.write_bytes(b"\xff\xfe\xfd")
        res_bad = tasks_files.read_file(str(bad_utf8))
        self.assertIn("utf-8", res_bad.lower())

        res_dir = tasks_files.read_file(str(self.root))
        self.assertIn("folder", res_dir.lower())
        self.assertEqual("File not found.", tasks_files.read_file(str(self.root / "missing.txt")))

    def test_write_file_atomic_preserves_original_on_failure_and_cancellation(self):
        target = self.root / "important.txt"
        target.write_text("original content", encoding="utf-8")

        # Simulate os.replace failure (e.g. locked destination / cross-device / permission error).
        with mock.patch("os.replace", side_effect=OSError("file locked")):
            res = tasks_files.write_file(str(target), "new content")
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("write_file", res).status)
        self.assertEqual("original content", target.read_text(encoding="utf-8"))
        self.assertEqual(["important.txt"], [p.name for p in self.root.iterdir()])  # no leftover .tmp

        # Cancellation before write leaves original intact.
        class _Cancelled:
            def check(self):
                raise call_context.Cancelled("stopped")

        with call_context.cancellation_scope(_Cancelled()):
            with self.assertRaises(call_context.Cancelled):
                tasks_files.write_file(str(target), "cancelled content")
        self.assertEqual("original content", target.read_text(encoding="utf-8"))

        # Folder target and None content refused cleanly.
        self.assertIn("folder", tasks_files.write_file(str(self.root), "x").lower())
        self.assertIn("none", tasks_files.write_file(str(target), None).lower())

        # Normal Unicode write succeeds and verifies size.
        ok = tasks_files.write_file(str(target), "updated Café Ω")
        self.assertIn("Successfully wrote", ok)
        self.assertEqual("updated Café Ω", target.read_text(encoding="utf-8"))

    def test_data_transforms_analyse_and_create_spreadsheet(self):
        md = self.root / "doc.md"
        md.write_text("# Intro\nShort\n\n## Details\n" + ("Line\n" * 10), encoding="utf-8")
        md_report = tasks_files.analyse_file(str(md))
        self.assertIn("Longest section: Details", md_report)

        bad_json = self.root / "broken.json"
        bad_json.write_text("{not valid json", encoding="utf-8")
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("analyse_file", tasks_files.analyse_file(str(bad_json))).status)

        csv_path = self.root / "table.csv"
        res_csv = tasks_files.create_spreadsheet(
            str(csv_path),
            [["a, b", "Café"], ["c", None]],
            headers=["col1", "col2"],
        )
        self.assertIn("Saved 2 rows x 2 columns", res_csv)
        self.assertIn("col1,col2", csv_path.read_text(encoding="utf-8"))
        self.assertIn('"a, b",Café', csv_path.read_text(encoding="utf-8"))

        # Atomic rollback on spreadsheet overwrite error.
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            err = tasks_files.create_spreadsheet(str(csv_path), [["x", "y"]])
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("create_spreadsheet", err).status)
        self.assertIn("Café", csv_path.read_text(encoding="utf-8"))
        self.assertFalse(any(p.suffix == ".tmp" for p in Path(self._tmp.name).iterdir()))

        # Shape validation.
        self.assertIn("FAILED", tasks_files.create_spreadsheet(str(csv_path), "abc"))
        self.assertIn("FAILED", tasks_files.create_spreadsheet(str(csv_path), []))

    def test_compress_to_zip_atomic_verified_and_refuses_ambiguity(self):
        folder = self.root / "bundle"
        folder.mkdir()
        (folder / "a.txt").write_text("alpha", encoding="utf-8")
        (folder / "b.txt").write_text("beta Ω", encoding="utf-8")
        out_zip = self.root / "bundle.zip"
        out_zip.write_bytes(b"existing-archive-bytes")

        # Simulated failure leaves existing archive intact and removes temp file.
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            err = tasks_files.compress_to_zip(str(folder), str(out_zip))
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("compress_to_zip", err).status)
        self.assertEqual(b"existing-archive-bytes", out_zip.read_bytes())
        self.assertFalse(any(p.suffix == ".tmp" for p in Path(self._tmp.name).iterdir()))

        # Successful atomic compression preserves originals and passes testzip().
        ok = tasks_files.compress_to_zip(str(folder), str(out_zip))
        self.assertIn("Compressed", ok)
        self.assertTrue((folder / "a.txt").exists())
        with zipfile.ZipFile(out_zip, "r") as zf:
            self.assertIsNone(zf.testzip())
            names = zf.namelist()
            self.assertTrue(any(n.endswith("a.txt") for n in names))
            self.assertTrue(any(n.endswith("b.txt") for n in names))

        # Ambiguous exact basename matches must be refused rather than guessing.
        d1 = str(self.root / "d1" / "report.txt")
        d2 = str(self.root / "d2" / "report.txt")
        with mock.patch.object(tasks_files, "_find_matching_paths", return_value=[d1, d2]):
            amb = tasks_files.compress_to_zip("report.txt")
        self.assertIn("Multiple exact matches", amb)

    def test_copy_file_to_clipboard_refuses_ambiguity(self):
        d1 = str(self.root / "d1" / "report.pdf")
        d2 = str(self.root / "d2" / "report.pdf")
        with mock.patch.object(tasks_files, "_find_matching_paths", return_value=[d1, d2]):
            amb = tasks_files.copy_file_to_clipboard("report.pdf")
        self.assertIn("Multiple exact matches", amb)


class ClipboardToolsAndHistoryTests(unittest.TestCase):
    def setUp(self):
        clipboard_history.clear_clipboard_history()

    def tearDown(self):
        clipboard_history.clear_clipboard_history()

    def test_read_clipboard_distinguishes_non_text_empty_unavailable_and_text(self):
        fake_clip = types.SimpleNamespace(paste=lambda: "")
        with mock.patch.dict(sys.modules, {"pyperclip": fake_clip}), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard",
                                  return_value=clipboard_guard.ClipboardSnapshot(kind="non_text", formats=("CF_DIB",))):
            out = system_tasks.read_clipboard()
        self.assertIn("non-text data", out)
        self.assertIn("CF_DIB", out)

        with mock.patch.dict(sys.modules, {"pyperclip": fake_clip}), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard",
                                  return_value=clipboard_guard.ClipboardSnapshot(kind="empty", text="")):
            self.assertEqual("Clipboard is empty.", system_tasks.read_clipboard())

        with mock.patch.dict(sys.modules, {"pyperclip": fake_clip}), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard",
                                  return_value=clipboard_guard.ClipboardSnapshot(kind="unavailable", error="locked")):
            self.assertIn("Failed to read clipboard", system_tasks.read_clipboard())

        fake_text = types.SimpleNamespace(paste=lambda: "hello clipboard")
        with mock.patch.dict(sys.modules, {"pyperclip": fake_text}), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard",
                                  return_value=clipboard_guard.ClipboardSnapshot(kind="text", text="hello clipboard")):
            self.assertEqual("hello clipboard", system_tasks.read_clipboard())
        self.assertEqual("hello clipboard", clipboard_history.format_clipboard_recall(index=0))

    def test_write_clipboard_verifies_readback_and_skips_secrets_in_history(self):
        state = {"val": ""}
        fake_clip = types.SimpleNamespace(
            copy=lambda v: state.__setitem__("val", v),
            paste=lambda: state["val"],
        )
        with mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            self.assertIn("Successfully copied", system_tasks.write_clipboard("meeting notes"))
            self.assertEqual("meeting notes", state["val"])
            self.assertIn("meeting notes", clipboard_history.format_clipboard_recall(query="meeting"))

            # Secrets must copy if requested explicitly but never enter history.
            secret = "sk-proj-1234567890abcdefghijklmnop"
            self.assertIn("Successfully copied", system_tasks.write_clipboard(secret))
            self.assertNotIn("sk-proj-", clipboard_history.format_clipboard_recall())

            self.assertIn("cannot be None", system_tasks.write_clipboard(None))

        # Read-back mismatch must report failure honestly.
        bad_clip = types.SimpleNamespace(copy=lambda v: None, paste=lambda: "stale")
        with mock.patch.dict(sys.modules, {"pyperclip": bad_clip}):
            res = system_tasks.write_clipboard("expected")
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("write_clipboard", res).status)


class SharedFilesSandboxAndWorkflowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.share = Path(self._tmp.name) / "Shared"
        self.share.mkdir()
        self.addCleanup(self._tmp.cleanup)

    def test_atomic_upload_preserves_existing_file_on_stream_failure(self):
        existing = self.share / "notes.txt"
        existing.write_bytes(b"original-bytes")

        class _BrokenStream:
            def read(self, n=-1):
                raise IOError("network drop mid-upload")

        with mock.patch.object(shared_files, "shares", return_value=[self.share.resolve()]):
            with self.assertRaises(IOError):
                shared_files.save_upload("Shared", "notes.txt", _BrokenStream(), overwrite=True)
        self.assertEqual(b"original-bytes", existing.read_bytes())
        self.assertEqual(["notes.txt"], [p.name for p in self.share.iterdir()])

    def test_make_folder_and_move_safety_checks(self):
        with mock.patch.object(shared_files, "shares", return_value=[self.share.resolve()]):
            for bad in ("Shared/CON", "Shared/bad:name", "Shared/.ssh"):
                with self.assertRaises(shared_files.FileAccessError):
                    shared_files.make_folder(bad)

            src_dir = self.share / "alpha"
            src_dir.mkdir()
            (src_dir / "doc.txt").write_text("hello", encoding="utf-8")

            with self.assertRaises(shared_files.FileAccessError):
                shared_files.move("Shared/alpha", "Shared/alpha/nested")
            with self.assertRaises(shared_files.FileAccessError):
                shared_files.move("Shared/alpha", "Shared/alpha")

            moved = shared_files.move("Shared/alpha/doc.txt", "Shared/doc_renamed.txt")
            self.assertTrue((self.share / "doc_renamed.txt").exists())
            self.assertFalse((src_dir / "doc.txt").exists())
            self.assertEqual("doc_renamed.txt", moved["name"])

    def test_multistep_synthetic_file_workflow(self):
        with mock.patch.object(shared_files, "shares", return_value=[self.share.resolve()]):
            # 1. Upload report source.
            payload = b"# Summary\n\n## Findings\nLine one\nLine two\n"
            shared_files.save_upload("Shared", "report.md", io.BytesIO(payload))
            report_path = self.share / "report.md"

            # 2. Analyse structure.
            analysis = tasks_files.analyse_file(str(report_path))
            self.assertIn("Longest section: Findings", analysis)

            # 3. Export summary table as CSV.
            csv_path = self.share / "summary.csv"
            tasks_files.create_spreadsheet(str(csv_path), [["Findings", 2]], headers=["Section", "Lines"])

            # 4. Compress share folder into a zip outside the folder.
            zip_out = Path(self._tmp.name) / "export.zip"
            zip_res = tasks_files.compress_to_zip(str(self.share), str(zip_out))
            self.assertIn("Compressed", zip_res)
            with zipfile.ZipFile(zip_out, "r") as zf:
                self.assertIsNone(zf.testzip())
                self.assertTrue(any(n.endswith("report.md") for n in zf.namelist()))
                self.assertTrue(any(n.endswith("summary.csv") for n in zf.namelist()))

            # Originals remain untouched.
            self.assertEqual(payload, report_path.read_bytes())
            self.assertTrue(csv_path.exists())

    def test_atomic_write_overwrite_concurrency_readonly_and_unicode_names(self):
        import stat
        uni_file = Path(self._tmp.name) / "résumé-日本語.txt"
        uni_file.write_text("v1", encoding="utf-8")
        st = uni_file.stat()

        # overwrite=False refuses clobbering existing destination.
        res_no_ow = tasks_files.write_file(str(uni_file), "v2", overwrite=False)
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("write_file", res_no_ow).status)
        self.assertEqual("v1", uni_file.read_text(encoding="utf-8"))

        # Concurrent modification detected via expected_mtime_ns / expected_size.
        res_conc = tasks_files.write_file(
            str(uni_file), "v2",
            expected_mtime_ns=st.st_mtime_ns - 1,
            expected_size=st.st_size,
        )
        self.assertIn("Concurrent modification", res_conc)
        self.assertEqual("v1", uni_file.read_text(encoding="utf-8"))

        # Read-only destination refused cleanly.
        os.chmod(uni_file, stat.S_IRUSR)
        try:
            res_ro = tasks_files.write_file(str(uni_file), "v2")
            self.assertIn("read-only", res_ro.lower())
            self.assertEqual("v1", uni_file.read_text(encoding="utf-8"))
        finally:
            os.chmod(uni_file, stat.S_IRUSR | stat.S_IWUSR)

    def test_bom_json_csv_newlines_leading_zeros_and_zip_cancel(self):
        # UTF-8 BOM JSON parses cleanly in analyse_file().
        bom_json = Path(self._tmp.name) / "bom.json"
        bom_json.write_bytes('\ufeff{"items": [1, 2, 3]}'.encode("utf-8"))
        report = tasks_files.analyse_file(str(bom_json))
        self.assertIn("JSON dict", report)
        self.assertIn("Largest list: items (3 items)", report)

        # CSV preserves embedded newlines, quotes, and leading-zero identifiers.
        csv_path = Path(self._tmp.name) / "ids.csv"
        tasks_files.create_spreadsheet(
            str(csv_path),
            [["00123", 'line1\nline2 "quoted"']],
            headers=["id", "note"],
        )
        import csv
        with open(csv_path, "r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(["00123", 'line1\nline2 "quoted"'], rows[1])

        # Cancellation mid-compression preserves existing archive and leaves zero .tmp.
        src_dir = Path(self._tmp.name) / "big_bundle"
        src_dir.mkdir()
        (src_dir / "a.txt").write_text("alpha", encoding="utf-8")
        (src_dir / "b.txt").write_text("beta", encoding="utf-8")
        dest_zip = Path(self._tmp.name) / "keep.zip"
        dest_zip.write_bytes(b"old-zip-keep")

        calls = {"n": 0}
        class _CancelLate:
            def check(self):
                calls["n"] += 1
                if calls["n"] >= 4:
                    raise call_context.Cancelled("stop mid-zip")

        with call_context.cancellation_scope(_CancelLate()):
            with self.assertRaises(call_context.Cancelled):
                tasks_files.compress_to_zip(str(src_dir), str(dest_zip))
        self.assertEqual(b"old-zip-keep", dest_zip.read_bytes())
        self.assertFalse(any(p.suffix == ".tmp" for p in Path(self._tmp.name).iterdir()))

    def test_cross_volume_move_verifies_and_preserves_source_on_error(self):
        src = self.share / "xvol.bin"
        src.write_bytes(b"1234567890")
        real_stat = os.stat

        def _fake_stat(p, *args, **kwargs):
            st = real_stat(p, *args, **kwargs)
            fake_dev = 1 if str(p).endswith("xvol.bin") else 2
            return types.SimpleNamespace(
                st_dev=fake_dev, st_ino=st.st_ino, st_size=st.st_size,
                st_mode=st.st_mode, st_mtime=st.st_mtime, st_mtime_ns=st.st_mtime_ns,
                st_atime=st.st_atime, st_atime_ns=st.st_atime_ns,
            )

        with mock.patch.object(shared_files, "shares", return_value=[self.share.resolve()]), \
                mock.patch("assistant.files.os.stat", side_effect=_fake_stat):
            moved = shared_files.move("Shared/xvol.bin", "Shared/xvol_moved.bin")
        self.assertEqual("xvol_moved.bin", moved["name"])
        self.assertFalse(src.exists())
        self.assertEqual(b"1234567890", (self.share / "xvol_moved.bin").read_bytes())

        # Failure during cross-volume copy keeps source intact and cleans up temp stage.
        src2 = self.share / "keep.bin"
        src2.write_bytes(b"precious")
        def _fake_stat2(p, *args, **kwargs):
            st = real_stat(p, *args, **kwargs)
            fake_dev = 1 if str(p).endswith("keep.bin") else 2
            return types.SimpleNamespace(
                st_dev=fake_dev, st_ino=st.st_ino, st_size=st.st_size,
                st_mode=st.st_mode, st_mtime=st.st_mtime, st_mtime_ns=st.st_mtime_ns,
                st_atime=st.st_atime, st_atime_ns=st.st_atime_ns,
            )
        with mock.patch.object(shared_files, "shares", return_value=[self.share.resolve()]), \
                mock.patch("assistant.files.os.stat", side_effect=_fake_stat2), \
                mock.patch("assistant.files.shutil.copyfileobj", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                shared_files.move("Shared/keep.bin", "Shared/keep_moved.bin")
        self.assertTrue(src2.exists())
        self.assertEqual(b"precious", src2.read_bytes())
        self.assertFalse(any(".moving" in p.name for p in self.share.iterdir()))

    def test_clipboard_history_secret_patterns(self):
        clipboard_history.clear_clipboard_history()
        secrets = (
            "sk-proj-1234567890abcdefghijklmnop",
            "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0In0.sig1234567890",
            "-----BEGIN RSA PRIVATE KEY-----",
            "https://alice:hunter2@example.com/repo",
            "api_key=supersecretvalue99",
        )
        for item in secrets:
            with self.subTest(kind=item[:12]):
                res = clipboard_history.record_clipboard_entry(item, source="poll")
                self.assertFalse(res["recorded"])
                self.assertEqual("secret", res["reason"])
        self.assertEqual([], clipboard_history.list_clipboard_history())


if __name__ == "__main__":
    unittest.main()
