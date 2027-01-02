"""WP-3F.3 reliability regression suite (failing-first reproductions).

Covers every external reviewer finding and newly discovered WP-3F.3 defect:
- DEF-61: reminders add/cancel/fire silent persistence failure & fail-closed read
- DEF-62: reminder ID collision at identical time & cross-chat deletion on fire()
- DEF-63: future schema v2 downgraded to v1 losing unknown metadata
- DEF-64: local reminder commands, GUI reminder listing/cancel wiring,
          route_text() None-deref on failed add, undelivered reminder firing
- DEF-65: brief_push calling nonexistent NtfyChannel.target()/_publish(),
          NtfyChannel bare urllib, concurrency double-send, state write failure
- DEF-66: webhook durable acceptance / failed processing claim release /
          outbound failure not re-running side effects / SMS failure release
- DEF-67: web_push silent write failures & Notifier False-return stats

100% isolated: temp directories, synthetic clocks, fake transports.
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

from assistant import brief_push, reminders, store_recovery, web_push
from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.channels import base as ch_base
from assistant.channels import whatsapp
from assistant.control.models import EventType
from assistant.control.notifier import Notification, Notifier, NtfyChannel
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


def _wa_sig(secret: str, raw: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def _twilio_sig(auth_token: str, url: str, form: dict) -> str:
    data = url + "".join(k + form[k] for k in sorted(form))
    digest = hmac.new(auth_token.encode("utf-8"), data.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


class ReminderReliabilityTests(unittest.TestCase):
    """DEF-61, DEF-62, DEF-63: Reminder persistence, IDs, isolation, schema."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f3-rem-"))
        self.store_path = str(self.tmp / "reminders.json")
        self._p = mock.patch.object(reminders, "DATA_PATH", self.store_path)
        self._p.start()

    def tearDown(self):
        self._p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_returns_none_when_persistence_fails(self):
        with mock.patch.object(
            store_recovery, "write_versioned_json", side_effect=OSError("disk full")
        ):
            res = reminders.add("local", "stretch", time.time() + 60)
        self.assertIsNone(res)

    def test_cancel_returns_none_when_persistence_fails(self):
        entry = reminders.add("local", "tea", time.time() + 60)
        self.assertIsNotNone(entry)
        with mock.patch.object(
            store_recovery, "write_versioned_json", side_effect=OSError("read-only")
        ):
            res = reminders.cancel(entry["id"], chat_id="local")
        self.assertIsNone(res)
        # Original reminder must still be present.
        self.assertEqual(1, len(reminders.pending("local")))

    def test_fire_returns_none_when_persistence_fails(self):
        entry = reminders.add("local", "tea", time.time() - 5)
        self.assertIsNotNone(entry)
        with mock.patch.object(
            store_recovery, "write_versioned_json", side_effect=OSError("read-only")
        ):
            res = reminders.fire(entry)
        self.assertIsNone(res)

    def test_same_timestamp_creates_distinct_ids(self):
        fixed_now = 1_700_000_000.123
        fire_at = fixed_now + 600
        with mock.patch.object(reminders, "_now", return_value=fixed_now):
            r1 = reminders.add("chat:a", "first", fire_at)
            r2 = reminders.add("chat:b", "second", fire_at)
        self.assertIsNotNone(r1)
        self.assertIsNotNone(r2)
        self.assertNotEqual(r1["id"], r2["id"])

    def test_fire_does_not_remove_other_chat_reminder_with_same_id(self):
        raw = {
            "schema_version": 1,
            "reminders": [
                {"id": "dup-1", "chat_id": "chat:a", "text": "A", "fire_at": 100.0},
                {"id": "dup-1", "chat_id": "chat:b", "text": "B", "fire_at": 100.0},
            ],
        }
        Path(self.store_path).write_text(json.dumps(raw), encoding="utf-8")
        reminders.fire({"id": "dup-1", "chat_id": "chat:a", "text": "A", "fire_at": 100.0})
        remaining = reminders.pending()
        self.assertEqual([("chat:b", "B")], [(e["chat_id"], e["text"]) for e in remaining])

    def test_future_schema_v2_is_preserved_and_not_downgraded(self):
        v2 = {
            "schema_version": 2,
            "future_meta": {"owner_note": "keep-me"},
            "reminders": [
                {"id": "r-v2", "chat_id": "local", "text": "future item", "fire_at": time.time() + 300}
            ],
        }
        Path(self.store_path).write_text(json.dumps(v2), encoding="utf-8")
        # Attempting to add or cancel must fail closed without rewriting as v1.
        self.assertIsNone(reminders.add("local", "new item", time.time() + 600))
        self.assertIsNone(reminders.cancel("r-v2", chat_id="local"))
        after = json.loads(Path(self.store_path).read_text(encoding="utf-8"))
        self.assertEqual(2, after["schema_version"])
        self.assertEqual({"owner_note": "keep-me"}, after["future_meta"])
        self.assertEqual(1, len(after["reminders"]))

    def test_unreadable_file_is_not_overwritten_by_add(self):
        Path(self.store_path).write_text(json.dumps({"schema_version": 1, "reminders": []}), encoding="utf-8")
        orig_read = Path.read_text

        def _fail_read(self_path, *args, **kwargs):
            if str(self_path) == self.store_path:
                raise PermissionError("access denied")
            return orig_read(self_path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", _fail_read):
            self.assertIsNone(reminders.add("local", "should fail", time.time() + 60))

    def test_parse_when_uses_overridden_now_and_rejects_invalid_duration(self):
        fixed = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=fixed):
            when_zero, _ = reminders.parse_when("in 0 minutes tea")
            self.assertIsNone(when_zero)
            when_ok, rest = reminders.parse_when("in 15 mins tea")
            self.assertEqual(fixed + 900.0, when_ok["fire_at"])
            self.assertEqual("tea", rest)


