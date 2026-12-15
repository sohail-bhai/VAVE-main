"""Tests for Text/Remote mode, try-it card, undo toasts, brief push and routines."""

import datetime
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant import audio_input, brief_push, learned_routines, receipts, try_it, undo
from assistant import commands, config
from assistant.execution_result import ActionResult, ActionStatus


def _ok_outcomes(count=2):
    # Phase 2C WP5: record() requires effect evidence; these stand in
    # for two succeeded-with-report steps.
    return [ActionResult(ActionStatus.SUCCEEDED, tool="t") for _ in range(count)]
from assistant.reliability import diagnostics
from assistant.reliability.models import CheckStatus
from tests.support import VaveTestCase


class _NoMicAudio:
    def get_default_input_device_info(self):
        raise OSError("no default input device")

    def terminate(self):
        pass


class _UsbMicAudio:
    def get_default_input_device_info(self):
        return {"name": "USB Microphone", "maxInputChannels": 1}

    def terminate(self):
        pass


class TextRemoteModeTests(VaveTestCase):
    def tearDown(self):
        audio_input.reset_cache()
        super().tearDown()

    def test_no_microphone_puts_the_dashboard_in_text_remote_mode(self):
        fake = SimpleNamespace(PyAudio=_NoMicAudio)
        with mock.patch.dict(sys.modules, {"pyaudio": fake}):
            audio_input.reset_cache()
            self.assertFalse(audio_input.microphone_available(refresh=True))
            self.assertTrue(audio_input.text_remote_mode())
            self.assertIn("Text/Remote mode", audio_input.listen_blocked_message())

    def test_a_plugged_in_microphone_is_used_without_restart(self):
        fake = SimpleNamespace(PyAudio=_UsbMicAudio)
        with mock.patch.dict(sys.modules, {"pyaudio": fake}):
            audio_input.reset_cache()
            self.assertTrue(audio_input.microphone_available(refresh=True))
            self.assertFalse(audio_input.text_remote_mode())
            self.assertEqual("", audio_input.listen_blocked_message())

    def test_doctor_skips_a_missing_microphone_when_voice_is_off(self):
        with mock.patch.dict(sys.modules, {"pyaudio": None}), \
             mock.patch.object(audio_input, "voice_mode_enabled", return_value=False):
            check = diagnostics.check_microphone()
        self.assertEqual(CheckStatus.SKIPPED, check.status)
        self.assertFalse(check.critical)
        self.assertIn("Text/Remote mode", check.summary)

    def test_doctor_fails_a_missing_microphone_when_voice_is_on(self):
        with mock.patch.dict(sys.modules, {"pyaudio": None}), \
             mock.patch.object(audio_input, "voice_mode_enabled", return_value=True):
            check = diagnostics.check_microphone()
        self.assertEqual(CheckStatus.FAILED, check.status)
        self.assertIn("PyAudio", check.summary)


class TryItCardTests(VaveTestCase):
    def test_a_new_profile_shows_the_try_it_card(self):
        with mock.patch.object(try_it, "used_commands", return_value=0):
            self.assertTrue(try_it.should_show())

    def test_three_commands_hide_the_try_it_card(self):
        with mock.patch.object(try_it, "used_commands", return_value=3):
            self.assertFalse(try_it.should_show())

    def test_dismissing_the_card_is_remembered(self):
        try_it.dismiss()
        with mock.patch.object(try_it, "used_commands", return_value=0):
            self.assertFalse(try_it.should_show())

    def test_try_it_commands_are_safe_and_real(self):
        labels = [label for label, _key in try_it.TRY_IT]
        self.assertIn("What time is it?", labels)
        for label in labels:
            lowered = label.lower()
            for dangerous in ("delete", "shutdown", "shut down", "restart",
                              "clear", "format"):
                self.assertNotIn(dangerous, lowered, label)


class UndoToastTests(VaveTestCase):
    def tearDown(self):
        undo.clear()
        undo._listeners.clear()
        super().tearDown()

    def test_registering_an_undo_announces_it_to_listeners(self):
        seen = []
        undo.add_listener(seen.append)
        undo.register("changing the notes file", lambda: True)
        self.assertEqual(["changing the notes file"], seen)
        self.assertEqual("Undid changing the notes file.", undo.undo_last())
        undo.remove_listener(seen.append)

    def test_a_broken_listener_does_not_break_the_action(self):
        def broken(_description):
            raise RuntimeError("toast crashed")

        undo.add_listener(broken)
        seen = []
        undo.add_listener(seen.append)
        undo.register("renaming a device", lambda: True)
        self.assertEqual(["renaming a device"], seen)

    def test_a_durable_receipt_announces_itself(self):
        target = Path(self.temp_dir) / "note.txt"
        target.write_text("before", encoding="utf-8")
        seen = []
        undo.add_listener(seen.append)
        receipts.record_restore_file(target, "editing note.txt",
                                     directory=Path(self.temp_dir))
        self.assertEqual(["editing note.txt"], seen)
        undo.remove_listener(seen.append)


