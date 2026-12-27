"""WP-3F.3 regression suite: Channels, Webhook Idempotency, Async WhatsApp, Push, Briefs & Reminders.

100% isolated: temp SQLite DBs, synthetic HMAC secrets, fake transports, zero
live webhooks, SMS, WhatsApp, ntfy, Web Push, or Telegram calls.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from assistant import brief_push, reminders, web_api, web_push
from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.channels import whatsapp
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


def _wa_sig(secret: str, raw: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def _twilio_sig(auth_token: str, url: str, form: dict) -> str:
    data = url + "".join(k + form[k] for k in sorted(form))
    digest = hmac.new(auth_token.encode("utf-8"), data.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


class WebhookIdempotencyAndAsyncWhatsAppTests(unittest.TestCase):
    """3F.3-01, 3F.3-02 (DEF-12), 3F.3-03 (2H-14)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-wp3f3-")
        self.store = ControlStore(Path(self.tmp) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.sec = ApiSecurity(self.store, trust_local=True, trusted_hosts=("testserver", "127.0.0.1"))
        self.client = TestClient(create_app(control=self.plane, security=self.sec))

    def tearDown(self):
        whatsapp.stop_inbound_worker(timeout=1.0)
        self.plane.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_store_claim_dedupe_ttl_and_release(self):
        self.assertTrue(self.store.claim_webhook_event("whatsapp", "wamid.1", ttl_seconds=60))
        self.assertFalse(self.store.claim_webhook_event("whatsapp", "wamid.1", ttl_seconds=60))
        # Different provider with same id is allowed.
        self.assertTrue(self.store.claim_webhook_event("sms", "wamid.1", ttl_seconds=60))
        # Release allows retry.
        self.store.release_webhook_event("whatsapp", "wamid.1")
        self.assertTrue(self.store.claim_webhook_event("whatsapp", "wamid.1", ttl_seconds=60))
        # Expired entry is pruned and re-claimable.
        with self.store._lock:
            self.store._connection.execute(
                "UPDATE webhook_idempotency SET expires_at = ? WHERE event_id = 'wamid.1'",
                (time.time() - 5,),
            )
            self.store._connection.commit()
        self.assertEqual(self.store.prune_webhook_events(), 2)
        self.assertTrue(self.store.claim_webhook_event("whatsapp", "wamid.1", ttl_seconds=60))

    def test_whatsapp_dedupe_and_fast_async_ack(self):
        secret = "synth-wa-app-secret"
        payload = {
            "entry": [{"changes": [{"value": {"messages": [{
                "id": "wamid.ABC123",
                "from": "15551234567",
                "type": "text",
                "text": {"body": "status please"},
            }]}}]}]
        }
        raw = json.dumps(payload).encode("utf-8")
        started = threading.Event()
        release = threading.Event()
        handled = []

        def _slow_route(channel, sender, text):
            handled.append((channel, sender, text))
            started.set()
            release.wait(timeout=2.0)
            return "All systems green"

        with mock.patch("assistant.api.app.get_setting", side_effect=lambda k, d=None: True if k == "whatsapp_enabled" else (secret if k == "whatsapp_app_secret" else d)), \
                mock.patch("assistant.channels.route_text", side_effect=_slow_route), \
                mock.patch("assistant.channels.whatsapp.send", return_value=True) as wa_send:
            # First delivery returns immediately with queued=1 (does NOT block on _slow_route).
            r1 = self.client.post(
                "/api/webhooks/whatsapp",
                content=raw,
                headers={"Content-Type": "application/json", "X-Hub-Signature-256": _wa_sig(secret, raw)},
            )
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.json(), {"ok": True, "queued": 1, "duplicates": 0, "dropped": 0})
            self.assertTrue(started.wait(timeout=2.0))

            # Duplicate retry is ignored without queuing or invoking handler a second time.
            r2 = self.client.post(
                "/api/webhooks/whatsapp",
                content=raw,
                headers={"Content-Type": "application/json", "X-Hub-Signature-256": _wa_sig(secret, raw)},
            )
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.json(), {"ok": True, "queued": 0, "duplicates": 1, "dropped": 0})

            release.set()
            self.assertTrue(whatsapp.drain_inbound_queue(timeout=3.0))

        self.assertEqual(len(handled), 1)
        self.assertEqual(wa_send.call_count, 1)

    def test_whatsapp_bad_signature_rejected(self):
        raw = b'{"entry":[]}'
        with mock.patch("assistant.api.app.get_setting", side_effect=lambda k, d=None: True if k == "whatsapp_enabled" else ("synth-secret" if k == "whatsapp_app_secret" else d)):
            r = self.client.post(
                "/api/webhooks/whatsapp",
                content=raw,
                headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=deadbeef"},
            )
        self.assertEqual(r.status_code, 403)

    def test_sms_messagesid_deduplication(self):
        auth = "synth-twilio-auth"
        url = "http://testserver/api/webhooks/sms"
        form = {"MessageSid": "SM1234567890", "From": "+15550001111", "Body": "hi"}
        sig = _twilio_sig(auth, url, form)
        with mock.patch("assistant.api.app.get_setting", side_effect=lambda k, d=None: True if k == "sms_enabled" else (auth if k == "twilio_auth_token" else d)), \
                mock.patch("assistant.channels.route_text", return_value="Hello back") as rt:
            r1 = self.client.post("/api/webhooks/sms", data=form, headers={"X-Twilio-Signature": sig})
            r2 = self.client.post("/api/webhooks/sms", data=form, headers={"X-Twilio-Signature": sig})
        self.assertEqual(r1.status_code, 200)
        self.assertIn("Hello back", r1.text)
        self.assertEqual(r2.status_code, 200)
        self.assertNotIn("Hello back", r2.text)
        self.assertEqual(rt.call_count, 1)


