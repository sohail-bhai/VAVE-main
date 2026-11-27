"""The phone-quiet policy: nothing reaches the phone unless it was asked for.

Two guarantees are under test here:
  - By default (or whenever pushes are not explicitly enabled) every automatic
    notification is held back for the /digest pull instead of being sent.
  - Quiet hours hold back everything except security events.
"""

import io
import json
import os
import queue
import tempfile
import time
import unittest
import urllib.error
from unittest import mock

from assistant import notify_policy
from assistant import telegram_sync
from assistant.control.notifier import Notification, TelegramChannel


class DecideTests(unittest.TestCase):

    def test_default_policy_holds_everything_for_the_digest(self):
        for urgency in ("action", "done", "problem", "security", ""):
            self.assertEqual("buffer", notify_policy.decide(urgency, policy="off"))

    def test_urgent_sends_only_approvals_and_security(self):
        self.assertEqual("send", notify_policy.decide("action", policy="urgent"))
        self.assertEqual("send", notify_policy.decide("security", policy="urgent"))
        self.assertEqual("buffer", notify_policy.decide("done", policy="urgent"))
        self.assertEqual("buffer", notify_policy.decide("problem", policy="urgent"))

    def test_all_sends_everything_outside_quiet_hours(self):
        noon = time.strptime("12:00", "%H:%M")
        for urgency in ("action", "done", "problem", "security"):
            self.assertEqual("send", notify_policy.decide(urgency, now=noon, policy="all"))

    def test_quiet_hours_hold_back_everything_but_security(self):
        noon = time.strptime("12:00", "%H:%M")
        self.assertEqual("buffer", notify_policy.decide("action", now=noon, policy="all",
                                                        quiet_hours="08:30-17:00"))
        self.assertEqual("buffer", notify_policy.decide("done", now=noon, policy="all",
                                                        quiet_hours="08:30-17:00"))
        self.assertEqual("send", notify_policy.decide("security", now=noon, policy="all",
                                                      quiet_hours="08:30-17:00"))

    def test_quiet_window_crossing_midnight(self):
        self.assertTrue(notify_policy.in_quiet_hours(
            time.strptime("23:30", "%H:%M"), "22:00-07:00"))
        self.assertTrue(notify_policy.in_quiet_hours(
            time.strptime("03:00", "%H:%M"), "22:00-07:00"))
        self.assertFalse(notify_policy.in_quiet_hours(
            time.strptime("12:00", "%H:%M"), "22:00-07:00"))

    def test_malformed_quiet_spec_is_ignored_not_fatal(self):
        self.assertIsNone(notify_policy.quiet_window("whenever"))
        self.assertIsNone(notify_policy.quiet_window("25:99-26:99"))
        self.assertFalse(notify_policy.in_quiet_hours(spec="whenever"))

    def test_unknown_policy_falls_back_to_quiet(self):
        self.assertEqual("buffer", notify_policy.decide("action", policy="yell"))


class DigestBufferTests(unittest.TestCase):

    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self.path)

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def test_take_returns_entries_and_clears(self):
        notify_policy.digest_add("first", "done", path=self.path)
        notify_policy.digest_add("second", "problem", path=self.path)
        entries = notify_policy.digest_take(path=self.path)
        self.assertEqual(["first", "second"], [e["text"] for e in entries])
        self.assertEqual([], notify_policy.digest_take(path=self.path))

    def test_buffer_is_capped(self):
        for i in range(notify_policy.BUFFER_LIMIT + 5):
            notify_policy.digest_add(f"line {i}", "done", path=self.path)
        self.assertEqual(notify_policy.BUFFER_LIMIT, notify_policy.digest_count(path=self.path))
        newest = notify_policy.digest_take(path=self.path)[-1]["text"]
        self.assertEqual(f"line {notify_policy.BUFFER_LIMIT + 4}", newest)

    def test_empty_text_is_not_buffered(self):
        notify_policy.digest_add("", "done", path=self.path)
        self.assertEqual(0, notify_policy.digest_count(path=self.path))


