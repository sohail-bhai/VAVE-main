"""Concurrency of the config store: two processes must not lose updates."""
import json
import subprocess
import sys
import tempfile
import shutil
import unittest
from pathlib import Path


class CrossProcessConfigTests(unittest.TestCase):
    """A GUI and a CLI run share config.json; a read-modify-write with only
    the threading lock could lose one side's change to the other's."""

    def test_concurrent_updates_of_different_keys_both_survive(self):
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        config_file = Path(tmpdir) / "config.json"

        def child(key, value):
            code = (
                "import sys; sys.path.insert(0, '.'); "
                "from assistant import config; "
                f"config.CONFIG_FILE = __import__('pathlib').Path({str(tmpdir)!r}) / 'config.json'; "
                "config._config_mtime = 0; "
                f"config.update_setting({key!r}, {value!r})"
            )
            return subprocess.Popen([sys.executable, "-c", code])

        # Two real settings: update_setting refuses a key the code never
        # reads, so a made-up name would only test that refusal. Long values
        # make a half-written file more likely to be caught than a short one.
        a = child("cloud_model", "A" * 5000)
        b = child("push_to_talk_hotkey", "B" * 5000)
        a.wait()
        b.wait()
        data = json.loads(config_file.read_text(encoding="utf-8"))
        self.assertEqual("A" * 5000, data.get("cloud_model"))
        self.assertEqual("B" * 5000, data.get("push_to_talk_hotkey"))


FIXTURE_V142 = Path(__file__).parent / "fixtures" / "config_v1_4_2.json"


class NumericSettingTests(unittest.TestCase):
    """config.json is hand-edited: an empty number must fall back, not crash."""

    def _with(self, value):
        from unittest import mock

        from assistant import config

        return mock.patch.object(config, "get_setting", return_value=value)

    def test_an_empty_string_returns_the_default(self):
        from assistant import config

        with self._with(""):
            self.assertEqual(25, config.get_int_setting("x", 25))
            self.assertEqual(2.0, config.get_float_setting("y", 2.0))

    def test_text_returns_the_default(self):
        from assistant import config

        with self._with("soon"):
            self.assertEqual(8, config.get_int_setting("x", 8))

    def test_a_real_number_is_kept(self):
        from assistant import config

        with self._with("12"):
            self.assertEqual(12, config.get_int_setting("x", 8))
        with self._with(3.5):
            self.assertEqual(3.5, config.get_float_setting("x", 1.0))

    def test_none_returns_the_default(self):
        from assistant import config

        with self._with(None):
            self.assertEqual(60, config.get_int_setting("x", 60))


class ConfigMigrationTests(unittest.TestCase):
    """Roadmap H1: a config.json saved by v1.4.2 must load under this build with
    its values intact, every later default filled in, and unknown keys kept.
    The fixture is config.json as shipped at tag v1.4.2 (two personal values
    replaced with placeholders)."""

    def setUp(self):
        from unittest import mock
        from assistant import config
        self.config = config
        self.tmpdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        self.config_file = self.tmpdir / "config.json"
        # Patch both file names: LOCAL_CONFIG_FILE is derived from CONFIG_FILE
        # at import time, so patching only one would read the real config.local.json.
        patches = [
            mock.patch.object(config, "CONFIG_FILE", self.config_file),
            mock.patch.object(config, "LOCAL_CONFIG_FILE", self.tmpdir / "config.local.json"),
            mock.patch.object(config, "_config_cache", None),
            mock.patch.object(config, "_config_mtime", 0),
            mock.patch.object(config, "_local_mtime", 0),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.snapshot = json.loads(FIXTURE_V142.read_text(encoding="utf-8"))

    def _write(self, data):
        self.config_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.config._config_cache = None
        self.config._config_mtime = 0

    def test_fixture_is_the_v142_config(self):
        # Guard the premise: the snapshot must be genuinely older than the
        # current defaults, or the migration checks below prove nothing.
        new_keys = set(self.config.DEFAULT_CONFIG) - set(self.snapshot)
        self.assertTrue(new_keys, "no default was added after v1.4.2")

    def test_user_values_from_v142_survive_the_upgrade(self):
        self._write(self.snapshot)
        loaded = self.config.load_config()
        for key, value in self.snapshot.items():
            with self.subTest(key=key):
                if isinstance(value, dict):
                    # Nested objects merge: the user's entries stay, new defaults join.
                    for sub_key, sub_value in value.items():
                        self.assertEqual(sub_value, loaded[key].get(sub_key))
                else:
                    self.assertEqual(value, loaded[key])

    def test_keys_added_since_v142_get_their_defaults(self):
        self._write(self.snapshot)
        loaded = self.config.load_config()
        new_keys = set(self.config.DEFAULT_CONFIG) - set(self.snapshot)
        for key in sorted(new_keys):
            with self.subTest(key=key):
                self.assertIn(key, loaded)
                self.assertEqual(self.config.DEFAULT_CONFIG[key], loaded[key])

    def test_unknown_keys_are_kept(self):
        data = dict(self.snapshot, my_custom_setting="keep me")
        self._write(data)
        self.assertEqual("keep me", self.config.load_config()["my_custom_setting"])

    def test_an_update_keeps_v142_values_and_unknown_keys(self):
        self._write(dict(self.snapshot, my_custom_setting="keep me"))
        self.config.update_setting("voice_rate", 175)
        saved = json.loads(self.config_file.read_text(encoding="utf-8"))
        self.assertEqual(175, saved["voice_rate"])
        self.assertEqual("keep me", saved["my_custom_setting"])
        self.assertEqual(self.snapshot["user_name"], saved["user_name"])

    def test_loaded_config_does_not_alias_the_defaults(self):
        # Regression: a nested default was shared with the cached config, so an
        # in-process edit leaked into DEFAULT_CONFIG for every later load.
        self._write({})
        loaded = self.config.load_config()
        loaded["websites"]["leak_check"] = "https://example.invalid"
        self.assertNotIn("leak_check", self.config.DEFAULT_CONFIG["websites"])

    def test_unreadable_config_falls_back_to_a_copy_of_the_defaults(self):
        self.config_file.write_text("{ not json", encoding="utf-8")
        self.config._config_cache = None
        with self.assertLogs(self.config.logger, "WARNING") as logs:
            loaded = self.config.load_config()
        self.assertIn("Config error", logs.output[0])
        self.assertEqual(self.config.DEFAULT_CONFIG["user_name"], loaded["user_name"])
        loaded["websites"]["leak_check"] = "https://example.invalid"
        self.assertNotIn("leak_check", self.config.DEFAULT_CONFIG["websites"])


if __name__ == "__main__":
    unittest.main()
