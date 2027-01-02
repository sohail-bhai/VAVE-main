"""Channel adapters and the shared chat router.

A message from any channel lands in the same role gate, adapters never
touch the network while disabled, and the webhooks refuse their handshake
unless the shared secret matches.
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import chat_memory, reminders
from assistant.channels import base, sms_twilio, whatsapp


def _settings(**overrides):
    base_settings = {
        "channel_peers": [
            {"channel": "whatsapp", "from": "+100", "role": "family"},
            {"channel": "sms", "from": "+200", "role": "owner"},
        ],
        "whatsapp_enabled": True, "whatsapp_access_token": "EAAG-real",
        "whatsapp_phone_number_id": "999", "whatsapp_verify_token": "vhook",
        "whatsapp_api_version": "v20.0",
        "sms_enabled": True, "twilio_account_sid": "ACreal",
        "twilio_auth_token": "ttoken", "twilio_from_number": "+300",
    }
    base_settings.update(overrides)
    return lambda key, default=None: base_settings.get(key, default)


class RouterTests(unittest.TestCase):

    def setUp(self):
        # The router really remembers the message and really stores the
        # reminder. Point both stores at this test's own folder, or a run
        # writes the user's data/chat_memory.json and data/reminders.json.
        self.tempdir = tempfile.mkdtemp(prefix="vave-channels-router-")
        self.addCleanup(shutil.rmtree, self.tempdir, True)
        for module, name in ((chat_memory, "chat_memory.json"),
                             (reminders, "reminders.json")):
            patcher = mock.patch.object(module, "DATA_PATH",
                                        str(Path(self.tempdir) / name))
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_guest_gets_words_and_nothing_else(self):
        with mock.patch.object(base, "peers_for",
                               lambda c, s: "guest"), \
                mock.patch.object(whatsapp, "_config", _settings()), \
                mock.patch("assistant.channels.base._question_answer",
                           return_value="words") as answer, \
                mock.patch("assistant.channels.base._enqueue_command") as enqueue:
            reply = base.route_text("whatsapp", "+999", "what is 2+2")
        self.assertEqual("words", reply)
        answer.assert_called_once()
        enqueue.assert_not_called()

    def test_a_guest_cannot_kill(self):
        with mock.patch.object(base, "peers_for", lambda c, s: "guest"):
            reply = base.route_text("whatsapp", "+999", "/kill")
        self.assertIn("isn't available", reply)

    def test_owner_commands_are_queued_on_the_single_queue(self):
        with mock.patch.object(base, "peers_for", lambda c, s: "owner"), \
                mock.patch("assistant.channels.base._enqueue_command",
                           return_value=1) as enqueue, \
                mock.patch("assistant.chat_memory.remember"):
            reply = base.route_text("sms", "+200", "open notepad")
        self.assertEqual("On it.", reply)
        enqueue.assert_called_once()
        self.assertEqual("sms:+200", enqueue.call_args[0][1])

    def test_remind_is_handled_inline_on_any_channel(self):
        with mock.patch.object(base, "peers_for", lambda c, s: "family"), \
                mock.patch("assistant.chat_memory.remember"):
            reply = base.route_text("whatsapp", "+100",
                                    "remind me in 10 minutes drink water")
        self.assertIn("Reminder set", reply)
        # Stored in this test's folder, not in the real data folder.
        self.assertEqual(1, len(reminders.pending("whatsapp:+100")))

    def test_unknown_senders_are_guests(self):
        with mock.patch("assistant.config.get_setting", _settings()):
            self.assertEqual("guest", base.peers_for("whatsapp", "+999"))
            self.assertEqual("family", base.peers_for("whatsapp", "+100"))
            self.assertEqual("owner", base.peers_for("sms", "+200"))


class DeliverReplyTests(unittest.TestCase):

    def test_prefixed_chat_ids_go_to_their_adapter(self):
        fake = mock.MagicMock()
        fake.name = "whatsapp"
        with mock.patch.object(base, "_registry", {"whatsapp": fake}):
            self.assertTrue(base.deliver_reply("whatsapp:+100", "hello"))
        fake.send.assert_called_once_with("+100", "hello")

    def test_an_unrouted_channel_is_contained(self):
        with mock.patch.object(base, "_registry", {}):
            self.assertFalse(base.deliver_reply("carrier:pigeon", "hello"))

    def test_a_plain_chat_id_has_no_channel_and_is_dropped(self):
        # Telegram (the only owner of plain chat ids) is decommissioned;
        # an unprefixed reply now drops instead of falling back to it.
        with mock.patch.object(base, "_registry", {"whatsapp": mock.MagicMock()}):
            self.assertFalse(base.deliver_reply("1000", "hello"))


class WhatsAppAdapterTests(unittest.TestCase):

    def test_disabled_adapter_never_touches_the_network(self):
        with mock.patch("assistant.config.get_setting",
                        _settings(whatsapp_enabled=False)), \
                mock.patch("urllib.request.urlopen") as urlopen:
            self.assertFalse(whatsapp.send("+100", "hi"))
        urlopen.assert_not_called()

    def test_send_builds_a_cloud_api_text_message(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = \
            b'{"messages": [{"id": "wamid"}]}'
        with mock.patch("assistant.config.get_setting", _settings()), \
                mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            self.assertTrue(whatsapp.send("+100", "hi"))
        request = urlopen.call_args[0][0]
        self.assertIn("/999/messages", request.full_url)
        self.assertEqual("Bearer EAAG-real", request.headers["Authorization"])
        self.assertIn(b'"to": "+100"', request.data)

    def test_inbound_payload_is_parsed_to_sender_text_pairs(self):
        payload = {"entry": [{"changes": [{"value": {"messages": [
            {"from": "+100", "type": "text", "text": {"body": "hello"}},
            {"from": "+101", "type": "image", "text": {"body": "ignored"}},
        ]}}]}]}
        self.assertEqual([("+100", "hello")], whatsapp.parse_inbound(payload))

    def test_the_handshake_needs_the_right_token(self):
        self.assertEqual("12345", whatsapp.check_verify_token(
            "subscribe", "vhook", "12345", expected="vhook"))
        self.assertIsNone(whatsapp.check_verify_token(
            "subscribe", "wrong", "12345", expected="vhook"))
        self.assertIsNone(whatsapp.check_verify_token(
            "unsubscribe", "vhook", "12345", expected="vhook"))


class SmsAdapterTests(unittest.TestCase):

    def test_disabled_adapter_never_touches_the_network(self):
        with mock.patch("assistant.config.get_setting",
                        _settings(sms_enabled=False)), \
                mock.patch("urllib.request.urlopen") as urlopen:
            self.assertFalse(sms_twilio.send("+200", "hi"))
        urlopen.assert_not_called()

    def test_send_posts_to_twilio_with_basic_auth(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b'{"sid": "SM1"}'
        with mock.patch("assistant.config.get_setting", _settings()), \
                mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            self.assertTrue(sms_twilio.send("+200", "hi"))
        request = urlopen.call_args[0][0]
        self.assertIn("/Accounts/ACreal/Messages.json", request.full_url)
        self.assertTrue(request.headers["Authorization"].startswith("Basic "))
        self.assertIn(b"To=%2B200", request.data)

    def test_inbound_form_is_parsed(self):
        self.assertEqual([("+200", "hi")],
                         sms_twilio.parse_inbound({"From": "+200", "Body": "hi"}))
        self.assertEqual([], sms_twilio.parse_inbound({"From": "", "Body": "hi"}))

    def test_signature_validation_accepts_a_real_signature_only(self):
        import base64, hashlib, hmac
        url = "https://pc:8765/api/webhooks/sms"
        params = {"From": "+200", "Body": "hi"}
        joined = "".join(f"{k}{v}" for k, v in sorted(params.items()))
        good = base64.b64encode(hmac.new(
            b"ttoken", (url + joined).encode(), hashlib.sha1).digest()).decode()
        self.assertTrue(sms_twilio.validate_signature("ttoken", url, params, good))
        self.assertFalse(sms_twilio.validate_signature("ttoken", url, params, "bad"))
        self.assertFalse(sms_twilio.validate_signature("", url, params, good))


class WebhookEndpointTests(unittest.TestCase):
    """The webhooks end to end through the app, with the router faked out."""

    def setUp(self):
        from fastapi.testclient import TestClient
        from assistant.api import create_app
        from assistant.api.auth import ApiSecurity
        from assistant.control.executor import TaskExecutor
        from assistant.control.service import ControlPlane
        from assistant.control.store import ControlStore
        from assistant import confirm as _confirm
        self._orig_broker_bus = _confirm._broker._bus
        _confirm._broker._bus = None
        self.addCleanup(setattr, _confirm._broker, "_bus",
                        self._orig_broker_bus)

        self.tempdir = tempfile.mkdtemp(prefix="vave-channels-test-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.executor = TaskExecutor(plane=self.plane,
                                     runner=lambda i, c: f"Handled: {i}")
        self.security = ApiSecurity(self.store, require_auth=False,
                                    rate_limit_per_minute=10000)
        self.client = TestClient(create_app(control=self.plane,
                                            executor=self.executor,
                                            security=self.security))

    def tearDown(self):
        self.client.close()
        self.plane.close()
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_whatsapp_handshake_requires_the_verify_token(self):
        with mock.patch("assistant.config.get_setting",
                        _settings(whatsapp_verify_token="vhook")):
            ok = self.client.get("/api/webhooks/whatsapp", params={
                "hub.mode": "subscribe", "hub.verify_token": "vhook",
                "hub.challenge": "abc"})
            bad = self.client.get("/api/webhooks/whatsapp", params={
                "hub.mode": "subscribe", "hub.verify_token": "nope",
                "hub.challenge": "abc"})
        self.assertEqual(200, ok.status_code)
        self.assertEqual("abc", ok.text)
        self.assertEqual(403, bad.status_code)

    def _whatsapp_post(self, payload, secret=None, tamper=False):
        import hashlib
        import hmac as _hmac
        import json as _json
        body = _json.dumps(payload).encode("utf-8")
        headers = {}
        if secret is not None:
            sig = _hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
            headers["x-hub-signature-256"] = "sha256=" + ("0" * 64 if tamper else sig)
        return self.client.post("/api/webhooks/whatsapp", content=body,
                                headers={"content-type": "application/json", **headers})

    def test_whatsapp_inbound_reaches_the_router_and_replies(self):
        from assistant.channels import whatsapp as _wa
        payload = {"entry": [{"changes": [{"value": {"messages": [
            {"from": "+100", "type": "text", "text": {"body": "hello"}}]}}]}]}
        try:
            with mock.patch("assistant.api.app.get_setting",
                            _settings(whatsapp_app_secret="appsecret")), \
                    mock.patch("assistant.channels.route_text",
                            return_value="hi there") as route, \
                    mock.patch("assistant.channels.whatsapp.send",
                               return_value=True) as send:
                res = self._whatsapp_post(payload, secret="appsecret")
                self.assertEqual(200, res.status_code)
                self.assertTrue(_wa.drain_inbound_queue(timeout=3.0))
            route.assert_called_once()
            send.assert_called_once_with("+100", "hi there")
        finally:
            _wa.stop_inbound_worker(timeout=1.0)

    def test_whatsapp_unsigned_post_is_refused_before_routing(self):
        # Phase 2G L7: no app secret configured -> inbound disabled (503),
        # and a bad signature -> 403. Neither may reach the chat router.
        payload = {"entry": [{"changes": [{"value": {"messages": [
            {"from": "+100", "type": "text", "text": {"body": "hello"}}]}}]}]}
        with mock.patch("assistant.api.app.get_setting",
                        _settings(whatsapp_app_secret="")), \
                mock.patch("assistant.channels.route_text") as route:
            res = self._whatsapp_post(payload)
            self.assertEqual(503, res.status_code)
            route.assert_not_called()
        with mock.patch("assistant.api.app.get_setting",
                        _settings(whatsapp_app_secret="appsecret")), \
                mock.patch("assistant.channels.route_text") as route:
            res = self._whatsapp_post(payload, secret="appsecret", tamper=True)
            self.assertEqual(403, res.status_code)
            route.assert_not_called()

    def test_sms_inbound_answers_with_twiml(self):
        with mock.patch("assistant.api.app.get_setting",
                        _settings(twilio_auth_token="ttoken")), \
                mock.patch("assistant.channels.sms_twilio.validate_signature",
                           return_value=True), \
                mock.patch("assistant.channels.route_text",
                           return_value="hi <there>"):
            res = self.client.post("/api/webhooks/sms",
                                   data={"From": "+200", "Body": "hello"})
        self.assertEqual(200, res.status_code)
        self.assertIn("<Message>hi &lt;there&gt;</Message>", res.text)

    def test_sms_without_auth_token_is_disabled_not_open(self):
        # Phase 2G L7: missing token fails closed before routing.
        with mock.patch("assistant.api.app.get_setting",
                        _settings(twilio_auth_token="")), \
                mock.patch("assistant.channels.route_text") as route:
            res = self.client.post("/api/webhooks/sms",
                                   data={"From": "+200", "Body": "hello"})
        self.assertEqual(503, res.status_code)
        route.assert_not_called()

    def test_sms_inbound_rejects_a_bad_signature(self):
        with mock.patch("assistant.api.app.get_setting",
                        _settings(twilio_auth_token="ttoken")), \
                mock.patch("assistant.channels.sms_twilio.validate_signature",
                           return_value=False):
            res = self.client.post("/api/webhooks/sms",
                                   data={"From": "+200", "Body": "hello"})
        self.assertEqual(403, res.status_code)

    def test_disabled_channels_do_not_route(self):
        with mock.patch("assistant.api.app.get_setting", _settings(
                sms_enabled=False, whatsapp_enabled=False)), \
                mock.patch("assistant.channels.route_text") as route:
            self.assertEqual(403, self.client.post("/api/webhooks/sms", data={"Body": "hi"}).status_code)
            self.assertEqual(403, self._whatsapp_post({}, secret="appsecret").status_code)
            route.assert_not_called()

    def test_duplicate_twilio_params_are_rejected(self):
        with mock.patch("assistant.api.app.get_setting", _settings()), \
                mock.patch("assistant.channels.route_text") as route:
            result = self.client.post("/api/webhooks/sms", content="From=%2B200&Body=one&Body=two",
                                      headers={"content-type": "application/x-www-form-urlencoded"})
            self.assertEqual(400, result.status_code)
            route.assert_not_called()


class VoiceCallTests(unittest.TestCase):
    """VAVE answers a call, takes one instruction, speaks the reply."""

    def test_the_gather_twi_ml_listens_once(self):
        from assistant.channels import voice_twilio
        xml = voice_twilio.gather_twiml()
        self.assertIn('<Gather input="speech"', xml)
        self.assertIn("/api/webhooks/voice/answer", xml)
        self.assertIn("<Say>", xml)

    def test_the_answer_twi_ml_escapes_what_it_speaks(self):
        from assistant.channels import voice_twilio
        xml = voice_twilio.answer_twiml("done <really>")
        self.assertIn("done &lt;really&gt;", xml)
        self.assertNotIn("<really>", xml)

    def test_speech_goes_through_the_shared_router(self):
        from assistant.channels import voice_twilio
        with mock.patch("assistant.channels.base.route_text",
                        return_value="opened notes") as route:
            reply = voice_twilio.handle_speech("+200", "open the notes")
        self.assertEqual("opened notes", reply)
        route.assert_called_once_with("voice", "+200", "open the notes")

    def test_an_empty_instruction_is_not_routed(self):
        from assistant.channels import voice_twilio
        with mock.patch("assistant.channels.base.route_text") as route:
            reply = voice_twilio.handle_speech("+200", "   ")
        route.assert_not_called()
        self.assertIn("did not catch", reply)

    def test_the_webhooks_are_closed_while_disabled(self):
        from fastapi.testclient import TestClient
        from assistant.api import create_app
        from assistant.api.auth import ApiSecurity
        from assistant.control.executor import TaskExecutor
        from assistant.control.service import ControlPlane
        from assistant.control.store import ControlStore

        tempdir = tempfile.mkdtemp(prefix="vave-voice-test-")
        self.addCleanup(shutil.rmtree, tempdir, True)
        store = ControlStore(Path(tempdir) / "control.db")
        plane = ControlPlane(store=store)
        executor = TaskExecutor(plane=plane, runner=lambda i, c: "ok")
        security = ApiSecurity(store, require_auth=False,
                               rate_limit_per_minute=10000)
        client = TestClient(create_app(control=plane, executor=executor,
                                       security=security))
        self.addCleanup(plane.close)
        self.addCleanup(client.close)
        with mock.patch("assistant.channels.voice_twilio.enabled",
                        return_value=False):
            res = client.post("/api/webhooks/voice", data={"From": "+200"})
        self.assertEqual(403, res.status_code)


class ChannelUnmockedSecurityPhase2HTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from assistant.api import create_app
        from assistant.api.auth import ApiSecurity
        from assistant.control.executor import TaskExecutor
        from assistant.control.service import ControlPlane
        from assistant.control.store import ControlStore

        self.tempdir = tempfile.mkdtemp(prefix="vave-chan-sec-")
        self.addCleanup(shutil.rmtree, self.tempdir, True)
        store = ControlStore(Path(self.tempdir) / "control.db")
        plane = ControlPlane(store=store)
        executor = TaskExecutor(plane=plane, runner=lambda i, c: "ok")
        security = ApiSecurity(store, require_auth=False,
                               rate_limit_per_minute=10000)
        self.client = TestClient(create_app(control=plane, executor=executor,
                                            security=security))
        self.addCleanup(plane.close)
        self.addCleanup(self.client.close)

    @staticmethod
    def _twilio_sig(token: str, url: str, params: dict) -> str:
        import base64
        import hashlib
        import hmac

        joined = "".join(f"{k}{v}" for k, v in sorted(params.items()))
        digest = hmac.new(token.encode("utf-8"),
                          (url + joined).encode("utf-8"),
                          hashlib.sha1).digest()
        return base64.b64encode(digest).decode("ascii")

    def test_unmocked_sms_twilio_hmac_accepts_valid_and_rejects_tamper(self):
        params = {"Body": "hello world", "From": "+200"}
        good_sig = self._twilio_sig("ttoken", "http://testserver/api/webhooks/sms", params)
        with mock.patch("assistant.api.app.get_setting", _settings(twilio_auth_token="ttoken")), \
                mock.patch("assistant.channels.route_text", return_value="reply ok") as route:
            ok_res = self.client.post(
                "/api/webhooks/sms", data=params,
                headers={"X-Twilio-Signature": good_sig},
            )
            self.assertEqual(200, ok_res.status_code)
            self.assertIn("<Message>reply ok</Message>", ok_res.text)
            route.assert_called_once()

        with mock.patch("assistant.api.app.get_setting", _settings(twilio_auth_token="ttoken")), \
                mock.patch("assistant.channels.route_text") as route:
            tampered_res = self.client.post(
                "/api/webhooks/sms", data={"Body": "hello world!", "From": "+200"},
                headers={"X-Twilio-Signature": good_sig},
            )
            self.assertEqual(403, tampered_res.status_code)
            route.assert_not_called()

    def test_unresolved_secret_refs_refuse_send_and_verify_without_network(self):
        unresolved_sms = {
            "enabled": True,
            "sid": "secret://twilio_account_sid",
            "token": "secret://twilio_auth_token",
            "from": "+300",
        }
        with mock.patch.object(sms_twilio, "_config", return_value=unresolved_sms), \
                mock.patch("urllib.request.urlopen") as urlopen:
            self.assertFalse(sms_twilio.send("+200", "hello"))
            urlopen.assert_not_called()

        unresolved_wa = {
            "enabled": True,
            "token": "secret://whatsapp_access_token",
            "phone_id": "999",
            "verify": "secret://whatsapp_verify_token",
            "version": "v20.0",
        }
        with mock.patch.object(whatsapp, "_config", return_value=unresolved_wa), \
                mock.patch("urllib.request.urlopen") as urlopen:
            self.assertFalse(whatsapp.send("+100", "hello"))
            urlopen.assert_not_called()
            # Literal "secret://..." probe cannot satisfy WhatsApp verify handshake.
            self.assertIsNone(
                whatsapp.check_verify_token("subscribe", "secret://whatsapp_verify_token", "ch1")
            )


if __name__ == "__main__":
    unittest.main()
