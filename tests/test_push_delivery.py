"""Push delivery, end to end through the API surface the phone actually uses.

Every piece had a unit test: the store deduped, the channel obeyed the quiet
policy, the route stored a subscription. Nothing proved the whole line - a
subscription posted by a real client, read back from the profile folder the
server uses, handed to the push library with the stored keys and the VAPID
claim. The browser's push service is the part no test can reach; everything
before it is checked here.
"""

import json
import os
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from assistant import config, web_push
from assistant.api import create_app
from assistant.api.auth import ApiSecurity
from assistant.control.notifier import Notification
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore
from tests.support import VaveTestCase


def _fake_pywebpush(calls):
    fake = mock.MagicMock()

    def webpush(**kwargs):
        calls.append(kwargs)
        return True

    fake.webpush.side_effect = webpush
    return fake


class PushDeliveryTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        self.store = ControlStore(self.temp_dir + "/control.db")
        self.addCleanup(self.store.close)
        self.plane = ControlPlane(store=self.store)
        security = ApiSecurity(self.store, require_auth=True, trust_local=True,
                               trusted_hosts=("testclient",),
                               rate_limit_per_minute=1000)
        self.client = TestClient(create_app(control=self.plane,
                                            security=security))
        config.update_setting("web_push_enabled", True)
        config.update_setting("web_push_vapid_public", "public-key")
        config.update_setting("web_push_vapid_private", "private-key")
        config.update_setting("web_push_vapid_subject", "mailto:vave@example.com")
        # Quiet policy: send everything, so the test is about delivery.
        config.update_setting("notify_phone_policy", "all")

    def _subscribe(self, endpoint="https://push.example/device-1"):
        return self.client.post("/api/push/subscribe", json={
            "endpoint": endpoint,
            "keys": {"p256dh": "device-public", "auth": "device-auth"},
        })

    def _notification(self, urgency="done"):
        event = mock.Mock(type=mock.Mock(value="task.done"), id="1",
                          message="the build finished", task_id="t",
                          agent_id="a", capability=None, risk=None,
                          approval_id=None, timestamp="now")
        return Notification(event, urgency)

    def test_a_subscribed_phone_gets_the_next_notification(self):
        response = self._subscribe()
        calls = []

        with mock.patch.dict("sys.modules",
                             {"pywebpush": _fake_pywebpush(calls)}):
            web_push.WebPushChannel().deliver(self._notification())

        self.assertEqual(200, response.status_code)
        self.assertEqual(1, len(calls))
        payload = json.loads(calls[0]["data"])
        self.assertIn("the build finished", payload["message"])
        self.assertEqual("https://push.example/device-1",
                         calls[0]["subscription_info"]["endpoint"])
        self.assertEqual("device-public",
                         calls[0]["subscription_info"]["keys"]["p256dh"])
        self.assertEqual("mailto:vave@example.com",
                         calls[0]["vapid_claims"]["sub"])

    def test_the_subscription_lives_in_the_profile_that_is_in_use(self):
        self._subscribe()

        stored = Path(os.environ["VAVE_DATA_DIR"]) / "push_subscriptions.json"

        self.assertTrue(stored.exists())
        raw = json.loads(stored.read_text(encoding="utf-8"))
        self.assertEqual(1, raw["schema_version"])
        self.assertEqual(1, len(raw["subscriptions"]))

    def test_unsubscribing_stops_delivery(self):
        self._subscribe()
        calls = []

        removed = self.client.post("/api/push/unsubscribe", json={
            "endpoint": "https://push.example/device-1"})
        with mock.patch.dict("sys.modules",
                             {"pywebpush": _fake_pywebpush(calls)}):
            sent = web_push.notify("nothing should arrive")

        self.assertTrue(removed.json()["ok"])
        self.assertEqual(0, sent)
        self.assertEqual([], calls)
        self.assertEqual(0, web_push.subscriptions_count())

    def test_push_off_holds_the_message_for_the_digest(self):
        self._subscribe()
        config.update_setting("web_push_enabled", False)
        calls = []

        with mock.patch.dict("sys.modules",
                             {"pywebpush": _fake_pywebpush(calls)}):
            web_push.WebPushChannel().deliver(self._notification())

        self.assertEqual([], calls)
        from assistant import notify_policy
        self.assertGreaterEqual(notify_policy.digest_count(), 1)

    def test_a_second_device_is_a_second_delivery(self):
        self._subscribe("https://push.example/one")
        self._subscribe("https://push.example/two")
        calls = []

        with mock.patch.dict("sys.modules",
                             {"pywebpush": _fake_pywebpush(calls)}):
            sent = web_push.notify("hello both")

        self.assertEqual(2, sent)
        self.assertEqual(2, len(calls))

    def test_a_gone_subscription_is_pruned_by_the_next_push(self):
        self._subscribe()
        calls = []
        fake = mock.MagicMock()
        gone = Exception("gone")
        gone.response = mock.Mock(status_code=410)
        fake.webpush.side_effect = gone

        with mock.patch.dict("sys.modules", {"pywebpush": fake}):
            sent = web_push.notify("hello")

        self.assertEqual(0, sent)
        self.assertEqual([], calls)
        self.assertEqual(0, web_push.subscriptions_count())
