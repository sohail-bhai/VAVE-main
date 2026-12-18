"""The setting contract: what a writer may store, and what a reader gets back.

config.json is hand-edited and written by older versions, so a reader has to be
tolerant. A writer does not: a typo'd key or a wrong type used to be saved,
never read, and the feature it was meant to change stayed at its default with
nothing to explain it. These pin both halves of that contract for every default
setting, not a sample.
"""

import json
from pathlib import Path
from unittest import mock

from assistant import config
from tests.support import VaveTestCase

# A value the validator must refuse for each kind of default.
WRONG_TYPE = {
    bool: "not-a-bool",
    int: "not-a-number",
    float: "not-a-number",
    str: 5,
    list: "not-a-list",
    dict: "not-an-object",
}


def _wrong_value(default):
    if default is None:
        return "not-an-integer"
    for kind, value in WRONG_TYPE.items():
        if isinstance(default, kind) and not isinstance(default, bool):
            return value
    if isinstance(default, bool):
        return WRONG_TYPE[bool]
    return "not-this-type"


class SettingWriterTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        # Materialise config.json first: a refused write must not be confused
        # with the first-run file that a successful read creates.
        config.load_config()

    def _written(self):
        path = Path(config.CONFIG_FILE)
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def test_a_key_this_version_never_reads_is_refused(self):
        before = self._written()

        with self.assertRaises(ValueError) as caught:
            config.update_setting("use_name", "Sohail")

        self.assertIn("use_name", str(caught.exception))
        self.assertEqual(before, self._written())

    def test_every_wrong_type_is_refused_and_nothing_is_saved(self):
        refused = []
        for key, default in sorted(config.DEFAULT_CONFIG.items()):
            value = _wrong_value(default)
            before = self._written()
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    config.update_setting(key, value)
                self.assertEqual(before, self._written(), key)
                refused.append(key)

        self.assertEqual(sorted(config.DEFAULT_CONFIG), sorted(refused))

    def test_an_empty_string_is_not_a_number(self):
        for key in ("voice_rate", "listen_timeout_seconds",
                    "normal_pause_seconds", "agent_max_steps"):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    config.update_setting(key, "")

    def test_a_number_outside_its_range_is_refused(self):
        with self.assertRaises(ValueError):
            config.update_setting("voice_rate", 9999)
        with self.assertRaises(ValueError):
            config.update_setting("voice_volume", -1.0)

    def test_a_valid_change_is_saved_and_read_back(self):
        config.update_setting("voice_rate", 200)

        self.assertEqual(200, config.get_int_setting("voice_rate", 170))

    def test_a_credential_never_reaches_the_shared_file(self):
        config.update_setting("vave_server_token", "paired-token-value")

        shared = self._written()
        local = Path(config.LOCAL_CONFIG_FILE).read_text(encoding="utf-8")
        self.assertNotIn("paired-token-value", shared)
        self.assertNotIn("paired-token-value", local)
        ref = config.get_setting("vave_server_token", "")
        self.assertTrue(ref.startswith("secret://"))
        self.assertIn(ref, local)
        from assistant.control.secrets import resolve_setting
        self.assertEqual("paired-token-value", resolve_setting(ref, capability="remote.request"))
        self.assertEqual("", resolve_setting(ref, capability="shell.run"))

    def test_every_active_secret_and_url_reconciles_with_defaults(self):
        from assistant.control.secrets import CONFIG_SECRETS, RETIRED_CONFIG_SECRETS

        missing = sorted(set(CONFIG_SECRETS) - set(config.DEFAULT_CONFIG))
        self.assertEqual([], missing)
        self.assertEqual(set(), set(CONFIG_SECRETS) & RETIRED_CONFIG_SECRETS)
        self.assertTrue(set(CONFIG_SECRETS) <= config.SECRET_KEYS)
        self.assertTrue(RETIRED_CONFIG_SECRETS <= config.SECRET_KEYS)
        self.assertIn("github_url", config.DEFAULT_CONFIG)
        self.assertIn("gitlab_url", config.DEFAULT_CONFIG)
        self.assertIn("homeassistant_token", config.DEFAULT_CONFIG)

        with self.assertRaises(ValueError):
            config.update_setting("github_url", "ftp://not-http.example")
        with self.assertRaises(ValueError):
            config.update_setting("openai_api_key", "sk-retired-key")


class SettingReaderTests(VaveTestCase):
    def test_a_hand_edited_empty_number_reads_as_the_default(self):
        with mock.patch.object(config, "get_setting", return_value=""):
            self.assertEqual(25, config.get_int_setting("normal_max_phrase_time", 25))
            self.assertEqual(1.5, config.get_float_setting("normal_pause_seconds", 1.5))

    def test_a_none_or_a_word_reads_as_the_default(self):
        for junk in (None, "abc", True):
            with self.subTest(junk=junk), \
                    mock.patch.object(config, "get_setting", return_value=junk):
                self.assertEqual(7, config.get_int_setting("listen_timeout_seconds", 7))
                self.assertEqual(0.5, config.get_float_setting("voice_volume", 0.5))

    def test_a_numeric_string_is_read_as_its_number(self):
        with mock.patch.object(config, "get_setting", return_value="175"):
            self.assertEqual(175, config.get_int_setting("voice_rate", 170))


class RepairTests(VaveTestCase):
    def test_repair_moves_a_shared_credential_instead_of_losing_it(self):
        shared = {"user_name": "Sohail", "vave_server_token": "old-paired-token"}
        Path(config.CONFIG_FILE).write_text(json.dumps(shared), encoding="utf-8")
        config.reset_config_cache()

        result = config.repair_config()

        self.assertIn("vave_server_token", result["secrets_moved"])
        written = json.loads(Path(config.CONFIG_FILE).read_text(encoding="utf-8"))
        self.assertNotIn("vave_server_token", written)
        # Phase 2G L3: repair publishes a verified vault reference, and the
        # value resolves only for the owning capability.
        from assistant.control.secrets import resolve_setting
        ref = config.get_setting("vave_server_token", "")
        self.assertTrue(ref.startswith("secret://"))
        self.assertEqual("old-paired-token", resolve_setting(ref, capability="remote.request"))
        self.assertEqual("", resolve_setting(ref, capability="shell.run"))

    def test_a_missing_default_is_added_to_the_file(self):
        Path(config.CONFIG_FILE).write_text(json.dumps({"user_name": "Sohail"}),
                                           encoding="utf-8")
        config.reset_config_cache()

        config.repair_config()

        written = json.loads(Path(config.CONFIG_FILE).read_text(encoding="utf-8"))
        self.assertIn("vave_server", written)
        self.assertIn("vave_data_dir", written)