class TelegramChannelQuietTests(unittest.TestCase):
    """The real delivery path must never send without an explicit opt-in."""

    def setUp(self):
        self.sent = []
        patcher = mock.patch("assistant.telegram_sync.send_telegram_message",
                             side_effect=lambda token, chat, text, **kw:
                             self.sent.append(text))
        self.send = patcher.start()
        self.addCleanup(patcher.stop)

        settings = {"telegram_bot_token": "123:real", "telegram_chat_id": "42",
                    "notify_telegram": False, "notify_telegram_policy": "off",
                    "notify_quiet_hours": ""}
        patcher = mock.patch("assistant.config.get_setting",
                             side_effect=lambda key, default=None: settings.get(key, default))
        patcher.start()
        self.addCleanup(patcher.stop)

        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self.path)
        patcher = mock.patch.object(notify_policy, "DIGEST_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        if os.path.exists(self.path):
            os.unlink(self.path)

    def _notification(self, urgency):
        event = mock.Mock(type=mock.Mock(value="task.failed"), id="1",
                          message="the thing failed", task_id="t", agent_id="a",
                          capability=None, risk=None, approval_id=None,
                          timestamp="now")
        return Notification(event, urgency)

    def test_nothing_is_sent_while_pushes_are_off(self):
        channel = TelegramChannel()
        for urgency in ("action", "done", "security"):
            channel.deliver(self._notification(urgency))
        self.assertEqual([], self.sent)
        self.assertEqual(3, notify_policy.digest_count(self.path))

    def test_opting_in_to_all_sends(self):
        with mock.patch("assistant.config.get_setting",
                        side_effect=lambda key, default=None: {
                            "telegram_bot_token": "123:real", "telegram_chat_id": "42",
                            "notify_telegram": True, "notify_telegram_policy": "all",
                            "notify_quiet_hours": ""}.get(key, default)):
            TelegramChannel().deliver(self._notification("done"))
        self.assertEqual(1, len(self.sent))
        self.assertEqual(0, notify_policy.digest_count(self.path))


class CommandQueueCapTests(unittest.TestCase):
    """A burst of chat commands must not grow the queue without bound."""

    def setUp(self):
        # Drain whatever other tests left behind, restore it afterwards.
        self.saved = []
        while True:
            try:
                self.saved.append(telegram_sync._command_queue.get_nowait())
            except queue.Empty:
                break

    def tearDown(self):
        while True:
            try:
                telegram_sync._command_queue.get_nowait()
            except queue.Empty:
                break
        for item in self.saved:
            telegram_sync._command_queue.put(item)

    def test_the_twenty_first_command_is_refused_not_dropped_silently(self):
        cap = telegram_sync.MAX_QUEUED_COMMANDS
        for i in range(cap):
            self.assertIsNotNone(telegram_sync._enqueue_command(f"cmd {i}"))
        self.assertIsNone(telegram_sync._enqueue_command("one too many"))
        self.assertEqual(cap, telegram_sync._command_queue.qsize())


class RateLimitTests(unittest.TestCase):
    """A 429 from Telegram is retried with its back-off, not lost."""

    def _http_429(self):
        body = io.BytesIO(json.dumps(
            {"ok": False, "parameters": {"retry_after": 1}}).encode())
        return urllib.error.HTTPError("https://api.telegram.org", 429,
                                      "Too Many Requests", {}, body)

    def test_a_rate_limited_send_is_retried(self):
        ok = mock.MagicMock()
        with mock.patch("urllib.request.urlopen",
                        side_effect=[self._http_429(), ok]) as urlopen, \
                mock.patch("time.sleep") as sleep:
            telegram_sync.send_telegram_message("123:real", "42", "hello")
        self.assertEqual(2, urlopen.call_count)
        sleep.assert_called_once_with(1)

    def test_a_persistent_429_gives_up_without_raising(self):
        with mock.patch("urllib.request.urlopen",
                        side_effect=self._http_429()) as urlopen, \
                mock.patch("time.sleep"):
            telegram_sync.send_telegram_message("123:real", "42", "hello")
        self.assertEqual(3, urlopen.call_count)


if __name__ == "__main__":
    unittest.main()
