"""Web Push: stored subscriptions, quiet-policy delivery, dead-endpoints drop.

Nothing is sent while web_push_enabled is off - the notifier holds the
line for /digest instead - and a push obeys the same quiet policy as the
Telegram bridge.
"""

import os
import tempfile
import unittest
from unittest import mock

from assistant import notify_policy
from assistant import web_push


def _settings(**overrides):
    base = {"web_push_enabled": True, "web_push_vapid_public": "pub",
            "web_push_vapid_private": "priv",
            "web_push_vapid_subject": "mailto:x@y",
            "notify_telegram": False, "notify_telegram_policy": "off",
            "notify_quiet_hours": ""}
    base.update(overrides)
    return lambda key, default=None: base.get(key, default)


class SubscriptionStoreTests(unittest.TestCase):

    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self.path)
        patcher = mock.patch.object(web_push, "DATA_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def test_subscribe_dedupes_by_endpoint(self):
        web_push.subscribe({"endpoint": "https://push.example/1",
                            "keys": {"p256dh": "a"}})
        web_push.subscribe({"endpoint": "https://push.example/1", "keys": {}})
        web_push.subscribe({"endpoint": "https://push.example/2", "keys": {}})
        self.assertEqual(2, web_push.subscriptions_count())

    def test_unsubscribe_removes_only_the_matching_endpoint(self):
        web_push.subscribe({"endpoint": "https://push.example/1"})
        web_push.subscribe({"endpoint": "https://push.example/2"})
        self.assertTrue(web_push.unsubscribe("https://push.example/1"))
        self.assertFalse(web_push.unsubscribe("https://push.example/1"))
        self.assertEqual(1, web_push.subscriptions_count())

    def test_an_empty_endpoint_is_not_stored(self):
        web_push.subscribe({"keys": {}})
        self.assertEqual(0, web_push.subscriptions_count())

    def test_a_plain_http_endpoint_is_refused(self):
        # The server makes this request, so a transport that can be read or
        # rewritten on the way is not one it may use.
        with self.assertRaises(ValueError):
            web_push.subscribe({"endpoint": "http://push.example/1"})
        self.assertEqual(0, web_push.subscriptions_count())

    def test_a_loopback_endpoint_is_refused(self):
        with self.assertRaises(ValueError):
            web_push.subscribe({"endpoint": "https://127.0.0.1:8080/x"})
        with self.assertRaises(ValueError):
            web_push.subscribe({"endpoint": "https://localhost/x"})
        self.assertEqual(0, web_push.subscriptions_count())

    def test_a_bare_hostname_is_refused(self):
        with self.assertRaises(ValueError):
            web_push.subscribe({"endpoint": "https://intranet/x"})
        with self.assertRaises(ValueError):
            web_push.subscribe({"endpoint": "https://push.example@10.0.0.1/x"})


class NotifyTests(unittest.TestCase):

    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self.path)
        patcher = mock.patch.object(web_push, "DATA_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        # example.com never resolves here, and a test must not need DNS.
        checker = mock.patch.object(web_push, "_check_address",
                                    lambda url: None)
        checker.start()
        self.addCleanup(checker.stop)

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def _fake_pywebpush(self, results):
        calls = []
        fake = mock.MagicMock()

        def webpush(**kwargs):
            calls.append(kwargs)
            outcome = results[len(calls) - 1]
            if outcome == "dead":
                error = Exception("gone")
                error.response = mock.MagicMock(status_code=410)
                raise error
            return outcome

        fake.webpush.side_effect = webpush
        return fake, calls

    def test_disabled_sends_nothing(self):
        with mock.patch("assistant.config.get_setting",
                        _settings(web_push_enabled=False)):
            web_push.subscribe({"endpoint": "https://push.example/1"})
            self.assertEqual(0, web_push.notify("hello"))

    def test_notify_pushes_to_every_subscription(self):
        web_push.subscribe({"endpoint": "https://push.example/1"})
        web_push.subscribe({"endpoint": "https://push.example/2"})
        fake, calls = self._fake_pywebpush([True, True])
        with mock.patch("assistant.config.get_setting", _settings()), \
                mock.patch.dict("sys.modules", {"pywebpush": fake}):
            self.assertEqual(2, web_push.notify("hello"))
        self.assertEqual(2, len(calls))
        self.assertIn("hello", calls[0]["data"])

    def test_a_dead_subscription_is_dropped(self):
        web_push.subscribe({"endpoint": "https://push.example/1"})
        fake, _ = self._fake_pywebpush(["dead"])
        with mock.patch("assistant.config.get_setting", _settings()), \
                mock.patch.dict("sys.modules", {"pywebpush": fake}):
            self.assertEqual(0, web_push.notify("hello"))
        self.assertEqual(0, web_push.subscriptions_count())

    def test_an_endpoint_resolving_to_this_machine_is_dropped_unrequested(self):
        web_push.subscribe({"endpoint": "https://push.example/1"})
        fake, calls = self._fake_pywebpush([True])
        with mock.patch("assistant.config.get_setting", _settings()), \
                mock.patch.object(web_push, "_check_address",
                                  side_effect=PermissionError("private")), \
                mock.patch.dict("sys.modules", {"pywebpush": fake}):
            self.assertEqual(0, web_push.notify("hello"))

        # Nothing was posted, and the subscription is gone rather than tried
        # again on every notification.
        self.assertEqual(0, len(calls))
        self.assertEqual(0, web_push.subscriptions_count())


class ChannelTests(unittest.TestCase):
    """The notifier's push channel obeys the quiet policy like Telegram."""

    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self.path)
        patcher = mock.patch.object(notify_policy, "DIGEST_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        if os.path.exists(self.path):
            os.unlink(self.path)

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def _notification(self, urgency):
        event = mock.Mock(type=mock.Mock(value="task.done"), id="1",
                          message="the thing", task_id="t", agent_id="a",
                          capability=None, risk=None, approval_id=None,
                          timestamp="now")
        return __import__("assistant.control.notifier",
                          fromlist=["Notification"]).Notification(event, urgency)

    def test_a_disabled_channel_holds_the_line_for_digest(self):
        with mock.patch("assistant.config.get_setting",
                        _settings(web_push_enabled=False)), \
                mock.patch.object(web_push, "notify") as notify:
            web_push.WebPushChannel().deliver(self._notification("done"))
        notify.assert_not_called()
        self.assertEqual(1, notify_policy.digest_count(self.path))

    def test_an_enabled_channel_pushes_only_when_the_policy_allows(self):
        with mock.patch("assistant.config.get_setting",
                        _settings(notify_telegram=True,
                                  notify_telegram_policy="all")), \
                mock.patch.object(web_push, "notify") as notify:
            web_push.WebPushChannel().deliver(self._notification("done"))
        notify.assert_called_once()
        self.assertEqual(0, notify_policy.digest_count(self.path))


if __name__ == "__main__":
    unittest.main()