class ReminderDeliveryAndLocalUxTests(unittest.TestCase):
    """DEF-64: route_text None guard, delivery ack, local commands."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f3-ux-"))
        self.store_path = str(self.tmp / "reminders.json")
        self._p = mock.patch.object(reminders, "DATA_PATH", self.store_path)
        self._p.start()

    def tearDown(self):
        self._p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_route_text_reports_failure_when_reminder_add_fails(self):
        with mock.patch("assistant.channels.base.peers_for", return_value="owner"), \
             mock.patch("assistant.chat_memory.remember"), \
             mock.patch("assistant.chat_memory.recall", return_value=None), \
             mock.patch("assistant.reminders.add", return_value=None):
            reply = ch_base.route_text("whatsapp", "15550001", "remind me in 10 minutes tea")
        self.assertIsInstance(reply, str)
        self.assertIn("could not save", reply.lower())

    def test_reminder_worker_keeps_reminder_when_delivery_fails(self):
        entry = reminders.add("whatsapp:1555", "check stove", time.time() - 5)
        self.assertIsNotNone(entry)
        with mock.patch("assistant.channels.base.deliver_reply", return_value=False):
            fired = ch_base._deliver_due_reminders()
        self.assertEqual(0, fired)
        # Reminder must still be pending for retry when channel recovers.
        self.assertEqual(1, len(reminders.pending("whatsapp:1555")))

    def test_reminder_worker_fires_only_when_delivery_succeeds(self):
        entry = reminders.add("whatsapp:1555", "check stove", time.time() - 5)
        self.assertIsNotNone(entry)
        with mock.patch("assistant.channels.base.deliver_reply", return_value=True):
            fired = ch_base._deliver_due_reminders()
        self.assertEqual(1, fired)
        self.assertEqual([], reminders.pending("whatsapp:1555"))

    def test_local_command_create_list_cancel_reminders(self):
        from assistant import commands
        spoken = []
        with mock.patch.object(commands, "speak", side_effect=spoken.append):
            self.assertTrue(commands.handle_reminder_command("remind me in 20 minutes stretch"))
            self.assertTrue(commands.handle_reminder_command("list reminders"))
            items = reminders.pending("local")
            self.assertEqual(1, len(items))
            rid = items[0]["id"]
            self.assertTrue(commands.handle_reminder_command(f"cancel reminder {rid}"))
            self.assertEqual([], reminders.pending("local"))
        self.assertTrue(any("reminder set" in s.lower() for s in spoken))
        self.assertTrue(any("stretch" in s.lower() for s in spoken))
        self.assertTrue(any("cancelled" in s.lower() for s in spoken))

    def test_execute_single_command_routes_reminder_without_llm(self):
        from assistant import commands
        spoken = []
        with mock.patch.object(commands, "speak", side_effect=spoken.append), \
             mock.patch.object(commands, "ask_ai") as ask_ai_mock:
            handled = commands.execute_single_command("remind me in 30 minutes hydrate")
        self.assertTrue(handled)
        ask_ai_mock.assert_not_called()
        self.assertEqual(1, len(reminders.pending("local")))
        self.assertTrue(any("hydrate" in s.lower() for s in spoken))

    def test_daily_missed_reminder_rolls_past_now_and_restart_persists(self):
        now = 1_700_200_000.0
        with mock.patch.object(reminders, "_now", return_value=now - 3 * 86400):
            entry = reminders.add("local", "meds", {"fire_at": now - 3 * 86400 + 60, "repeat": "daily"})
        self.assertIsNotNone(entry)
        with mock.patch.object(reminders, "_now", return_value=now):
            updated = reminders.fire(entry)
        self.assertIsNotNone(updated)
        self.assertGreater(updated["fire_at"], now)
        # Simulated restart reads directly from disk.
        reloaded = reminders.pending("local")
        self.assertEqual(1, len(reloaded))
        self.assertEqual(entry["id"], reloaded[0]["id"])
        self.assertGreater(reloaded[0]["fire_at"], now)

    def test_capacity_refuses_evicting_active_future_reminders(self):
        now = time.time()
        raw = {
            "schema_version": 1,
            "reminders": [
                {"id": f"r-{i}", "chat_id": "local", "text": f"t-{i}", "fire_at": now + 3600 + i}
                for i in range(reminders.MAX_REMINDERS)
            ],
        }
        Path(self.store_path).write_text(json.dumps(raw), encoding="utf-8")
        self.assertIsNone(reminders.add("local", "overflow", now + 9999))
        self.assertEqual(reminders.MAX_REMINDERS, len(reminders.pending("local")))


class BriefPushAndNotifierTests(unittest.TestCase):
    """DEF-65 & DEF-67: brief_push real NtfyChannel path, lock, schema, notifier False."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f3-brief-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_brief_push_uses_real_ntfy_channel_without_attribute_error(self):
        sent_calls = []

        def _fake_send(url, body, headers):
            sent_calls.append((url, body, headers))
            return True

        def _setting(k, d=None):
            vals = {
                "ntfy_enabled": True,
                "ntfy_topic": "alina-test-topic",
                "ntfy_server": "https://ntfy.example",
                "daily_brief_push_enabled": True,
                "daily_brief_push_hour": 0,
            }
            return vals.get(k, d)

        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": str(self.tmp)}), \
             mock.patch("assistant.config.get_setting", side_effect=_setting), \
             mock.patch("assistant.daily_brief.build_digest", return_value="Morning brief"), \
             mock.patch("assistant.control.notifier.NtfyChannel._send_http", side_effect=_fake_send):
            res = brief_push.deliver_brief(now=datetime.datetime(2026, 12, 28, 19, 0))
        self.assertEqual(["ntfy"], res["sent"])
        self.assertEqual(1, len(sent_calls))
        self.assertIn("alina-test-topic", sent_calls[0][0])

    def test_ntfy_send_http_uses_open_checked_safeguards(self):
        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, n=-1):
                return b"ok"

        ch = NtfyChannel(topic="t", server="https://ntfy.example", enabled=True)
        with mock.patch("assistant.web_api.open_checked", return_value=_Resp()) as oc_mock:
            ok = ch._send_http("https://ntfy.example/t", "hi", {"Title": "ALINA"})
        self.assertTrue(ok)
        kwargs = oc_mock.call_args.kwargs
        self.assertTrue(kwargs["block_downgrade"])
        self.assertTrue(kwargs["reject_cross_origin_credentials"])
        self.assertFalse(kwargs["allow_private"])

    def test_brief_push_concurrent_calls_send_once(self):
        calls = []
        barrier = threading.Barrier(2)

        def _slow_deliver(now=None):
            calls.append(1)
            time.sleep(0.05)
            return {"text": "hi", "sent": ["ntfy"]}

        def _setting(k, d=None):
            return {"daily_brief_push_enabled": True, "daily_brief_push_hour": 0}.get(k, d)

        results = []

        def _worker():
            barrier.wait()
            results.append(brief_push.maybe_push(
                now=datetime.datetime(2026, 12, 28, 19, 0),
                deliver=_slow_deliver,
            ))

        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": str(self.tmp)}), \
             mock.patch("assistant.config.get_setting", side_effect=_setting):
            t1 = threading.Thread(target=_worker)
            t2 = threading.Thread(target=_worker)
            t1.start(); t2.start()
            t1.join(); t2.join()
        self.assertEqual(1, len(calls))
        self.assertEqual(1, sum(1 for r in results if r.get("sent")))

    def test_brief_push_future_schema_v2_preserved(self):
        state_file = self.tmp / "brief_state.json"
        state_file.write_text(
            json.dumps({"schema_version": 2, "extra": "keep", "state": {"last_date": "2026-12-27"}}),
            encoding="utf-8",
        )
        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": str(self.tmp)}):
            saved = brief_push._save_state({"last_date": "2026-12-28"})
        self.assertFalse(saved)
        after = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertEqual(2, after["schema_version"])
        self.assertEqual("keep", after["extra"])

    def test_notifier_counts_explicit_false_return_as_failed(self):
        store = ControlStore(self.tmp / "control.db")
        plane = ControlPlane(store=store)

        class _FailChannel:
            name = "failchan"

            def deliver(self, notif):
                return False

        notifier = Notifier(plane, channels=[_FailChannel()])
        try:
            plane.record("Something failed to deliver", EventType.TASK_FAILED)
            self.assertTrue(notifier.flush(timeout=5.0))
            self.assertEqual(0, notifier.delivery_stats["delivered"])
            self.assertEqual(1, notifier.delivery_stats["failed"])
        finally:
            notifier.close()
            plane.close()


