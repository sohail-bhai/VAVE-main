"""WP-3F.3A Final Concurrency & Edge-Case Corrections (failing-first suite).

Deterministically reproduces all 5 reviewer findings using thread barriers
and synthetic clocks (zero flaky sleeps, zero live notifications/audio):
1. Stale delivery snapshot delivers/advances an already-completed reminder.
2. Cancellation race delivers a reminder cancelled between due() and dispatch.
3. Concurrent persistence recovery advances a daily reminder twice.
4. Failed desktop toast without GUI listener appends duplicate unread GUI entries.
5. Non-integral schema_version (1.5) silently truncates to 1 and overwrites file.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from assistant import reminders, store_recovery
from assistant.channels import base as ch_base


class Wp3f3aConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f3a-conc-"))
        self.store_path = str(self.tmp / "reminders.json")
        self._p = mock.patch.object(reminders, "DATA_PATH", self.store_path)
        self._p.start()
        ch_base._reset_reminder_delivery_state()

    def tearDown(self):
        ch_base._reset_reminder_delivery_state()
        self._p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_stale_snapshot_does_not_redeliver_or_double_advance_daily(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            entry = reminders.add("local", "daily standup", {"fire_at": now + 10, "repeat": "daily"}, source="local")
        self.assertIsNotNone(entry)

        orig_due = reminders.due
        a_got_due = threading.Event()
        release_a = threading.Event()
        real_due_calls = 0
        call_lock = threading.Lock()
        deliveries = []

        def _controlled_due(now=None):
            nonlocal real_due_calls
            rows = orig_due(now=now)
            with call_lock:
                real_due_calls += 1
                idx = real_due_calls
            if idx == 1:
                a_got_due.set()
                release_a.wait(timeout=3.0)
            return rows

        def _fake_notify(title, msg):
            deliveries.append(msg)
            return "Showed notification 'ALINA Reminder'."

        results = []
        with mock.patch.object(reminders, "_now", return_value=now + 60), \
             mock.patch.object(reminders, "due", side_effect=_controlled_due), \
             mock.patch("assistant.system_tasks.notify_user", side_effect=_fake_notify), \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False):
            t_a = threading.Thread(target=lambda: results.append(ch_base._deliver_due_reminders(now=now + 60)))
            t_b = threading.Thread(target=lambda: results.append(ch_base._deliver_due_reminders(now=now + 60)))
            t_a.start()
            self.assertTrue(a_got_due.wait(timeout=2.0))
            # Worker B delivers and completes while Worker A is paused with stale snapshot.
            t_b.start()
            t_b.join(timeout=2.0)
            release_a.set()
            t_a.join(timeout=2.0)

        self.assertEqual(1, len(deliveries))
        self.assertEqual(1, sum(results))
        remaining = reminders.pending("local")
        self.assertEqual(1, len(remaining))
        # Must advance exactly ONCE (+86400s), never twice (+172800s)!
        self.assertAlmostEqual(entry["fire_at"] + 86400.0, remaining[0]["fire_at"], places=3)

    def test_cancellation_race_prevents_dispatch_before_send(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            entry = reminders.add("local", "cancel me", now + 10, source="local")
        self.assertIsNotNone(entry)

        orig_due = reminders.due
        deliveries = []

        def _due_then_cancel(now=None):
            rows = orig_due(now=now)
            # User cancels immediately after worker reads the due snapshot.
            cancelled = reminders.cancel(entry["id"], chat_id="local")
            self.assertIsNotNone(cancelled)
            return rows

        with mock.patch.object(reminders, "_now", return_value=now + 60), \
             mock.patch.object(reminders, "due", side_effect=_due_then_cancel), \
             mock.patch("assistant.system_tasks.notify_user", side_effect=lambda t, m: (deliveries.append(m), "Showed notification 'ALINA Reminder'.")[1]), \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False):
            fired = ch_base._deliver_due_reminders(now=now + 60)

        self.assertEqual(0, fired)
        self.assertEqual([], deliveries)
        self.assertEqual([], reminders.pending("local"))

    def test_concurrent_persistence_recovery_advances_daily_once(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            entry = reminders.add("local", "daily meds", {"fire_at": now + 10, "repeat": "daily"}, source="local")
        self.assertIsNotNone(entry)

        deliveries = []
        with mock.patch.object(reminders, "_now", return_value=now + 60), \
             mock.patch("assistant.system_tasks.notify_user", side_effect=lambda t, m: (deliveries.append(m), "Showed notification 'ALINA Reminder'.")[1]), \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False), \
             mock.patch.object(store_recovery, "write_versioned_json", side_effect=OSError("temp disk lock")):
            self.assertEqual(0, ch_base._deliver_due_reminders(now=now + 60))
        self.assertEqual(1, len(deliveries))

        # Two workers simultaneously recover persistence via _retry_pending_persist AND direct fire().
        barrier = threading.Barrier(2)
        fire_results = []

        def _retry_worker():
            barrier.wait()
            fire_results.append(ch_base._deliver_due_reminders(now=now + 90))

        def _direct_fire_worker():
            barrier.wait()
            res = reminders.fire(dict(entry))
            fire_results.append(1 if res is not None else 0)

        with mock.patch.object(reminders, "_now", return_value=now + 90), \
             mock.patch("assistant.system_tasks.notify_user", side_effect=lambda t, m: (deliveries.append(m), "Showed notification 'ALINA Reminder'.")[1]), \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False):
            t1 = threading.Thread(target=_retry_worker)
            t2 = threading.Thread(target=_direct_fire_worker)
            t1.start(); t2.start()
            t1.join(timeout=3.0); t2.join(timeout=3.0)

        self.assertEqual(1, len(deliveries))  # NO second delivery!
        self.assertEqual(1, sum(fire_results))  # Exactly one occurrence completion!
        remaining = reminders.pending("local")
        self.assertEqual(1, len(remaining))
        self.assertAlmostEqual(entry["fire_at"] + 86400.0, remaining[0]["fire_at"], places=3)

    def test_failed_toast_without_gui_listener_does_not_duplicate_inbox_entries(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            reminders.add("local", "retry me", now + 10, source="local")
        from gui.store import store as gui_store
        orig_notifs = list(gui_store.notifications)
        orig_unread = gui_store.unread_notifications_count
        gui_store.notifications = []
        gui_store.unread_notifications_count = 0
        try:
            with mock.patch.object(reminders, "_now", return_value=now + 60), \
                 mock.patch.object(gui_store, "_listeners", []), \
                 mock.patch("assistant.system_tasks.notify_user", return_value="Could not show a Windows toast here; the message was logged instead."), \
                 mock.patch("assistant.speech.is_speech_enabled", return_value=False):
                self.assertEqual(0, ch_base._deliver_due_reminders(now=now + 60))
                self.assertEqual(0, ch_base._deliver_due_reminders(now=now + 75))
                self.assertEqual(0, ch_base._deliver_due_reminders(now=now + 90))
            matching = [n for n in gui_store.notifications if "retry me" in n.get("message", "").lower()]
            self.assertEqual(1, len(matching))
            self.assertEqual(1, gui_store.unread_notifications_count)
            self.assertEqual(1, len(reminders.pending("local")))
        finally:
            gui_store.notifications = orig_notifs
            gui_store.unread_notifications_count = orig_unread

    def test_float_schema_version_1_5_rejected_without_overwriting(self):
        raw = {
            "schema_version": 1.5,
            "reminders": [
                {"id": "f-1", "chat_id": "local", "text": "fractional", "fire_at": 1_700_000_500.0}
            ],
            "note": "keep-untouched",
        }
        Path(self.store_path).write_text(json.dumps(raw), encoding="utf-8")
        self.assertIsNone(reminders.add("local", "must not overwrite", 1_700_000_900.0))
        self.assertIsNone(reminders.cancel("f-1", chat_id="local"))
        after = json.loads(Path(self.store_path).read_text(encoding="utf-8"))
        self.assertEqual(raw, after)


if __name__ == "__main__":
    unittest.main()
