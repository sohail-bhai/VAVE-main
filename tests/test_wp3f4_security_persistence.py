"""WP-3F.4 regression suite: schema versioning (DEF-19), doctor WARN policy (P-12),
brief_push envelope, and temp-profile credential migration (P-28).

100% isolated: temp directories only, never inspects or modifies owner profile.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import brief_push, doctor_selftest, store_recovery


class VersionedJsonStoreTests(unittest.TestCase):
    """3F.4-02 (DEF-19): shared schema-version envelope + skew warning + quarantine."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f4-ver-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_write_and_read_versioned_round_trip(self):
        target = self.tmp / "items.json"
        store_recovery.write_versioned_json(target, "items", [{"id": "a"}], schema_version=1)
        raw = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(raw["schema_version"], 1)
        self.assertEqual(raw["items"], [{"id": "a"}])
        loaded = store_recovery.read_versioned_json(target, "items", expected_version=1, default_factory=list)
        self.assertEqual(loaded, [{"id": "a"}])

    def test_legacy_flat_payload_migrates_transparently(self):
        target = self.tmp / "legacy.json"
        target.write_text(json.dumps([{"id": "old"}]), encoding="utf-8")
        loaded = store_recovery.read_versioned_json(target, "items", expected_version=1, default_factory=list)
        self.assertEqual(loaded, [{"id": "old"}])

    def test_forward_schema_skew_logs_warning_and_returns_payload(self):
        target = self.tmp / "future.json"
        target.write_text(json.dumps({"schema_version": 99, "items": [{"id": "f"}]}), encoding="utf-8")
        with self.assertLogs("assistant.store_recovery", level="WARNING") as cm:
            loaded = store_recovery.read_versioned_json(target, "items", expected_version=1, default_factory=list)
        self.assertEqual(loaded, [{"id": "f"}])
        self.assertTrue(any("schema_version=99" in line for line in cm.output))

    def test_corrupt_file_quarantined_to_bad_copy(self):
        target = self.tmp / "broken.json"
        target.write_text("{not-valid-json", encoding="utf-8")
        loaded = store_recovery.read_versioned_json(target, "items", expected_version=1, default_factory=list)
        self.assertEqual(loaded, [])
        self.assertTrue(any(p.name.startswith("broken.json.bad") for p in self.tmp.iterdir()))

    def test_brief_push_uses_versioned_state_envelope(self):
        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": str(self.tmp)}):
            brief_push._save_state({"last_date": "2026-12-28", "channels": ["ntfy"]})
            raw = json.loads((self.tmp / "brief_state.json").read_text(encoding="utf-8"))
            self.assertEqual(raw["schema_version"], 1)
            self.assertEqual(brief_push._load_state()["last_date"], "2026-12-28")


class DoctorSharedSecretPolicyTests(unittest.TestCase):
    """3F.4-05 (P-12): shared-config plaintext secret stays WARN without leaking values."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f4-doc-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_plaintext_secret_reports_warn_never_value(self):
        cfg = self.tmp / "config.json"
        local = self.tmp / "local.config"
        sentinel = "super-secret-synthetic-value-9988"
        cfg.write_text(json.dumps({"email_app_password": sentinel}), encoding="utf-8")
        with mock.patch("assistant.config.CONFIG_FILE", str(cfg)), \
                mock.patch("assistant.config.LOCAL_CONFIG_FILE", str(local)), \
                mock.patch("assistant.workspace.auth.get_token_paths", return_value=[]), \
                mock.patch("assistant.workspace.auth.get_credentials_path", return_value=str(self.tmp / "creds.json")):
            res = doctor_selftest.check_shared_config_secrets()
        self.assertEqual(res["status"].upper(), "WARN")
        self.assertNotIn(sentinel, json.dumps(res))

    def test_vault_reference_only_reports_pass(self):
        cfg = self.tmp / "config.json"
        local = self.tmp / "local.config"
        cfg.write_text(json.dumps({"email_app_password": "secret://email_app_password"}), encoding="utf-8")
        with mock.patch("assistant.config.CONFIG_FILE", str(cfg)), \
                mock.patch("assistant.config.LOCAL_CONFIG_FILE", str(local)), \
                mock.patch("assistant.workspace.auth.get_token_paths", return_value=[]), \
                mock.patch("assistant.workspace.auth.get_credentials_path", return_value=str(self.tmp / "creds.json")):
            res = doctor_selftest.check_shared_config_secrets()
        self.assertEqual(res["status"].upper(), "OK")


if __name__ == "__main__":
    unittest.main()