class DailyBriefPushTests(VaveTestCase):
    def tearDown(self):
        brief_push.stop()
        super().tearDown()

    def test_push_is_off_by_default(self):
        now = datetime.datetime(2026, 12, 15, 23, 0)
        self.assertFalse(brief_push.due(now))

    def test_push_is_due_at_or_after_the_configured_hour(self):
        config.update_setting("daily_brief_push_enabled", True)
        config.update_setting("daily_brief_push_hour", 18)
        self.assertFalse(brief_push.due(datetime.datetime(2026, 12, 15, 17, 59)))
        self.assertTrue(brief_push.due(datetime.datetime(2026, 12, 15, 18, 0)))

    def test_a_sent_brief_is_not_sent_twice_on_the_same_day(self):
        config.update_setting("daily_brief_push_enabled", True)
        config.update_setting("daily_brief_push_hour", 0)
        delivered = []

        def fake_deliver(now=None):
            delivered.append(now)
            return {"text": "Today I recorded 1 request.", "sent": ["telegram"]}

        now = datetime.datetime(2026, 12, 15, 9, 0)
        self.assertEqual(["telegram"],
                         brief_push.maybe_push(now=now, deliver=fake_deliver)["sent"])
        brief_push.maybe_push(now=now, deliver=fake_deliver)
        self.assertEqual(1, len(delivered))
        next_day = datetime.datetime(2026, 12, 16, 9, 0)
        self.assertTrue(brief_push.due(next_day))

    def test_deliver_brief_uses_both_phone_channels(self):
        telegram, ntfy = [], []
        result = brief_push.deliver_brief(telegram_send=telegram.append,
                                          ntfy_send=ntfy.append)
        self.assertEqual(["telegram", "ntfy"], result["sent"])
        self.assertTrue(result["text"])
        self.assertEqual(1, len(telegram))
        self.assertEqual(telegram, ntfy)

    def test_an_unconfigured_brief_reports_no_channel(self):
        result = brief_push.deliver_brief()
        self.assertEqual([], result["sent"])
        self.assertTrue(result["text"])


class LearnedRoutineTests(VaveTestCase):
    def tearDown(self):
        learned_routines.clear()
        super().tearDown()

    def test_a_chain_is_offered_only_after_the_third_repeat(self):
        steps = ["open notepad", "type hello"]
        self.assertFalse(learned_routines.record("open notepad then type hello", steps, outcomes=_ok_outcomes()))
        self.assertFalse(learned_routines.record("open notepad then type hello", steps, outcomes=_ok_outcomes()))
        self.assertIsNone(learned_routines.pending_suggestion())
        self.assertTrue(learned_routines.record("open notepad then type hello", steps, outcomes=_ok_outcomes()))
        self.assertFalse(learned_routines.record("open notepad then type hello", steps, outcomes=_ok_outcomes()))
        self.assertIsNotNone(learned_routines.pending_suggestion())

    def test_saving_the_offer_writes_a_phrase_routine(self):
        for _ in range(3):
            learned_routines.record("open notepad then type hello",
                                    ["open notepad", "type hello"],
                                    outcomes=_ok_outcomes())
        written = {}

        def fake_update(key, value):
            written[key] = value

        with mock.patch("assistant.config.get_setting",
                        return_value={"good morning": ["what time is it"]}), \
             mock.patch("assistant.config.update_setting", side_effect=fake_update):
            name = learned_routines.save_pending()
        self.assertEqual("learned routine 1", name)
        self.assertEqual(["open notepad", "type hello"],
                         written["routines"]["learned routine 1"])
        self.assertIn("good morning", written["routines"])
        self.assertIsNone(learned_routines.pending_suggestion())

    def test_dismissing_the_offer_stops_it(self):
        for _ in range(3):
            learned_routines.record("open notepad then type hello",
                                    ["open notepad", "type hello"],
                                    outcomes=_ok_outcomes())
        self.assertTrue(learned_routines.dismiss_pending())
        self.assertIsNone(learned_routines.pending_suggestion())

    def test_a_successful_chain_records_and_offers_the_routine(self):
        spoken = []
        with mock.patch.object(commands, "execute_single_command", return_value=True), \
             mock.patch.object(commands, "speak", side_effect=spoken.append), \
             mock.patch("assistant.learned_routines.record", return_value=True) as record:
            ok = commands.execute_command("open notepad then type hello")
        self.assertTrue(ok)
        record.assert_called_once()
        self.assertEqual(["open notepad", "type hello"], record.call_args.args[1])
        self.assertTrue(any("save this routine" in line for line in spoken))


if __name__ == "__main__":
    import unittest
    unittest.main()