class WebPushPersistenceTests(unittest.TestCase):
    """DEF-67: web_push subscribe/unsubscribe fail honestly on write errors & future schema."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f3-wp-"))
        self.sub_path = str(self.tmp / "push_subscriptions.json")
        self._p = mock.patch.object(web_push, "DATA_PATH", self.sub_path)
        self._p.start()

    def tearDown(self):
        self._p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_subscribe_raises_on_persistence_failure(self):
        with mock.patch.object(
            store_recovery, "write_versioned_json", side_effect=OSError("disk full")
        ):
            with self.assertRaises(OSError):
                web_push.subscribe({"endpoint": "https://push.example.com/sub/1", "keys": {}})

    def test_unsubscribe_returns_false_on_persistence_failure(self):
        web_push.subscribe({"endpoint": "https://push.example.com/sub/1", "keys": {}})
        with mock.patch.object(
            store_recovery, "write_versioned_json", side_effect=OSError("read-only")
        ):
            ok = web_push.unsubscribe("https://push.example.com/sub/1")
        self.assertFalse(ok)
        self.assertEqual(1, web_push.subscriptions_count())

    def test_future_schema_v2_preserved(self):
        Path(self.sub_path).write_text(
            json.dumps({
                "schema_version": 2,
                "future": True,
                "subscriptions": [{"endpoint": "https://push.example.com/sub/v2", "keys": {}}],
            }),
            encoding="utf-8",
        )
        with self.assertRaises(store_recovery.UnsupportedSchemaError):
            web_push.subscribe({"endpoint": "https://push.example.com/sub/new", "keys": {}})
        self.assertFalse(web_push.unsubscribe("https://push.example.com/sub/v2"))
        after = json.loads(Path(self.sub_path).read_text(encoding="utf-8"))
        self.assertEqual(2, after["schema_version"])
        self.assertTrue(after["future"])


class WebhookReliabilityTests(unittest.TestCase):
    """DEF-66: failed processing releases claim; outbound failure never re-runs side effect."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-wp3f3-wh-")
        self.store = ControlStore(Path(self.tmp) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.sec = ApiSecurity(self.store, trust_local=True, trusted_hosts=("testserver", "127.0.0.1"))
        self.client = TestClient(create_app(control=self.plane, security=self.sec))

    def tearDown(self):
        whatsapp.stop_inbound_worker(timeout=1.0)
        self.plane.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_whatsapp_failed_processing_releases_claim_for_retry(self):
        secret = "synth-wa-secret"
        payload = {
            "entry": [{"changes": [{"value": {"messages": [{
                "id": "wamid.RETRY1",
                "from": "15551230000",
                "type": "text",
                "text": {"body": "hello"},
            }]}}]}]
        }
        raw = json.dumps(payload).encode("utf-8")
        headers = {"X-Hub-Signature-256": _wa_sig(secret, raw), "Content-Type": "application/json"}
        attempts = []

        def _flaky_route(ch, sender, text):
            attempts.append(text)
            if len(attempts) == 1:
                raise RuntimeError("transient router crash")
            return "recovered reply"

        def _setting(k, d=None):
            return {"whatsapp_enabled": True, "whatsapp_app_secret": secret}.get(k, d)

        with mock.patch("assistant.api.app.get_setting", side_effect=_setting), \
             mock.patch("assistant.channels.route_text", side_effect=_flaky_route), \
             mock.patch("assistant.channels.whatsapp.send", return_value=True):
            r1 = self.client.post("/api/webhooks/whatsapp", content=raw, headers=headers)
            self.assertEqual(200, r1.status_code)
            self.assertTrue(whatsapp.drain_inbound_queue(timeout=3.0))
            self.assertEqual(1, self.store.inbound_job_stats("whatsapp")["retry_pending"])
            # Duplicate webhook while retry_pending is deduplicated (no second job).
            r2 = self.client.post("/api/webhooks/whatsapp", content=raw, headers=headers)
            self.assertEqual(200, r2.status_code)
            self.assertEqual(1, r2.json()["duplicates"])
            # Once backoff passes, durable worker retries the exact same job and succeeds.
            self.assertTrue(
                whatsapp.process_one_durable(
                    self.store,
                    lambda s, t: (_flaky_route("whatsapp", s, t), "completed")[1],
                    provider="whatsapp",
                    now=time.time() + 60.0,
                )
            )
            self.assertEqual(1, self.store.inbound_job_stats("whatsapp")["completed"])
        self.assertEqual(2, len(attempts))

    def test_whatsapp_outbound_send_failure_does_not_rerun_route_text(self):
        secret = "synth-wa-secret"
        payload = {
            "entry": [{"changes": [{"value": {"messages": [{
                "id": "wamid.NOREPLAY1",
                "from": "15551230000",
                "type": "text",
                "text": {"body": "do side effect"},
            }]}}]}]
        }
        raw = json.dumps(payload).encode("utf-8")
        headers = {"X-Hub-Signature-256": _wa_sig(secret, raw), "Content-Type": "application/json"}
        attempts = []

        def _setting(k, d=None):
            return {"whatsapp_enabled": True, "whatsapp_app_secret": secret}.get(k, d)

        with mock.patch("assistant.api.app.get_setting", side_effect=_setting), \
             mock.patch("assistant.channels.route_text", side_effect=lambda *a: (attempts.append(1), "done")[1]), \
             mock.patch("assistant.channels.whatsapp.send", return_value=False):
            r1 = self.client.post("/api/webhooks/whatsapp", content=raw, headers=headers)
            self.assertEqual(200, r1.status_code)
            self.assertTrue(whatsapp.drain_inbound_queue(timeout=3.0))
            # Duplicate retry MUST NOT re-run route_text() after it already ran.
            r2 = self.client.post("/api/webhooks/whatsapp", content=raw, headers=headers)
            self.assertEqual(200, r2.status_code)
            self.assertEqual(1, r2.json()["duplicates"])
        self.assertEqual(1, len(attempts))

    def test_sms_failed_processing_releases_claim_for_retry(self):
        token = "synth-twilio-tok"
        form = {"MessageSid": "SM-RETRY-1", "From": "+15551230001", "Body": "hi"}
        url = "http://testserver/api/webhooks/sms"
        headers = {"X-Twilio-Signature": _twilio_sig(token, url, form)}
        attempts = []

        def _flaky(ch, sender, text):
            attempts.append(text)
            if len(attempts) == 1:
                raise RuntimeError("transient sms failure")
            return "ok"

        def _setting(k, d=None):
            return {"sms_enabled": True, "twilio_auth_token": token}.get(k, d)

        with mock.patch("assistant.api.app.get_setting", side_effect=_setting), \
             mock.patch("assistant.channels.route_text", side_effect=_flaky):
            with self.assertRaises(RuntimeError):
                self.client.post("/api/webhooks/sms", data=form, headers=headers)
            r2 = self.client.post("/api/webhooks/sms", data=form, headers=headers)
            self.assertEqual(200, r2.status_code)
            self.assertIn("ok", r2.text)
        self.assertEqual(2, len(attempts))

    def test_whatsapp_queue_full_releases_claim_and_reports_dropped(self):
        secret = "synth-wa-secret"
        payload = {
            "entry": [{"changes": [{"value": {"messages": [{
                "id": "wamid.DROP1",
                "from": "15551230000",
                "type": "text",
                "text": {"body": "overflow"},
            }]}}]}]
        }
        raw = json.dumps(payload).encode("utf-8")
        headers = {"X-Hub-Signature-256": _wa_sig(secret, raw), "Content-Type": "application/json"}

        def _setting(k, d=None):
            return {"whatsapp_enabled": True, "whatsapp_app_secret": secret}.get(k, d)

        with mock.patch("assistant.api.app.get_setting", side_effect=_setting), \
             mock.patch.object(self.store, "enqueue_inbound_job", return_value="full"):
            resp = self.client.post("/api/webhooks/whatsapp", content=raw, headers=headers)
        self.assertEqual(200, resp.status_code)
        body = resp.json()
        self.assertFalse(body["ok"])
        self.assertEqual(1, body["dropped"])
        # Once capacity opens, the same event id can be durably accepted cleanly.
        self.assertEqual("queued", self.store.enqueue_inbound_job("whatsapp", "wamid.DROP1", "15551230000", "overflow"))


if __name__ == "__main__":
    unittest.main()
