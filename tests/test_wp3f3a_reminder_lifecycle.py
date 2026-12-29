"""WP-3F.3A Reminder Lifecycle Completion — failing-first regression suite.

Tests the REAL end-to-end local reminder path without mocking deliver_reply():
1. Local reminder delivery (chat_id="local") via LocalChannel -> desktop
   notify_user + GUI notification store + speech respecting speech_enabled,
   zero LLM/cloud/external messaging/mic activation, sleep/restart recovery.
2. Overdue reminder loss prevented at MAX_REMINDERS=200 (never evicts
   undelivered overdue or future reminders).
3. Bounded persistence recovery: when delivery succeeds and fire() write fails,
   subsequent rounds retry fire() persistence ONLY (no duplicate delivery),
   and concurrent workers cannot deliver the same occurrence simultaneously.
4. Future schema version with renamed payload field (e.g. "items" instead of
   "reminders") is rejected and preserved untouched, never rewritten as v1.

100% isolated: temp stores, synthetic clocks, mocked OS notification/TTS.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from assistant import commands, reminders, speech, store_recovery
from assistant.channels import base as ch_base


class LocalReminderDeliveryTests(unittest.TestCase):
    """Defect 1: chat_id='local' must actually deliver via local notification stack."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f3a-local-"))
        self.store_path = str(self.tmp / "reminders.json")
        self._p = mock.patch.object(reminders, "DATA_PATH", self.store_path)
        self._p.start()
        if hasattr(ch_base, "_reset_reminder_delivery_state"):
            ch_base._reset_reminder_delivery_state()

    def tearDown(self):
        self._p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_command_to_due_to_local_notification_speech_enabled_and_disabled(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now), \
             mock.patch.object(commands, "speak") as cmd_speak, \
             mock.patch.object(commands, "ask_ai") as ask_ai_mock:
            self.assertTrue(commands.execute_single_command("remind me in 10 minutes stretch"))
        ask_ai_mock.assert_not_called()
        cmd_speak.assert_called_once()
        self.assertEqual(1, len(reminders.pending("local")))

        # Advance clock past due time (simulating sleep / wait) WITHOUT mocking deliver_reply.
        with mock.patch.object(reminders, "_now", return_value=now + 3600), \
             mock.patch("assistant.system_tasks.notify_user", return_value="Showed notification 'ALINA Reminder'.") as notify_mock, \
             mock.patch("assistant.speech.is_speech_enabled", return_value=True), \
             mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: True if k == "speech_enabled" else d), \
             mock.patch("assistant.speech.speak") as tts_mock:
            fired = ch_base._deliver_due_reminders(now=now + 3600)

        self.assertEqual(1, fired)
        notify_mock.assert_called_once()
        self.assertIn("stretch", notify_mock.call_args.args[1].lower())
        tts_mock.assert_called_once()
        self.assertEqual([], reminders.pending("local"))

        # Speech disabled: visual notification STILL delivers and fires, TTS is NOT called.
        with mock.patch.object(reminders, "_now", return_value=now + 4000):
            r2 = reminders.add("local", "drink water", now + 4060, source="local")
        self.assertIsNotNone(r2)
        with mock.patch.object(reminders, "_now", return_value=now + 5000), \
             mock.patch("assistant.system_tasks.notify_user", return_value="Showed notification 'ALINA Reminder'.") as notify_mock, \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False), \
             mock.patch("assistant.speech.speak") as tts_mock:
            fired2 = ch_base._deliver_due_reminders(now=now + 5000)

        self.assertEqual(1, fired2)
        notify_mock.assert_called_once()
        tts_mock.assert_not_called()
        self.assertEqual([], reminders.pending("local"))

    def test_failed_local_desktop_notification_keeps_reminder_pending_without_gui(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            reminders.add("local", "stand up", now + 60, source="local")
        from gui.store import store as gui_store
        with mock.patch.object(reminders, "_now", return_value=now + 120), \
             mock.patch.object(gui_store, "_listeners", []), \
             mock.patch("assistant.system_tasks.notify_user", return_value="Could not show a Windows toast here; the message was logged instead."), \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False):
            fired = ch_base._deliver_due_reminders(now=now + 120)
        self.assertEqual(0, fired)
        self.assertEqual(1, len(reminders.pending("local")))

    def test_local_delivery_with_active_gui_listener_records_inbox_even_without_toast(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            reminders.add("local", "stand up", now + 60, source="local")
        from gui.store import store as gui_store
        orig_notifs = list(gui_store.notifications)
        orig_unread = gui_store.unread_notifications_count
        events = []
        try:
            with mock.patch.object(reminders, "_now", return_value=now + 120), \
                 mock.patch.object(gui_store, "_listeners", [lambda ev, data=None: events.append((ev, data))]), \
                 mock.patch("assistant.system_tasks.notify_user", return_value="Could not show a Windows toast here; the message was logged instead."), \
                 mock.patch("assistant.speech.is_speech_enabled", return_value=False):
                fired = ch_base._deliver_due_reminders(now=now + 120)
            self.assertEqual(1, fired)
            self.assertTrue(any("stand up" in n.get("message", "").lower() for n in gui_store.notifications))
        finally:
            gui_store.notifications = orig_notifs
            gui_store.unread_notifications_count = orig_unread

    def test_plain_numeric_telegram_id_still_dropped(self):
        self.assertFalse(ch_base.deliver_reply("1000", "legacy telegram message"))

    def test_local_reminder_works_with_no_external_channels_enabled(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            reminders.add("local", "backup check", now + 10, source="local")
        with mock.patch.object(reminders, "_now", return_value=now + 20), \
             mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: False if k in ("whatsapp_enabled", "sms_enabled", "ntfy_enabled", "web_push_enabled", "cloud_enabled") else d), \
             mock.patch("assistant.system_tasks.notify_user", return_value="Showed notification 'ALINA Reminder'."), \
             mock.patch("assistant.speech.speak"):
            fired = ch_base._deliver_due_reminders(now=now + 20)
        self.assertEqual(1, fired)


class OverdueCapacityTests(unittest.TestCase):
    """Defect 2: adding at MAX_REMINDERS must NEVER discard overdue undelivered reminders."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f3a-cap-"))
        self.store_path = str(self.tmp / "reminders.json")
        self._p = mock.patch.object(reminders, "DATA_PATH", self.store_path)
        self._p.start()

    def tearDown(self):
        self._p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_overdue_undelivered_reminder_is_not_dropped_at_capacity(self):
        now = 1_700_000_000.0
        entries = [
            {"id": "overdue-1", "chat_id": "local", "text": "OVERDUE CRITICAL", "fire_at": now - 600}
        ] + [
            {"id": f"future-{i}", "chat_id": "local", "text": f"future {i}", "fire_at": now + 3600 + i}
            for i in range(reminders.MAX_REMINDERS - 1)
        ]
        Path(self.store_path).write_text(
            json.dumps({"schema_version": 1, "reminders": entries}),
            encoding="utf-8",
        )
        with mock.patch.object(reminders, "_now", return_value=now):
            added = reminders.add("local", "overflow reminder", now + 99999)
        self.assertIsNone(added)
        pending_ids = {e["id"] for e in reminders.pending("local")}
        self.assertIn("overdue-1", pending_ids)
        self.assertEqual(reminders.MAX_REMINDERS, len(pending_ids))

    def test_fired_entries_are_pruned_to_make_room_without_losing_overdue(self):
        now = 1_700_000_000.0
        entries = [
            {"id": "already-fired", "chat_id": "local", "text": "old done", "fire_at": now - 900, "fired": True},
            {"id": "overdue-keep", "chat_id": "local", "text": "still pending", "fire_at": now - 300},
        ] + [
            {"id": f"future-{i}", "chat_id": "local", "text": f"future {i}", "fire_at": now + 3600 + i}
            for i in range(reminders.MAX_REMINDERS - 2)
        ]
        Path(self.store_path).write_text(
            json.dumps({"schema_version": 1, "reminders": entries}),
            encoding="utf-8",
        )
        with mock.patch.object(reminders, "_now", return_value=now):
            added = reminders.add("local", "new valid", now + 99999)
        self.assertIsNotNone(added)
        pending_ids = {e["id"] for e in reminders.pending("local")}
        self.assertIn("overdue-keep", pending_ids)
        self.assertNotIn("already-fired", pending_ids)
        self.assertEqual(reminders.MAX_REMINDERS, len(pending_ids))


class PersistenceRecoveryAndConcurrencyTests(unittest.TestCase):
    """Defect 3: retry fire() persistence independently without re-delivering; guard concurrency."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f3a-rec-"))
        self.store_path = str(self.tmp / "reminders.json")
        self._p = mock.patch.object(reminders, "DATA_PATH", self.store_path)
        self._p.start()
        if hasattr(ch_base, "_reset_reminder_delivery_state"):
            ch_base._reset_reminder_delivery_state()

    def tearDown(self):
        self._p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_persistence_failure_retries_fire_only_without_redelivering(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            entry = reminders.add("local", "submit report", now + 10, source="local")
        self.assertIsNotNone(entry)

        deliver_calls = []

        def _fake_notify(title, msg):
            deliver_calls.append(msg)
            return "Showed notification 'ALINA Reminder'."

        # Round 1: delivery succeeds, fire() persistence fails.
        with mock.patch.object(reminders, "_now", return_value=now + 60), \
             mock.patch("assistant.system_tasks.notify_user", side_effect=_fake_notify), \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False), \
             mock.patch.object(store_recovery, "write_versioned_json", side_effect=OSError("disk locked")):
            fired1 = ch_base._deliver_due_reminders(now=now + 60)
        self.assertEqual(0, fired1)
        self.assertEqual(1, len(deliver_calls))
        # Reminder is still on disk because write failed.
        self.assertEqual(1, len(reminders.pending("local")))

        # Round 2: storage recovers -> fire() MUST be retried and succeed WITHOUT re-delivering!
        with mock.patch.object(reminders, "_now", return_value=now + 90), \
             mock.patch("assistant.system_tasks.notify_user", side_effect=_fake_notify), \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False):
            fired2 = ch_base._deliver_due_reminders(now=now + 90)
        self.assertEqual(1, fired2)
        self.assertEqual(1, len(deliver_calls))  # NO duplicate delivery!
        self.assertEqual([], reminders.pending("local"))
        stats = ch_base.reminder_delivery_stats()
        self.assertGreaterEqual(stats["persist_recovered"], 1)

    def test_concurrent_workers_deliver_same_occurrence_once(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            reminders.add("local", "once only", now + 10, source="local")
        deliver_calls = []
        entered = threading.Event()
        release = threading.Event()

        def _slow_notify(title, msg):
            deliver_calls.append(msg)
            entered.set()
            release.wait(timeout=2.0)
            return "Showed notification 'ALINA Reminder'."

        results = []
        with mock.patch.object(reminders, "_now", return_value=now + 60), \
             mock.patch("assistant.system_tasks.notify_user", side_effect=_slow_notify), \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False):
            t1 = threading.Thread(target=lambda: results.append(ch_base._deliver_due_reminders(now=now + 60)))
            t2 = threading.Thread(target=lambda: results.append(ch_base._deliver_due_reminders(now=now + 60)))
            t1.start()
            self.assertTrue(entered.wait(timeout=2.0))
            t2.start()
            t2.join(timeout=2.0)
            release.set()
            t1.join(timeout=2.0)
        self.assertEqual(1, len(deliver_calls))
        self.assertEqual(1, sum(results))
        self.assertEqual([], reminders.pending("local"))

    def test_persistence_retry_exhaustion_marks_uncertain_without_redelivering(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            reminders.add("local", "stuck write", now + 10, source="local")
        deliver_calls = []

        def _fake_notify(title, msg):
            deliver_calls.append(msg)
            return "Showed notification 'ALINA Reminder'."

        with mock.patch.object(reminders, "_now", return_value=now + 60), \
             mock.patch("assistant.system_tasks.notify_user", side_effect=_fake_notify), \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False), \
             mock.patch.object(store_recovery, "write_versioned_json", side_effect=OSError("disk dead")):
            for _ in range(ch_base.MAX_PERSIST_RETRIES + 2):
                ch_base._deliver_due_reminders(now=now + 60)

        self.assertEqual(1, len(deliver_calls))  # Delivered ONCE, never spammed.
        stats = ch_base.reminder_delivery_stats()
        self.assertEqual(1, stats["uncertain"])

    def test_daily_local_reminder_survives_sleep_delivers_and_rolls_forward(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            entry = reminders.add("local", "standup", {"fire_at": now + 60, "repeat": "daily"}, source="local")
        self.assertIsNotNone(entry)
        # Simulate laptop sleep across 2 days.
        wake = now + 2 * 86400 + 120
        with mock.patch.object(reminders, "_now", return_value=wake), \
             mock.patch("assistant.system_tasks.notify_user", return_value="Showed notification 'ALINA Reminder'.") as notify_mock, \
             mock.patch("assistant.speech.is_speech_enabled", return_value=False):
            fired = ch_base._deliver_due_reminders(now=wake)
        self.assertEqual(1, fired)
        notify_mock.assert_called_once()
        remaining = reminders.pending("local")
        self.assertEqual(1, len(remaining))
        self.assertGreater(remaining[0]["fire_at"], wake)

    def test_desktop_controller_starts_and_stops_reminder_worker_lifecycle(self):
        from assistant.controller import AssistantController
        import inspect
        src = inspect.getsource(AssistantController)
        self.assertIn("start_workers()", src)
        self.assertIn("stop_workers()", src)
        try:
            self.assertTrue(ch_base.start_workers())
            self.assertIsNotNone(ch_base._reminder_thread)
            self.assertTrue(ch_base._reminder_thread.is_alive())
        finally:
            ch_base.stop_workers()
        self.assertFalse(ch_base._reminder_thread.is_alive())

    def test_local_channel_never_touches_microphone_or_llm(self):
        now = 1_700_000_000.0
        with mock.patch.object(reminders, "_now", return_value=now):
            reminders.add("local", "quiet check", now + 5, source="local")
        with mock.patch.object(reminders, "_now", return_value=now + 10), \
             mock.patch("assistant.system_tasks.notify_user", return_value="Showed notification 'ALINA Reminder'."), \
             mock.patch("assistant.speech.listen") as listen_mock, \
             mock.patch("assistant.speech.speak"), \
             mock.patch("assistant.ai_brain.ask_ai") as ai_mock:
            self.assertEqual(1, ch_base._deliver_due_reminders(now=now + 10))
        listen_mock.assert_not_called()
        ai_mock.assert_not_called()

    def test_gui_modal_wires_local_reminders_and_cancel(self):
        import inspect
        from gui.widgets import notifications_modal
        src = inspect.getsource(notifications_modal.NotificationsModal)
        self.assertIn('pending("local")', src)
        self.assertIn("cancel(", src)
        self.assertIn('chat_id="local"', src)


class RenamedPayloadSchemaProtectionTests(unittest.TestCase):
    """Defect 4: future schema_version with renamed payload field must NOT be overwritten."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alina-wp3f3a-schema-"))
        self.store_path = str(self.tmp / "reminders.json")
        self._p = mock.patch.object(reminders, "DATA_PATH", self.store_path)
        self._p.start()

    def tearDown(self):
        self._p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_future_v2_renamed_payload_field_preserved_untouched(self):
        future_doc = {
            "schema_version": 2,
            "items": [
                {"id": "fut-1", "chat_id": "local", "text": "future reminder", "fire_at": time.time() + 600}
            ],
            "extra_metadata": {"migrated_by": "v2"},
        }
        Path(self.store_path).write_text(json.dumps(future_doc), encoding="utf-8")
        # Attempting to add or cancel MUST fail closed without overwriting as v1!
        self.assertIsNone(reminders.add("local", "must fail", time.time() + 1200))
        self.assertIsNone(reminders.cancel("fut-1", chat_id="local"))
        after = json.loads(Path(self.store_path).read_text(encoding="utf-8"))
        self.assertEqual(future_doc, after)

    def test_legacy_flat_list_remains_supported(self):
        legacy = [{"id": "leg-1", "chat_id": "local", "text": "legacy item", "fire_at": time.time() + 600}]
        Path(self.store_path).write_text(json.dumps(legacy), encoding="utf-8")
        loaded = reminders.pending("local")
        self.assertEqual(["legacy item"], [e["text"] for e in loaded])


if __name__ == "__main__":
    unittest.main()
