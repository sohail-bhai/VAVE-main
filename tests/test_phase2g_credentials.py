"""Synthetic-profile regressions for the Phase 2G credential foundation.

These tests use real SQLite/Fernet and actual config-file replacement. Google
consent and external transports are never invoked; no real secrets are needed.
"""
import concurrent.futures
import json
import os
import queue
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from cryptography.fernet import Fernet
from assistant import config
from assistant.control.secrets import SecretStore, SecretKeyError, SecretCorrupt, load_key
from assistant.control.store import ControlStore
from assistant.credential_migration import migrate_profile_config, stage_setting


class ProfileMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="vave-phase2g-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.primary = self.root / "config.json"
        self.local = self.root / "config.local.json"
        self.primary.write_text("{}", encoding="utf-8")
        self.store = ControlStore(self.root / "control.db")
        self.addCleanup(self.store.close)
        self.key = Fernet.generate_key()
        self.vault = SecretStore(self.store, key=self.key)
        for field, path in (("CONFIG_FILE", self.primary), ("LOCAL_CONFIG_FILE", self.local)):
            patcher = mock.patch.object(config, field, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        config.reset_config_cache()
        self.addCleanup(config.reset_config_cache)

    def write(self, shared, local=None):
        self.primary.write_text(json.dumps(shared), encoding="utf-8")
        if local is not None:
            self.local.write_text(json.dumps(local), encoding="utf-8")
        config.reset_config_cache()

    def read(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def test_active_sources_are_migrated_without_plaintext_copy(self):
        self.write({"email_app_password": "synthetic-mail", "user_name": "Test"},
                   {"cloud_api_keys": {"groq": "synthetic-cloud"}})
        self.assertEqual({"email_app_password", "cloud_api_keys_groq"},
                         set(self.vault.import_from_config()))
        self.assertEqual({"user_name": "Test"}, self.read(self.primary))
        refs = self.read(self.local)
        self.assertEqual("synthetic-mail", self.vault.resolve(refs["email_app_password"], capability="email.imap"))
        self.assertEqual("synthetic-cloud", self.vault.resolve(refs["cloud_api_keys"]["groq"], capability="model.cloud.chat"))
        self.assertNotIn("synthetic-", self.local.read_text())
        self.assertFalse(config._config_backup_path().exists())
        self.assertEqual([], self.vault.import_from_config())

    def test_local_overrides_empty_primary_default(self):
        self.write({"email_app_password": ""}, {"email_app_password": "local-synthetic"})
        self.assertEqual(["email_app_password"], migrate_profile_config(self.vault))
        self.assertNotIn("email_app_password", self.read(self.primary))

    def test_divergent_sources_and_explicit_empty_override_are_preserved(self):
        self.write({"email_app_password": "old-source", "cloud_api_key": "old-cloud"},
                   {"email_app_password": "different-source", "cloud_api_key": ""})
        before = (self.primary.read_bytes(), self.local.read_bytes())
        self.assertEqual([], migrate_profile_config(self.vault))
        self.assertEqual(before, (self.primary.read_bytes(), self.local.read_bytes()))
        self.assertEqual([], self.vault.names())

    def test_retired_telegram_never_imported(self):
        self.write({"telegram_bot_token": "synthetic-retired"})
        self.assertEqual([], migrate_profile_config(self.vault))
        self.assertFalse(self.vault.has("telegram_bot_token"))
        self.assertIn("telegram_bot_token", self.read(self.primary))

    def test_interrupted_local_publish_preserves_source_and_retry(self):
        self.write({"email_app_password": "synthetic-mail"})
        with mock.patch.object(config, "_atomic_write_text", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                migrate_profile_config(self.vault)
        self.assertEqual("synthetic-mail", self.read(self.primary)["email_app_password"])
        self.assertFalse(self.local.exists())
        self.assertEqual(["email_app_password"], migrate_profile_config(self.vault))
        self.assertNotIn("email_app_password", self.read(self.primary))

    def test_interrupted_primary_scrub_is_recoverable(self):
        self.write({"email_app_password": "synthetic-mail"})
        write = config._atomic_write_text
        def fail_primary(path, text, prefix):
            if Path(path) == self.primary:
                raise OSError("write interrupted")
            return write(path, text, prefix)
        with mock.patch.object(config, "_atomic_write_text", side_effect=fail_primary):
            with self.assertRaises(OSError):
                migrate_profile_config(self.vault)
        self.assertEqual("synthetic-mail", self.read(self.primary)["email_app_password"])
        self.assertEqual("secret://email_app_password", self.read(self.local)["email_app_password"])
        self.assertEqual(["email_app_password"], migrate_profile_config(self.vault))
        self.assertNotIn("email_app_password", self.read(self.primary))

    def test_invalid_or_missing_reference_is_never_scrubbed(self):
        self.write({"email_app_password": "secret://missing"})
        self.assertEqual([], migrate_profile_config(self.vault))
        self.assertEqual("secret://missing", self.read(self.primary)["email_app_password"])

    def test_existing_wrong_scope_not_widened_or_published(self):
        self.write({"email_app_password": "synthetic-mail"})
        self.vault.put("email_app_password", "synthetic-mail", allowed_capabilities="shell.run")
        self.assertEqual([], migrate_profile_config(self.vault))
        self.assertEqual("synthetic-mail", self.read(self.primary)["email_app_password"])
        self.assertEqual("shell.run", self.vault.describe("email_app_password")["allowed_capabilities"])

    def test_new_config_write_is_vaulted_and_failure_keeps_old_ref(self):
        with mock.patch("assistant.control.secrets._shared_secret_store", return_value=self.vault):
            config.update_setting("vave_server_token", "synthetic-old")
            old = self.read(self.local)["vave_server_token"]
            self.assertTrue(old.startswith("secret://"))
            with mock.patch.object(config, "_atomic_write_text", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    config.update_setting("vave_server_token", "synthetic-new")
            self.assertEqual(old, self.read(self.local)["vave_server_token"])
            self.assertEqual("synthetic-old", self.vault.resolve(old, capability="remote.request"))
            config.update_setting("vave_server_token", "synthetic-new")
            new = self.read(self.local)["vave_server_token"]
            self.assertNotEqual(old, new)
            self.assertEqual("synthetic-new", self.vault.resolve(new, capability="remote.request"))
            self.assertNotIn("synthetic-", self.local.read_text())

    def test_callback_migration_publish_failure_retries_without_overwrite(self):
        raw = {"email_app_password": "synthetic-mail"}
        get = lambda key, default=None: raw.get(key, default)
        with self.assertRaises(OSError):
            self.vault.import_from_config(get, lambda *_: (_ for _ in ()).throw(OSError("disk full")))
        self.assertEqual("synthetic-mail", raw["email_app_password"])
        self.assertTrue(self.store.list_secret_recovery())
        self.assertEqual(["email_app_password"], self.vault.import_from_config(get, raw.__setitem__))
        self.assertEqual([], self.store.list_secret_recovery())
        self.assertEqual("secret://email_app_password", raw["email_app_password"])

    def test_compare_insert_is_atomic_across_independent_connections(self):
        barrier = threading.Barrier(8)
        def attempt(index):
            with ControlStore(self.root / "control.db") as db:
                vault = SecretStore(db, key=self.key)
                barrier.wait(timeout=15)
                try:
                    vault.put("race", str(index), only_if_absent=True)
                    return index
                except ValueError:
                    return None
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt, range(8)))
        winners = [index for index in results if index is not None]
        self.assertEqual(1, len(winners))
        self.assertEqual(str(winners[0]), self.vault.reveal("race"))

    def test_missing_key_does_not_replace_existing_vault(self):
        self.vault.put("existing", "synthetic-secret")
        missing = self.root / "missing.key"
        with mock.patch.dict("os.environ", {"VAVE_SECRET_KEY": ""}), \
                mock.patch("assistant.control.secrets._default_key_path", return_value=missing):
            with self.assertRaises(SecretKeyError):
                SecretStore(self.store)
        self.assertFalse(missing.exists())
        self.assertEqual("synthetic-secret", self.vault.reveal("existing"))

    def test_cloud_provider_name_cannot_alias_another_row(self):
        with self.assertRaises(ValueError):
            stage_setting(self.vault, "cloud_api_keys", {"groq!": "x"})
        self.assertEqual([], self.vault.names())

    def test_google_explicit_migration_and_conflict(self):
        from assistant.workspace import auth
        legacy = self.root / "token.json"
        other = self.root / "token_workspace.json"
        legacy.write_text('{"token":"synthetic-old"}', encoding="utf-8")
        with mock.patch.object(auth, "get_token_paths", return_value=[str(other), str(legacy)]), \
                mock.patch.object(auth, "_get_secret_store", return_value=self.vault), \
                mock.patch.object(auth, "_creds_from_json", return_value=object()), \
                mock.patch("assistant.paths.data_dir", return_value=self.root):
            self.assertEqual("verified_copy", auth.migrate_legacy_token()["status"])
            self.assertTrue(legacy.exists())
            self.assertEqual("synthetic-old", json.loads(self.vault.reveal(auth.OAUTH_SECRET_NAME, capability="google.oauth"))["token"])
            self.assertEqual("verified_copy", auth.migrate_legacy_token()["status"])
            other.write_text('{"token":"different"}', encoding="utf-8")
            self.assertEqual("conflict", auth.migrate_legacy_token()["status"])
        self.assertEqual("synthetic-old", json.loads(self.vault.reveal(auth.OAUTH_SECRET_NAME, capability="google.oauth"))["token"])

    def test_google_vault_write_has_no_plaintext_fallback(self):
        from assistant.workspace import auth
        with mock.patch.object(auth, "_get_secret_store", return_value=self.vault), \
                mock.patch.object(auth, "get_project_root", return_value=str(self.root)):
            self.assertTrue(auth._save_token_secret('{"token":"synthetic-oauth"}'))
            self.assertTrue(auth.has_token())
            self.assertFalse((self.root / "token.json").exists())
            self.assertFalse((self.root / "token_workspace.json").exists())
            self.assertEqual('{"token":"synthetic-oauth"}', auth._load_token_secret())

    def test_scoped_integration_consumers_use_migrated_references(self):
        from assistant.channels import sms_twilio, whatsapp
        from assistant import cloud_brain, remote, web_push
        values = {"twilio_account_sid": "synthetic-sid", "twilio_auth_token": "synthetic-twilio",
                  "whatsapp_access_token": "synthetic-whatsapp", "whatsapp_verify_token": "synthetic-verify",
                  "vave_server_token": "synthetic-remote", "web_push_vapid_private": "synthetic-vapid",
                  "cloud_api_keys": {"groq": "synthetic-cloud"}}
        refs = {key: stage_setting(self.vault, key, value) for key, value in values.items()}
        get = lambda key, default=None: refs.get(key, default)
        with mock.patch("assistant.config.get_setting", side_effect=get), \
                mock.patch("assistant.remote.get_setting", side_effect=get), \
                mock.patch("assistant.control.secrets._shared_secret_store", return_value=self.vault):
            self.assertEqual("synthetic-sid", sms_twilio._config()["sid"])
            self.assertEqual("synthetic-twilio", sms_twilio._config()["token"])
            self.assertEqual("synthetic-whatsapp", whatsapp._config()["token"])
            self.assertEqual("synthetic-verify", whatsapp._config()["verify"])
            self.assertEqual("synthetic-cloud", cloud_brain.keys()["groq"])
            self.assertEqual("synthetic-remote", remote.RemoteControlPlane(host="127.0.0.1").token)
            self.assertEqual("synthetic-vapid", web_push._secret("web_push_vapid_private"))


class BackupBoundaryTests(unittest.TestCase):
    def test_settings_backup_never_copies_a_raw_credential(self):
        import tempfile as _tempfile
        from assistant import settings_transfer
        tmp = _tempfile.TemporaryDirectory(prefix="vave-2g-transfer-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        shared = root / "config.json"
        shared.write_text(json.dumps({"email_app_password": "synthetic-mail",
                                      "voice_rate": 170}), encoding="utf-8")
        with mock.patch.object(config, "CONFIG_FILE", shared):
            backup = settings_transfer._backup_active_config()
        text = Path(backup).read_text(encoding="utf-8")
        self.assertNotIn("synthetic-mail", text)
        self.assertEqual(170, json.loads(text)["voice_rate"])

    def test_ordinary_data_backup_keeps_vault_key_and_rows_out(self):
        from assistant import data_backup
        tmp = tempfile.TemporaryDirectory(prefix="vave-2g-backup-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "data"
        root.mkdir()
        store = ControlStore(root / "control.db")
        self.addCleanup(store.close)
        vault = SecretStore(store, key=Fernet.generate_key())
        vault.put("synthetic_row", "synthetic-value")
        store.save_secret_recovery("op-1", "synthetic_row", "ciphertext")
        store.close()
        (root / "secret.key").write_bytes(b"k" * 44)
        (root / "config.local.json").write_text('{"email_app_password": "secret://x"}', encoding="utf-8")
        (root / "push_subscriptions.json").write_text('[{"endpoint":"https://push.example/1","keys":{"auth":"secret"}}]', encoding="utf-8")
        (root / "manual.vault").write_text("vault-bundle", encoding="utf-8")
        (root / "config.pre-import.1234.bak").write_text("bak", encoding="utf-8")
        (root / "notes.json.bad-1").write_text("corrupt", encoding="utf-8")
        (root / "config.corrupt").write_text("corrupt", encoding="utf-8")
        (root / "notes.txt").write_text("kept", encoding="utf-8")
        archive = data_backup.create(out=Path(tmp.name) / "a.zip", root=root, keep=0)
        import sqlite3
        import zipfile
        with zipfile.ZipFile(archive) as opened:
            names = set(opened.namelist())
            self.assertNotIn("secret.key", names)
            self.assertNotIn("config.local.json", names)
            self.assertNotIn("push_subscriptions.json", names)
            self.assertNotIn("manual.vault", names)
            self.assertNotIn("config.pre-import.1234.bak", names)
            self.assertNotIn("notes.json.bad-1", names)
            self.assertNotIn("config.corrupt", names)
            self.assertIn("notes.txt", names)
            scratch = Path(tmp.name) / "db"
            scratch.mkdir()
            (scratch / "control.db").write_bytes(opened.read("control.db"))
        with mock.patch.dict("os.environ", {}, clear=False):
            conn = sqlite3.connect(str(scratch / "control.db"))
            try:
                self.assertEqual([], conn.execute("select name from secrets").fetchall())
                self.assertEqual([], conn.execute("select * from secret_recovery").fetchall())
            finally:
                conn.close()


class QueueCapacityTests(unittest.TestCase):
    def test_simultaneous_producers_never_exceed_capacity(self):
        from assistant.channels import base
        q = queue.Queue(maxsize=base.MAX_QUEUED_COMMANDS)
        with mock.patch.object(base, "_command_queue", q):
            with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
                values = list(pool.map(lambda n: base._enqueue_command(f"synthetic-{n}"), range(100)))
        self.assertEqual(base.MAX_QUEUED_COMMANDS, q.qsize())
        self.assertEqual(base.MAX_QUEUED_COMMANDS, sum(v is not None for v in values))


class CanaryLeakageSweepTests(unittest.TestCase):
    """2H-07 (L5/L8): synthetic canary secret never leaks to logs, DB, bus, or doctor."""

    def test_vault_canary_is_redacted_across_audit_journal_plane_bus_and_doctor(self):
        import json
        import os
        from assistant import audit, doctor, events, guard, task_journal
        from assistant.control import secrets
        from assistant.control.models import EventType
        from assistant.control.notifier import Notifier
        from assistant.control.service import ControlPlane
        from assistant.control.store import ControlStore

        canary = "canary-2h07-nonprefix-secret-9f8e7d6c5b"
        root = Path(tempfile.mkdtemp(prefix="vave-canary-sweep-"))
        self.addCleanup(shutil.rmtree, root, True)
        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": str(root)}):
            secrets.reset_shared_store()
            self.addCleanup(secrets.reset_shared_store)

            shared = secrets._shared_secret_store()
            shared.put("canary_api_key", canary, allowed_capabilities="web.search")
            self.assertEqual(canary, secrets.resolve_setting("secret://canary_api_key", capability="web.search"))

            audit_path = root / "logs" / "audit.jsonl"
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            old_audit = audit._audit_path
            audit.configure(audit_path, max_bytes=1024 * 1024, backup_count=1)
            self.addCleanup(setattr, audit, "_audit_path", old_audit)

            task_journal.record_task_attempt(
                request=f"fetch using {canary}",
                origin="mobile",
                model="local",
                tools_run=["web_search"],
                step_count=1,
                outcome="completed",
                reason=f"saw {canary}",
                reply=f"answer referencing {canary}",
            )
            audit.append({"event": "synthetic_error", "detail": f"Authorization failed with {canary}"})

            store = ControlStore(root / "control.db")
            plane = ControlPlane(store=store)
            self.addCleanup(plane.close)
            notifier = Notifier(plane, channels=[])
            self.addCleanup(notifier.close)
            plane.secrets.put("canary_plane_key", canary)
            plane.record(
                f"Action leaked {canary}",
                EventType.TASK_FAILED,
                metadata={"detail": f"raw={canary}"},
            )

            bus = events.EventBus()
            bus.emit(events.EVENT_ASSISTANT_RESPONSE, f"Msg {canary}", text=f"Payload {canary}")
            bus_evt = bus.get_nowait()

            guard_preview = guard._dry_run_result("web_request", {"body": f"token={canary}"}, "safe")
            doc_results = doctor.run_checks(
                include_packages=False, include_inference=False, include_runtime=False,
            )

            audit_text = audit_path.read_text(encoding="utf-8")
            self.assertNotIn(canary, audit_text)
            self.assertNotIn(canary, bus_evt.message)
            self.assertNotIn(canary, str(bus_evt.payload))
            self.assertNotIn(canary, str(guard_preview))
            self.assertNotIn(canary, json.dumps(doc_results))
            self.assertGreaterEqual(len(store.list_notifications()), 1)

            for table in ("activity_events", "notifications", "tasks", "task_steps"):
                rows = store._rows(f"SELECT * FROM {table}")
                self.assertNotIn(canary, str([tuple(r) for r in rows]))


class SecretGrantConcurrencyTests(unittest.TestCase):
    """2H-07: concurrent redeem_grant barrier lets exactly one thread consume a single-use lease."""

    def test_eight_thread_redeem_race_allows_exactly_one_success(self):
        from assistant.control.models import Helper
        from assistant.control.service import ControlPlane
        from assistant.control.store import ControlStore

        folder = Path(tempfile.mkdtemp(prefix="vave-redeem-race-"))
        self.addCleanup(shutil.rmtree, folder, True)
        store = ControlStore(folder / "control.db")
        plane = ControlPlane(store=store)
        self.addCleanup(plane.close)

        helper = Helper(name="helper-race", capabilities=["web.search"])
        plane.store.save_helper(helper)
        plane.secrets.put("race_secret", "top-secret-race-value", allowed_capabilities="web.search")
        lease = plane.secret_broker.request_grant(helper.id, "race_secret", ttl_seconds=60)
        plane.secret_broker.approve_grant(lease["grant_id"])

        workers = 8
        barrier = threading.Barrier(workers)
        lock = threading.Lock()
        values = []
        denials = []

        def _attempt():
            barrier.wait(timeout=3.0)
            try:
                res = plane.secret_broker.redeem_grant(
                    lease["grant_id"], lease["grant_secret"], helper.id,
                )
                with lock:
                    values.append(res["value"])
            except PermissionError:
                with lock:
                    denials.append(True)

        threads = [threading.Thread(target=_attempt) for _ in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)

        self.assertEqual(["top-secret-race-value"], values)
        self.assertEqual(workers - 1, len(denials))


if __name__ == "__main__":
    unittest.main()
