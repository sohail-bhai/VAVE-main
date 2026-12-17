"""Writable-state resolution: the standard Windows user on a real install.

Stability plan section 3: settings, notes and the control database must
be writable when the program folder is read-only (Program Files), and
must survive an upgrade. A dev checkout keeps everything where it has
always been; only a genuinely read-only install folder moves state to
the per-user profile.
"""

import importlib
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


def _without_state_root_override(testcase):
    """Start from a clean VAVE_STATE_ROOT.

    The gate runner (scripts/run_tests.py) isolates the child process
    under a temporary state root; resolution precedence is what these
    tests measure, so the runner's override must not leak in.
    """
    patcher = mock.patch.dict(os.environ)
    patcher.start()
    os.environ.pop("VAVE_STATE_ROOT", None)
    testcase.addCleanup(patcher.stop)


class ProfileResolutionTests(unittest.TestCase):
    def setUp(self):
        _without_state_root_override(self)
        self.tmp = tempfile.mkdtemp(prefix="vave-profile-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_the_install_folder_is_used_while_it_is_writable(self):
        from assistant import paths
        self.assertTrue(paths._install_writable())
        self.assertEqual(paths.PROJECT_ROOT, paths.state_root())
        self.assertEqual(paths.PROJECT_ROOT / "data", paths.data_root())
        self.assertEqual(paths.PROJECT_ROOT / "logs", paths.log_root())

    def test_a_cached_build_keeps_the_original_data_and_instance_lock(self):
        from assistant import instance_guard, paths

        root = Path(self.tmp).resolve()
        with mock.patch.dict(os.environ, {"VAVE_STATE_ROOT": str(root), "VAVE_DATA_DIR": ""}):
            self.assertEqual(root, paths.state_root())
            self.assertEqual(root / "data", paths.data_root())
            self.assertEqual(root / "logs", paths.log_root())
            self.assertEqual(root / "data" / ".vave-gui.lock", instance_guard._lock_path("gui"))

    def test_a_read_only_install_falls_back_to_the_per_user_profile(self):
        from assistant import paths
        with mock.patch.object(paths, "_install_writable", return_value=False), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp}):
            self.assertEqual(Path(self.tmp) / "VAVE", paths.state_root())
            self.assertEqual(Path(self.tmp) / "VAVE" / "data",
                             paths.data_root())
            self.assertEqual(Path(self.tmp) / "VAVE" / "logs",
                             paths.log_root())

    def test_without_localappdata_the_profile_is_under_home(self):
        from assistant import paths
        with mock.patch.object(paths, "_install_writable", return_value=False), \
                mock.patch.dict(os.environ):
            os.environ.pop("LOCALAPPDATA", None)
            os.environ.pop("XDG_DATA_HOME", None)
            self.assertEqual(
                Path.home() / "AppData" / "Local" / "VAVE",
                paths.state_root())


