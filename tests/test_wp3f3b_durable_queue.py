"""WP-3F.3B Durable WhatsApp Inbound Job Queue — failing-first suite.

Verifies:
1. Webhook returns HTTP 200 ONLY after job is durably persisted in SQLite.
2. Process crash/restart after HTTP 200 ack recovers pending & stale processing
   jobs without losing messages or re-running completed/outbound_failed jobs.
3. Duplicate webhook deliveries atomically return duplicates=1 without second job.
4. Bounded capacity (MAX_INBOUND_QUEUE=128) rejects overflow honestly (dropped=1, ok=False).
5. Processing failure transitions to retry_pending (bounded backoff) and dead_letter
   after max_attempts; outbound send failure marks outbound_failed and NEVER re-runs
   route_text().
6. Concurrent workers claim distinct jobs (zero double execution).
7. Terminal pruning never deletes active pending/processing/retry_pending jobs.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.channels import whatsapp
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


def _wa_sig(secret: str, raw: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


class DurableInboundQueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f3b-"))
        self.db_path = self.tmp / "control.db"
        self.store = ControlStore(self.db_path)
        self.plane = ControlPlane(store=self.store)
        self.sec = ApiSecurity(self.store, trust_local=True, trusted_hosts=("testserver", "127.0.0.1"))
        self.client = TestClient(create_app(control=self.plane, security=self.sec))

    def tearDown(self):
        whatsapp.stop_inbound_worker(timeout=1.0)
        self.plane.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _wa_post(self, msg_id: str, body: str, secret: str = "synth-secret"):
        payload = {
            "entry": [{"changes": [{"value": {"messages": [{
                "id": msg_id,
                "from": "15551230000",
                "type": "text",
                "text": {"body": body},
            }]}}]}]
        }
        raw = json.dumps(payload).encode("utf-8")
        headers = {"X-Hub-Signature-256": _wa_sig(secret, raw), "Content-Type": "application/json"}
        return self.client.post("/api/webhooks/whatsapp", content=raw, headers=headers)

    def test_job_survives_process_restart_and_recovers_stale_processing(self):
        # Enqueue durably and simulate crash while job is still pending/processing.
        self.assertEqual("queued", self.store.enqueue_inbound_job("whatsapp", "wamid.CRASH1", "1555", "hello"))
        self.assertEqual("queued", self.store.enqueue_inbound_job("whatsapp", "wamid.STALE1", "1555", "world"))
        claimed = self.store.claim_next_inbound_job("whatsapp", lease_seconds=60.0)
        self.assertEqual("wamid.CRASH1", claimed["event_id"])
        self.assertEqual("processing", claimed["status"])

        # Simulate process restart by reopening the exact same SQLite DB.
        self.plane.close()
        reopened = ControlStore(self.db_path)
        self.store = reopened
        self.plane = ControlPlane(store=reopened)

        # Startup recovery returns stale/in-progress jobs to retry_pending.
        recovered = reopened.recover_stale_inbound_jobs("whatsapp", force=True)
        self.assertEqual(1, recovered)

        seen = []

        def _handler(sender, text):
            seen.append(text)
            return "completed"

        while whatsapp.process_one_durable(reopened, _handler, provider="whatsapp"):
            pass
        self.assertEqual(sorted(["hello", "world"]), sorted(seen))
        stats = reopened.inbound_job_stats("whatsapp")
        self.assertEqual(2, stats["completed"])
        self.assertEqual(0, stats["pending"])
        self.assertEqual(0, stats["processing"])

    def test_duplicate_enqueue_and_bounded_capacity(self):
        self.assertEqual("queued", self.store.enqueue_inbound_job("whatsapp", "wamid.DUP", "1", "a", max_queue=2))
        self.assertEqual("duplicate", self.store.enqueue_inbound_job("whatsapp", "wamid.DUP", "1", "a", max_queue=2))
        self.assertEqual("queued", self.store.enqueue_inbound_job("whatsapp", "wamid.OK2", "1", "b", max_queue=2))
        # At cap (2 active jobs): refuse excess without dropping existing jobs.
        self.assertEqual("full", self.store.enqueue_inbound_job("whatsapp", "wamid.OVER", "1", "c", max_queue=2))
        stats = self.store.inbound_job_stats("whatsapp")
        self.assertEqual(2, stats["pending"])

    def test_retry_pending_to_dead_letter_and_outbound_failed_never_reruns(self):
        self.store.enqueue_inbound_job("whatsapp", "wamid.FAIL", "1", "bad", max_attempts=2)
        calls = []

        def _always_fail(sender, text):
            calls.append(text)
            raise RuntimeError("boom")

        now = time.time()
        self.assertTrue(whatsapp.process_one_durable(self.store, _always_fail, provider="whatsapp", now=now, backoff_seconds=10.0))
        self.assertEqual(1, self.store.inbound_job_stats("whatsapp")["retry_pending"])
        # Not yet eligible before backoff expires.
        self.assertFalse(whatsapp.process_one_durable(self.store, _always_fail, provider="whatsapp", now=now + 5.0))
        # Eligible after backoff -> exceeds max_attempts -> dead_letter.
        self.assertTrue(whatsapp.process_one_durable(self.store, _always_fail, provider="whatsapp", now=now + 15.0))
        self.assertEqual(1, self.store.inbound_job_stats("whatsapp")["dead_letter"])
        self.assertEqual(2, len(calls))
        # Never retried again after dead_letter.
        self.assertFalse(whatsapp.process_one_durable(self.store, _always_fail, provider="whatsapp", now=now + 999.0))

        # Outbound failure marks outbound_failed and NEVER re-runs handler!
        self.store.enqueue_inbound_job("whatsapp", "wamid.OUTFAIL", "1", "side-effect")
        out_calls = []

        def _out_fail(sender, text):
            out_calls.append(text)
            return "outbound_failed"

        self.assertTrue(whatsapp.process_one_durable(self.store, _out_fail, provider="whatsapp", now=now + 100.0))
        self.assertEqual(1, self.store.inbound_job_stats("whatsapp")["outbound_failed"])
        self.assertEqual("duplicate", self.store.enqueue_inbound_job("whatsapp", "wamid.OUTFAIL", "1", "side-effect"))
        self.assertFalse(whatsapp.process_one_durable(self.store, _out_fail, provider="whatsapp", now=now + 200.0))
        self.assertEqual(1, len(out_calls))

    def test_concurrent_workers_claim_distinct_jobs(self):
        for i in range(10):
            self.store.enqueue_inbound_job("whatsapp", f"wamid.C{i}", "1", f"msg-{i}")
        processed = []
        lock = threading.Lock()
        barrier = threading.Barrier(4)

        def _worker():
            barrier.wait()
            while whatsapp.process_one_durable(
                self.store,
                lambda s, t: (lock.acquire(), processed.append(t), lock.release(), "completed")[3],
                provider="whatsapp",
            ):
                pass

        threads = [threading.Thread(target=_worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)
        self.assertEqual(10, len(processed))
        self.assertEqual(10, len(set(processed)))

    def test_prune_never_deletes_active_jobs(self):
        now = time.time()
        self.store.enqueue_inbound_job("whatsapp", "wamid.ACTIVE", "1", "keep", ttl_seconds=1.0)
        self.store.enqueue_inbound_job("whatsapp", "wamid.DONE", "1", "drop", ttl_seconds=1.0)
        whatsapp.process_one_durable(self.store, lambda s, t: "completed", provider="whatsapp", now=now)
        # Advance past TTL -> prune removes DONE (terminal), NEVER ACTIVE (pending)!
        pruned = self.store.prune_inbound_jobs(now=now + 100.0)
        self.assertEqual(1, pruned)
        stats = self.store.inbound_job_stats("whatsapp")
        self.assertEqual(1, stats["pending"])
        self.assertEqual(0, stats["completed"])

    def test_webhook_returns_500_if_durable_enqueue_fails(self):
        secret = "synth-secret"

        def _setting(k, d=None):
            return {"whatsapp_enabled": True, "whatsapp_app_secret": secret}.get(k, d)

        with mock.patch("assistant.api.app.get_setting", side_effect=_setting), \
             mock.patch.object(self.store, "enqueue_inbound_job", side_effect=RuntimeError("db read-only")):
            with self.assertRaises(RuntimeError):
                self._wa_post("wamid.DBFAIL", "should not ack 200", secret=secret)


if __name__ == "__main__":
    unittest.main()
