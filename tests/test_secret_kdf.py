"""Passphrase stretching: PBKDF2 for the vault and for backup bundles.

One SHA-256 of a passphrase is a dictionary attack away from the plaintext.
These tests pin the stretched derivation, and pin that a vault or bundle
written before it still opens.
"""

import base64
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from cryptography.fernet import Fernet

from assistant import secrets_backup
from assistant.control import secrets as secrets_module
from assistant.control.secrets import SecretStore
from assistant.control.store import ControlStore


class PassphraseStretchingTests(unittest.TestCase):

    def test_a_passphrase_is_not_one_sha256_away(self):
        key = secrets_module._coerce_key("correct horse battery")
        legacy = secrets_module._legacy_key("correct horse battery")

        self.assertNotEqual(legacy, key)
        self.assertTrue(secrets_module.is_fernet_key(key))
        # Same passphrase, same key: the environment key must reproduce.
        self.assertEqual(key, secrets_module._coerce_key("correct horse battery"))

    def test_a_real_fernet_key_is_used_as_is(self):
        real = Fernet.generate_key()

        self.assertEqual(real, secrets_module._coerce_key(real))

    def test_a_stretched_key_is_salted_per_backup(self):
        first = secrets_module.derive_key("pw", b"a" * 16)
        second = secrets_module.derive_key("pw", b"b" * 16)

        self.assertNotEqual(first, second)


class LegacyVaultTests(unittest.TestCase):

    def test_a_vault_written_before_pbkdf2_still_opens(self):
        folder = Path(tempfile.mkdtemp(prefix="vave-kdf-vault-"))
        store = ControlStore(folder / "control.db")
        try:
            legacy = Fernet(secrets_module._legacy_key("old passphrase"))
            store.save_secret(name="telegram_bot_token",
                              ciphertext=legacy.encrypt(b"tok123").decode(),
                              description="old", allowed_capabilities="",
                              updated_at=0.0)

            vault = SecretStore(store, key="old passphrase")
            self.assertEqual(
                "tok123",
                vault.reveal("telegram_bot_token", capability="*"))

            # New writes use the stretched key; the old row still reads.
            vault.put("email_app_password", "hunter2")
            self.assertEqual(
                "hunter2",
                vault.reveal("email_app_password", capability="*"))
            self.assertEqual(
                "tok123",
                vault.reveal("telegram_bot_token", capability="*"))
        finally:
            store.close()
            shutil.rmtree(folder, ignore_errors=True)


class BundleStretchingTests(unittest.TestCase):

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="vave-kdf-bundle-"))
        (self.folder / "secret.key").write_bytes(Fernet.generate_key())
        self.bundle = self.folder / "vault.backup"

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def _inner(self):
        return {
            "version": 1,
            "exported_at": 0.0,
            "key": base64.b64encode(
                (self.folder / "secret.key").read_bytes()).decode("ascii"),
            "cloud_keys": {},
            "secrets": [],
        }

    def test_two_exports_of_one_vault_do_not_share_a_key(self):
        secrets_backup.export_bundle(str(self.bundle), "pw", str(self.folder))
        first = self.bundle.read_bytes()
        secrets_backup.export_bundle(str(self.bundle), "pw", str(self.folder))
        second = self.bundle.read_bytes()

        self.assertNotEqual(first, second)
        self.assertEqual(1, secrets_backup.verify_bundle(
            str(self.bundle), "pw")["version"])

    def test_a_version_1_bundle_still_verifies(self):
        legacy = Fernet(secrets_module._legacy_key("pw")).encrypt(
            json.dumps(self._inner()).encode("utf-8"))
        self.bundle.write_bytes(legacy)

        info = secrets_backup.verify_bundle(str(self.bundle), "pw")

        self.assertEqual(1, info["version"])
        self.assertEqual(0, info["secrets"])

    def test_a_bundle_asking_for_absurd_stretching_is_refused(self):
        envelope = {
            "envelope": 2,
            "kdf": {"algorithm": "pbkdf2-sha256", "iterations": 10 ** 9,
                    "salt": base64.b64encode(b"0" * 16).decode("ascii")},
            "payload": "",
        }
        self.bundle.write_text(json.dumps(envelope), encoding="utf-8")

        with self.assertRaises(ValueError):
            secrets_backup.verify_bundle(str(self.bundle), "pw")

    def test_a_bundle_asking_for_no_stretching_is_refused(self):
        envelope = {
            "envelope": 2,
            "kdf": {"algorithm": "pbkdf2-sha256", "iterations": 1,
                    "salt": base64.b64encode(b"0" * 16).decode("ascii")},
            "payload": "",
        }
        self.bundle.write_text(json.dumps(envelope), encoding="utf-8")

        with self.assertRaises(ValueError):
            secrets_backup.verify_bundle(str(self.bundle), "pw")


if __name__ == "__main__":
    unittest.main()
