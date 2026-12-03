"""Unit and integration tests for Execution Plan Round 2 features (R2.1-R2.5)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import (
    clipboard_history,
    daily_brief,
    focus_mode,
    notify_policy,
    settings_transfer,
)
from assistant.idle_unload import IdleModelUnloader


class ClipboardHistoryTests(unittest.TestCase):
    def setUp(self):
        clipboard_history.clear_clipboard_history()

    def tearDown(self):
        clipboard_history.clear_clipboard_history()

    def test_ring_buffer_caps_at_ten_and_deduplicates_adjacent(self):
        clipboard_history.record_clipboard_entry("first copy")
        dup = clipboard_history.record_clipboard_entry("first copy")
        self.assertFalse(dup["recorded"])
        self.assertEqual("duplicate", dup["reason"])

        for i in range(12):
            clipboard_history.record_clipboard_entry(f"item-{i}")
        items = clipboard_history.list_clipboard_history()
        self.assertEqual(10, len(items))
        self.assertEqual("item-11", items[0]["text"])
        self.assertEqual("item-2", items[-1]["text"])
        self.assertEqual("item-10", clipboard_history.get_clipboard_item(1)["text"])

    def test_secret_entries_are_rejected_and_never_stored(self):
        secrets = [
            "sk-abcdefghijklmnopqrstuvwxyz123456",
            "ghp_abcdefghijklmnopqrstuvwxyz123456",
            "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjMifQ.signaturevalue123",
            "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
            "https://alice:supersecret99@internal.example.com/repo",
            "api_key=my_very_secret_key_value_99",
        ]
        for secret in secrets:
            with self.subTest(sample=secret[:20]):
                res = clipboard_history.record_clipboard_entry(secret)
                self.assertFalse(res["recorded"])
                self.assertEqual("secret", res["reason"])
        self.assertEqual([], clipboard_history.list_clipboard_history())

    def test_format_clipboard_recall_supports_query_and_index(self):
        clipboard_history.record_clipboard_entry("Meeting notes at 3pm")
        clipboard_history.record_clipboard_entry("Deploy checklist ready")
        self.assertEqual("Meeting notes at 3pm", clipboard_history.format_clipboard_recall("meeting"))
        self.assertEqual("Deploy checklist ready", clipboard_history.format_clipboard_recall(index=0))
        summary = clipboard_history.format_clipboard_recall()
        self.assertIn("Deploy checklist ready", summary)


class FocusModeAndNotifyTests(unittest.TestCase):
    def test_focus_mode_window_expiry_and_notify_suppression(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "focus_mode.json"
            digest_path = Path(tmp) / "notify_digest.json"

            with mock.patch("assistant.focus_mode._state_path", return_value=state_path):
                status = focus_mode.start_focus(minutes=30, reason="Deep work", now=1000.0)
                self.assertTrue(status["active"])
                self.assertEqual(1800, status["remaining_seconds"])
                self.assertTrue(focus_mode.is_focus_active(now=1500.0))
                self.assertFalse(focus_mode.is_focus_active(now=2801.0))

                # Notify policy buffers ordinary/action notices during active focus,
                # while keeping critical security alerts unmuted.
                with mock.patch("assistant.focus_mode.is_focus_active", return_value=True):
                    self.assertEqual("buffer", notify_policy.decide("info", policy="all", quiet_hours=""))
                    self.assertEqual("buffer", notify_policy.decide("action", policy="all", quiet_hours=""))
                    self.assertEqual("send", notify_policy.decide("security", policy="all", quiet_hours=""))

                count = notify_policy.digest_add("Calendar reminder", urgency="info", path=digest_path)
                self.assertEqual(1, count)
                self.assertEqual(1, len(notify_policy.digest_peek(path=digest_path)))

                focus_mode.stop_focus()
                self.assertFalse(focus_mode.is_focus_active(now=1500.0))


class SettingsTransferTests(unittest.TestCase):
    def test_export_strips_secrets_and_import_preserves_local_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            export_path = Path(tmp) / "exported.json"
            seed = {
                "user_name": "Sohail",
                "assistant_name": "VAVE",
                "voice_rate": 185,
                "high_contrast": True,
                "telegram_bot_token": "secret-bot-token-xyz",
                "telegram_chat_id": "999999",
                "cloud_api_key": "gsk_supersecretkeyvalue12345",
                "cloud_api_keys": {"groq": "gsk_supersecretkeyvalue12345"},
                "email_app_password": "app-pw-value",
                "vave_data_dir": r"E:\private\profile",
            }
            cfg_path.write_text(json.dumps(seed), encoding="utf-8")

            import assistant.config as cfg_mod
            local_path = Path(tmp) / "config.local.json"
            local_path.write_text(json.dumps({
                "telegram_bot_token": "secret-bot-token-xyz",
                "cloud_api_key": "gsk_supersecretkeyvalue12345",
            }), encoding="utf-8")
            with mock.patch.object(cfg_mod, "CONFIG_FILE", cfg_path), \
                    mock.patch.object(cfg_mod, "LOCAL_CONFIG_FILE", local_path):
                cfg_mod.reset_config_cache()
                bundle = settings_transfer.export_non_secret_settings(export_path)
                self.assertEqual(1, bundle["version"])
                self.assertEqual(185, bundle["settings"]["voice_rate"])
                for forbidden in (
                    "telegram_bot_token",
                    "telegram_chat_id",
                    "cloud_api_key",
                    "cloud_api_keys",
                    "email_app_password",
                    "vave_data_dir",
                ):
                    self.assertNotIn(forbidden, bundle["settings"])

                # Modify exported copy safely and re-import while preserving secrets
                bundle["settings"]["voice_rate"] = 160
                bundle["settings"]["high_contrast"] = False
                export_path.write_text(json.dumps(bundle), encoding="utf-8")

                result = settings_transfer.import_non_secret_settings(export_path, backup=True)
                self.assertIn("voice_rate", result["applied"])
                self.assertTrue(Path(result["backup_path"]).exists())

                reloaded = cfg_mod.load_config()
                self.assertEqual(160, reloaded["voice_rate"])
                self.assertEqual("secret-bot-token-xyz", reloaded["telegram_bot_token"])
                self.assertEqual("gsk_supersecretkeyvalue12345", reloaded["cloud_api_key"])
                cfg_mod.reset_config_cache()

    def test_validate_rejects_secret_smuggling_and_bad_types(self):
        bad_secret = {"version": 1, "settings": {"telegram_bot_token": "leak"}}
        ok, errs = settings_transfer.validate_settings_bundle(bad_secret)
        self.assertFalse(ok)
        self.assertTrue(any("Secret" in e for e in errs))

        bad_type = {"version": 1, "settings": {"voice_rate": "not-an-int"}}
        ok2, errs2 = settings_transfer.validate_settings_bundle(bad_type)
        self.assertFalse(ok2)
        self.assertTrue(any("Invalid type" in e for e in errs2))


class IdleUnloadAndDigestTests(unittest.TestCase):
    def test_idle_model_unloader_fires_once_after_timeout(self):
        unloader = IdleModelUnloader()
        unloader.record_activity("qwen2.5:7b", now=100.0)

        with mock.patch("assistant.idle_unload.urllib.request.urlopen") as req_open:
            # Too early
            self.assertFalse(unloader.maybe_unload_if_idle(now=250.0, timeout_minutes=5.0))
            req_open.assert_not_called()

            # Past 5 minute idle threshold
            ctx = mock.MagicMock()
            req_open.return_value.__enter__.return_value = ctx
            self.assertTrue(unloader.maybe_unload_if_idle(now=405.0, timeout_minutes=5.0))
            req_open.assert_called_once()
            sent_req = req_open.call_args.args[0]
            body = json.loads(sent_req.data.decode("utf-8"))
            self.assertEqual({"model": "qwen2.5:7b", "prompt": "", "stream": False, "keep_alive": 0}, body)

            # Second tick while still unloaded must not spam Ollama
            self.assertFalse(unloader.maybe_unload_if_idle(now=500.0, timeout_minutes=5.0))
            self.assertEqual(1, req_open.call_count)

    def test_build_digest_combines_work_notices_and_receipts(self):
        sample_entries = [
            {"ts": 9999999999, "request": "open notepad", "outcome": "completed"},
        ]
        with mock.patch("assistant.daily_brief.entries_today", return_value=sample_entries), \
                mock.patch("assistant.notify_policy.digest_peek", return_value=[{"text": "Email arrived", "urgency": "info"}]), \
                mock.patch("assistant.receipts.recent", return_value=[{"kind": "restore_file"}, {"kind": "restore_file"}]), \
                mock.patch("assistant.focus_mode.focus_status", return_value={"active": True, "remaining_seconds": 600, "until": 999.0, "reason": "Coding"}):
            digest = daily_brief.build_digest()

        self.assertIn("Today I recorded 1 request", digest)
        self.assertIn("Held notices (1): Email arrived", digest)
        self.assertIn("2 reversible changes ready", digest)
        self.assertIn("Focus mode active (10 min remaining)", digest)


if __name__ == "__main__":
    unittest.main()