class WritableStateTests(unittest.TestCase):
    """The three surfaces the plan names: settings, notes, control db."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vave-profile-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self._reloaded = []
        # Registered first so it runs last: the modules are reloaded only
        # after the mocks are gone, back under real conditions.
        self.addCleanup(self._restore_modules)
        # LIFO: restore the runner's isolated root before reloading paths.
        _without_state_root_override(self)
        self._readonly = mock.patch(
            "assistant.paths._install_writable", return_value=False)
        self._readonly.start()
        self.addCleanup(self._readonly.stop)
        self._env = mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp})
        self._env.start()
        self.addCleanup(self._env.stop)

    def _restore_modules(self):
        for module in self._reloaded:
            importlib.reload(module)
            if module.__name__ == "assistant.config" and os.environ.get("VAVE_STATE_ROOT"):
                self.assertEqual(module.CONFIG_FILE.parent, Path(os.environ["VAVE_STATE_ROOT"]).resolve())

    def test_settings_round_trip_through_the_profile_config(self):
        import assistant.config as config
        self._reloaded.append(config)
        importlib.reload(config)
        self.assertTrue(str(config.CONFIG_FILE).startswith(self.tmp))

        config.update_setting("assistant_name", "Probe")
        self.assertEqual("Probe", config.get_setting("assistant_name"))
        self.assertTrue(config.CONFIG_FILE.exists())

    def test_notes_resolve_under_the_profile(self):
        import assistant.notes as notes
        self._reloaded.append(notes)
        importlib.reload(notes)
        self.assertTrue(str(notes.NOTES_FILE).startswith(self.tmp))

        # This covers the fallback layer: with the VAVE_DATA_DIR env and the
        # vave_data_dir setting both absent, notes must land under the
        # writable profile. The override layers are covered in tests.test_notes.
        with mock.patch.dict(os.environ):
            os.environ.pop("VAVE_DATA_DIR", None)
            with mock.patch.object(notes, "get_setting", lambda key, default: default), \
                    mock.patch.object(notes, "speak"):
                notes.add_note("profile probe note")
        self.assertTrue(notes.NOTES_FILE.exists())
        self.assertIn("profile probe note",
                      notes.NOTES_FILE.read_text(encoding="utf-8"))

    def test_a_fresh_profile_can_create_its_default_config(self):
        """First run on a fresh profile: the config directory does not exist
        yet. get_setting must create the default config there, not crash."""
        import assistant.config as config
        self._reloaded.append(config)
        importlib.reload(config)
        self.assertTrue(str(config.CONFIG_FILE).startswith(self.tmp))
        self.assertFalse(config.CONFIG_FILE.exists())
        self.assertEqual(config.DEFAULT_CONFIG["voice_rate"],
                         config.get_setting("voice_rate", "missing"))
        self.assertTrue(config.CONFIG_FILE.exists())

    def test_the_writable_state_family_resolves_under_the_profile(self):
        """Runbook finding: on a read-only install every writable-state path
        must follow the profile - memory data, site notes, screenshots - not
        the read-only install folder."""
        import assistant.config as config
        self._reloaded.append(config)
        importlib.reload(config)

        import assistant.memory as memory
        import assistant.site_memory as site_memory
        self._reloaded.append(site_memory)
        importlib.reload(site_memory)
        import assistant.system_tasks as system_tasks
        self._reloaded.append(system_tasks)
        importlib.reload(system_tasks)

        with mock.patch.dict(os.environ):
            os.environ.pop("VAVE_DATA_DIR", None)
            self.assertTrue(str(memory.get_data_dir()).startswith(self.tmp))
            import assistant.approvals as approvals
            import assistant.file_handoff as file_handoff
            self.assertTrue(str(approvals._path()).startswith(self.tmp))
            self.assertTrue(str(file_handoff._data_dir()).startswith(self.tmp))
        self.assertTrue(str(site_memory.NOTES_PATH).startswith(self.tmp))
        self.assertTrue(str(system_tasks.SCREENSHOT_FOLDER).startswith(self.tmp))

    def test_doctor_reports_the_profile_paths(self):
        """The packaged doctor must point at the writable profile for config
        and data, the way it already did for the control database."""
        import assistant.config as config
        self._reloaded.append(config)
        importlib.reload(config)
        import assistant.doctor as doctor

        with mock.patch.dict(os.environ):
            os.environ.pop("VAVE_DATA_DIR", None)
            result = doctor.check_config()
            self.assertIn("not found at", result["detail"])
            self.assertIn(self.tmp, result["detail"])

            data = doctor.check_data_dir()
        self.assertEqual("ok", data["status"])
        self.assertIn(self.tmp, data["detail"])

    def test_the_control_db_is_created_and_usable_under_the_profile(self):
        from assistant.control import store as store_module
        with mock.patch.dict(os.environ):
            os.environ.pop("VAVE_DATA_DIR", None)
            db_path = store_module.get_default_db_path()
        self.assertTrue(str(db_path).startswith(self.tmp))
        self.assertEqual("control.db", db_path.name)

        store = store_module.ControlStore(db_path)
        try:
            self.assertTrue(db_path.exists())
            self.assertEqual([], store.list_tasks())
        finally:
            store.close()

    def test_the_db_still_follows_the_explicit_override(self):
        from assistant.control import store as store_module
        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": self.tmp}):
            self.assertEqual(Path(self.tmp) / "control.db",
                             store_module.get_default_db_path())


class InstalledCopyTests(unittest.TestCase):
    """An installed copy must never keep state in the uninstaller's folder."""

    def setUp(self):
        _without_state_root_override(self)
        self.tmp = tempfile.mkdtemp(prefix="vave-installed-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = Path(self.tmp) / "program"
        self.root.mkdir()

    def _resolve(self):
        from assistant import paths
        with mock.patch.object(paths, "PROJECT_ROOT", self.root), \
                mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(paths, "_install_writable",
                                  return_value=True), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp}):
            return paths.state_root()

    def test_a_packaged_copy_with_an_uninstaller_lives_in_the_profile(self):
        (self.root / "unins000.exe").write_bytes(b"stub")
        self.assertEqual(Path(self.tmp) / "VAVE", self._resolve())

    def test_the_uninstaller_beside_the_exe_counts_too(self):
        # In a frozen app PROJECT_ROOT is _internal, one level below the
        # exe the installer leaves unins000.exe beside.
        (self.root.parent / "unins000.exe").write_bytes(b"stub")
        self.assertEqual(Path(self.tmp) / "VAVE", self._resolve())

    def test_a_portable_copy_keeps_state_beside_the_exe(self):
        self.assertEqual(self.root, self._resolve())

    def test_a_source_checkout_is_never_an_installed_copy(self):
        from assistant import paths
        (self.root / "unins000.exe").write_bytes(b"stub")
        with mock.patch.object(paths, "PROJECT_ROOT", self.root), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp}):
            self.assertFalse(paths._installed_copy())


if __name__ == "__main__":
    unittest.main()