class PushReminderBriefAndTelegramTests(unittest.TestCase):
    """3F.3-04, 3F.3-05 (T-087), 3F.3-06 (Telegram decommissioned), DEF-13/DEF-19."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-wp3f3-st-")
        self.rem_path = str(Path(self.tmp) / "reminders.json")
        self.push_path = str(Path(self.tmp) / "push_subscriptions.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_reminders_and_push_migrate_legacy_lists_to_schema_v1(self):
        # Legacy flat list in reminders.json
        Path(self.rem_path).write_text(
            json.dumps([{"id": "r1", "chat_id": "local", "text": "Drink water", "fire_at": time.time() + 300}]),
            encoding="utf-8",
        )
        with mock.patch.object(reminders, "DATA_PATH", self.rem_path):
            self.assertEqual(len(reminders.pending("local")), 1)
            reminders.add("local", "Stretch", time.time() + 600)
        raw_rem = json.loads(Path(self.rem_path).read_text(encoding="utf-8"))
        self.assertEqual(raw_rem["schema_version"], 1)
        self.assertEqual(len(raw_rem["reminders"]), 2)

        # Legacy flat list in push_subscriptions.json
        Path(self.push_path).write_text(
            json.dumps([{"endpoint": "https://push.example.com/old", "keys": {}}]),
            encoding="utf-8",
        )
        with mock.patch.object(web_push, "DATA_PATH", self.push_path):
            self.assertEqual(web_push.subscriptions_count(), 1)
            web_push.subscribe({"endpoint": "https://push.example.com/new", "keys": {"p256dh": "abc"}})
        raw_push = json.loads(Path(self.push_path).read_text(encoding="utf-8"))
        self.assertEqual(raw_push["schema_version"], 1)
        self.assertEqual(len(raw_push["subscriptions"]), 2)

    def test_web_push_drops_dns_rebound_blocked_address(self):
        with mock.patch.object(web_push, "_check_address", side_effect=web_api.BlockedAddress("private IP")):
            res = web_push._push_one(
                {"endpoint": "https://rebind.example.com/sub", "keys": {}},
                {"title": "T", "message": "M"},
                "pem",
                "mailto:test@example.com",
            )
        self.assertEqual(res, "dead")

    def test_brief_push_sends_once_per_day_and_persists_state(self):
        sent_texts = []
        now = datetime.datetime(2026, 12, 27, 19, 0, 0)
        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": self.tmp}), \
                mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: True if k == "daily_brief_push_enabled" else (18 if k == "daily_brief_push_hour" else d)), \
                mock.patch("assistant.daily_brief.build_digest", return_value="Today: 3 tasks done."):
            r1 = brief_push.maybe_push(
                now=now,
                deliver=lambda now=None: brief_push.deliver_brief(now=now, ntfy_send=sent_texts.append),
            )
            r2 = brief_push.maybe_push(
                now=now,
                deliver=lambda now=None: brief_push.deliver_brief(now=now, ntfy_send=sent_texts.append),
            )
        self.assertEqual(r1["sent"], ["ntfy"])
        self.assertTrue(r2.get("skipped"))
        self.assertEqual(len(sent_texts), 1)

    def test_telegram_matrix_rows_remain_decommissioned(self):
        matrix = Path(__file__).resolve().parent.parent / "docs" / "phase3" / "FEATURE_HEALTH_MATRIX.md"
        text = matrix.read_text(encoding="utf-8")
        for row_id in ("T-118", "T-119", "B-13", "B-14", "I-21"):
            with self.subTest(row_id=row_id):
                matching = [line for line in text.splitlines() if line.startswith(f"| {row_id} |")]
                self.assertTrue(matching, f"Missing row {row_id}")
                self.assertIn("DECOMMISSIONED", matching[0])


if __name__ == "__main__":
    unittest.main()
