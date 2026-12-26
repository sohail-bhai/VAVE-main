"""Regression tests for the release-readiness audit findings.

The task invariants (draft recovery, terminal cancellation, ambiguous
replay) are pinned in tests/test_recovery.py. This file pins the rest:
API validation of goals and step graphs, the audit ledger's anchor,
backup staging and profile resolution, the speech status label,
launcher-lock cleanup, honest eval recording, and version/packaging
alignment.
"""

import json
import os
import re
import shutil
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from tests.support import VaveTestCase

ROOT = Path(__file__).resolve().parent.parent


class GoalAndPlanValidationTests(unittest.TestCase):
    """Invalid goals and impossible plans are refused before they persist."""

    def setUp(self):
        from assistant.control.service import ControlPlane
        from assistant.control.store import ControlStore
        self.tempdir = tempfile.mkdtemp(prefix="vave-test-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_blank_goal_is_refused(self):
        with self.assertRaises(ValueError):
            self.plane.create_task("   ", steps=["Something"])

    def test_empty_goal_is_refused(self):
        with self.assertRaises(ValueError):
            self.plane.create_task("", steps=["Something"])

    def test_two_node_cycle_is_refused_before_it_is_saved(self):
        with self.assertRaises(ValueError):
            self.plane.create_task(
                "A goal",
                steps=[{"label": "a", "depends_on": [1]},
                       {"label": "b", "depends_on": [0]}])
        self.assertEqual([], self.plane.list_tasks())

    def test_forward_dependency_is_refused(self):
        with self.assertRaises(ValueError):
            self.plane.create_task(
                "A goal", steps=[{"label": "a", "depends_on": [1]}])

    def test_dependency_on_a_missing_step_is_refused(self):
        with self.assertRaises(ValueError):
            self.plane.create_task(
                "A goal", steps=[{"label": "a", "depends_on": [-1]}])
        with self.assertRaises(ValueError):
            self.plane.create_task(
                "A goal",
                steps=[{"label": "a"}, {"label": "b", "depends_on": [7]}])

    def test_non_step_entry_is_refused(self):
        with self.assertRaises(ValueError):
            self.plane.create_task("A goal", steps=[42])

    def test_a_real_graph_still_accepted(self):
        task = self.plane.create_task(
            "Ship it",
            steps=[{"label": "search"},
                   {"label": "write", "depends_on": [0]}])
        self.assertEqual(2, len(self.store.list_steps(task.id)))


class AuditLedgerAnchorTests(VaveTestCase):
    """The audit ledger never follows the caller's working directory."""

    def test_default_path_is_anchored_to_the_install(self):
        from assistant import audit
        from assistant.bootstrap import bootstrap_safety, reset_bootstrap
        reset_bootstrap()
        self.addCleanup(reset_bootstrap)
        os.environ.pop("VAVE_DATA_DIR", None)
        # The gate runner's isolated state root must not leak in either:
        # this test measures the install-anchored default path.
        state_env = mock.patch.dict(os.environ)
        state_env.start()
        self.addCleanup(state_env.stop)
        os.environ.pop("VAVE_STATE_ROOT", None)
        # A working directory with an ordinary file named `logs`: the real
        # packaged-startup failure.
        scratch = tempfile.mkdtemp(prefix="vave-cwd-")
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        Path(scratch, "logs").write_text("not a directory", encoding="utf-8")
        old_cwd = os.getcwd()
        os.chdir(scratch)
        self.addCleanup(os.chdir, old_cwd)

        bootstrap_safety()

        self.assertEqual(ROOT / "logs" / "audit.jsonl", audit._audit_path)
        self.assertNotIn(scratch, str(audit._audit_path))


class BackupTests(VaveTestCase):
    """Backups follow the configured profile and never share staging."""

    def _root_with_file(self):
        root = Path(self.temp_dir) / "profile"
        (root / "backups").mkdir(parents=True)
        (root / "notes.txt").write_text("keep me", encoding="utf-8")
        return root

    def test_data_dir_follows_the_configured_profile(self):
        import assistant.data_backup as data_backup
        os.environ.pop("VAVE_DATA_DIR", None)
        profile = Path(self.temp_dir) / "chosen"
        with mock.patch("assistant.config.get_setting",
                        lambda key, default="": profile
                        if key == "vave_data_dir" else default):
            self.assertEqual(profile, data_backup.data_dir())

    def test_concurrent_backups_stage_apart_and_both_publish(self):
        import assistant.data_backup as data_backup
        root = self._root_with_file()
        out = Path(self.temp_dir) / "same-name.zip"
        barrier = threading.Barrier(2)
        original = data_backup._write_archive

        def synchronised(partial, inside):
            # Both runs are inside staging at the same time; a shared staging
            # name would have the second run delete the first run's archive.
            barrier.wait(timeout=20)
            original(partial, inside)

        published = []

        def run():
            published.append(data_backup.create(out=out, root=root))

        with mock.patch.object(data_backup, "_write_archive", synchronised):
            threads = [threading.Thread(target=run) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)

        self.assertEqual(2, len(published))
        with zipfile.ZipFile(out) as archive:
            self.assertIsNone(archive.testzip())
            json.loads(archive.read("backup-manifest.json"))
        leftovers = [p.name for p in out.parent.iterdir()
                     if p.name.endswith(".partial")]
        self.assertEqual([], leftovers)

    def test_stale_partial_is_not_archived(self):
        import assistant.data_backup as data_backup
        root = self._root_with_file()
        (root / "x.zip.partial").write_text("half a zip", encoding="utf-8")
        target = data_backup.create(out=Path(self.temp_dir) / "one.zip",
                                    root=root)
        with zipfile.ZipFile(target) as archive:
            names = archive.namelist()
        self.assertIn("notes.txt", names)
        self.assertNotIn("x.zip.partial", names)


class SpeechStatusLabelTests(unittest.TestCase):
    """The recognition status names the engine that will really be used."""

    def test_labels_are_honest_per_engine(self):
        from assistant.speech import _recognition_label
        self.assertEqual("Recognizing (local)",
                         _recognition_label("whisper"))
        self.assertEqual("Recognizing (Google, online)",
                         _recognition_label("google"))
        unavailable = _recognition_label("unavailable")
        self.assertNotIn("Google", unavailable)
        self.assertIn("unavailable", unavailable.lower())


class LauncherLockCleanupTests(VaveTestCase):
    """Resetting the guard releases handles, so cleanup can delete files."""

    def test_reset_for_tests_closes_the_handle(self):
        from assistant import instance_guard
        self.addCleanup(instance_guard.reset_for_tests)
        lease = instance_guard.acquire("gui")
        self.assertTrue(lease.acquired)
        instance_guard.reset_for_tests()
        # On Windows this raises WinError 32 while any handle stays open.
        lock = Path(instance_guard.data_dir()) / ".vave-gui.lock"
        lock.unlink()
        self.assertFalse(lock.exists())

    def test_release_all_closes_handles(self):
        from assistant import instance_guard
        self.addCleanup(instance_guard.reset_for_tests)
        instance_guard.acquire("gui")
        instance_guard.acquire("voice")
        instance_guard.release_all()
        for name in (".vave-gui.lock", ".vave-voice.lock"):
            (Path(instance_guard.data_dir()) / name).unlink()


class EvalHarnessHonestyTests(unittest.TestCase):
    """The eval records the routing it got and forbids wrong arguments."""

    def test_forbidden_arguments_fail_the_case(self):
        from assistant import usefulness_eval
        case = next(c for c in usefulness_eval.CASES
                    if c["request"] == "turn the volume up")
        usefulness_eval.reset_calls()
        usefulness_eval.capture_call(lambda: None, _tool_name="set_volume",
                                     volume=100)
        scored = usefulness_eval._score_case(case, "Volume set.")
        self.assertEqual("fail", scored["decision"])

    def test_a_sensible_level_still_passes(self):
        from assistant import usefulness_eval
        case = next(c for c in usefulness_eval.CASES
                    if c["request"] == "turn the volume up")
        usefulness_eval.reset_calls()
        usefulness_eval.capture_call(lambda: None, _tool_name="set_volume",
                                     volume=60)
        scored = usefulness_eval._score_case(case, "Raised the volume.")
        self.assertEqual("pass", scored["decision"])

    def test_tool_calls_carry_timing(self):
        from assistant import usefulness_eval
        usefulness_eval.reset_calls()
        usefulness_eval.capture_call(lambda: None, _tool_name="tell_time")
        entry = usefulness_eval.calls_made()[-1]
        self.assertIsInstance(entry["at"], float)

    def test_forced_model_beats_routing(self):
        from assistant import model_selection
        with mock.patch.object(model_selection, "local_model_metadata",
                               return_value={"parameter_size": "2.0B"}):
            previous = model_selection.force_model("test-forced-model")
            try:
                self.assertEqual("test-forced-model",
                                 model_selection.select_model("write a poem"))
            finally:
                model_selection.force_model(previous)


class VersionAndPackagingTests(unittest.TestCase):
    """One version, and the packaged PWA actually ships."""

    def test_pyproject_and_installer_agree(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        installer = (ROOT / "build" / "installer.iss").read_text(
            encoding="utf-8")
        version = re.search(r'^version = "([^"]+)"', pyproject,
                            re.MULTILINE).group(1)
        app_version = re.search(r'#define AppVersion "([^"]+)"',
                                installer).group(1)
        self.assertEqual(version, app_version)

    def test_build_ships_the_mobile_pwa(self):
        build = (ROOT / "build.bat").read_text(encoding="utf-8")
        self.assertIn("mobile\\pwa", build)

    def test_build_checks_the_version_before_building(self):
        build = (ROOT / "build.bat").read_text(encoding="utf-8")
        self.assertIn("check_version.py", build)

    def test_the_version_check_passes_on_this_tree(self):
        import subprocess
        import sys
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_version.py")],
            capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("matches", result.stdout)


class PackagedDoctorTests(unittest.TestCase):
    """The packaged doctor must not warn about a venv it will never have."""

    def test_a_frozen_app_reports_its_bundled_runtime(self):
        import sys
        from assistant import doctor
        with mock.patch.object(sys, "frozen", True, create=True):
            result = doctor.check_venv()
        self.assertEqual("ok", result["status"])
        self.assertIn("bundled", result["detail"])

    def test_a_checkout_still_warns_outside_its_venv(self):
        import sys
        from assistant import doctor
        with mock.patch.object(sys, "frozen", False, create=True), \
                mock.patch.object(sys, "prefix", "C:\\Python313"), \
                mock.patch.object(sys, "base_prefix", "C:\\Python313"):
            result = doctor.check_venv()
        self.assertEqual("warn", result["status"])


if __name__ == "__main__":
    unittest.main()
