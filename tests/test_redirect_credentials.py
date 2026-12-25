"""WP-3B.0B regression tests: DEF-05 credential-bearing HTTP redirect hardening.

Uses synthetic credentials and real loopback HTTP servers (never transmits real
secrets or touches external networks).
"""
from __future__ import annotations

import io
import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from assistant import github_agent, gitlab_agent, home, remote, web_api
from assistant.channels import sms_twilio, whatsapp
from assistant.control import agent_auth


class CheckedRedirectPolicyTests(unittest.TestCase):
    def _make_handler(self, **attrs):
        class _H(web_api._CheckedRedirectHandler):
            pass

        for k, v in attrs.items():
            setattr(_H, k, v)
        return _H()

    def test_cross_origin_rejected_for_credential_bearing_request(self):
        handler = self._make_handler(
            block_downgrade=True, reject_cross_origin_credentials=True
        )
        req = urllib.request.Request(
            "https://93.184.216.34/api",
            headers={"Authorization": "Bearer synth-token-123"},
        )
        with self.assertRaises(web_api.BlockedAddress):
            handler.redirect_request(
                req, io.BytesIO(b""), 302, "Found", {}, "https://93.184.216.35/steal"
            )

    def test_port_change_treated_as_cross_origin(self):
        handler = self._make_handler(
            block_downgrade=True, reject_cross_origin_credentials=True
        )
        req = urllib.request.Request(
            "https://93.184.216.34:443/api",
            headers={"PRIVATE-TOKEN": "synth-gitlab-456"},
        )
        with self.assertRaises(web_api.BlockedAddress):
            handler.redirect_request(
                req, io.BytesIO(b""), 307, "Temp", {}, "https://93.184.216.34:8443/api"
            )

    def test_https_to_http_downgrade_refused_when_block_downgrade(self):
        handler = self._make_handler(block_downgrade=True)
        req = urllib.request.Request(
            "https://93.184.216.34/api",
            headers={"Authorization": "Bearer synth-token-123"},
        )
        with self.assertRaises(web_api.BlockedAddress):
            handler.redirect_request(
                req, io.BytesIO(b""), 302, "Found", {}, "http://93.184.216.34/api"
            )

    def test_metadata_refused_even_when_allow_private_true(self):
        handler = self._make_handler(allow_private=True, block_downgrade=True)
        req = urllib.request.Request(
            "http://192.168.1.50:8123/api/states",
            headers={"Authorization": "Bearer synth-ha-token"},
        )
        for target in (
            "http://169.254.169.254/latest/meta-data/",
            "http://100.100.100.200/latest/meta-data/",
        ):
            with self.subTest(target=target):
                with self.assertRaises(web_api.BlockedAddress):
                    handler.redirect_request(req, io.BytesIO(b""), 302, "Found", {}, target)

    def test_same_origin_redirect_keeps_credentials(self):
        handler = self._make_handler(
            block_downgrade=True,
            reject_cross_origin_credentials=True,
            allowed_hosts=("93.184.216.34",),
        )
        req = urllib.request.Request(
            "https://93.184.216.34/old",
            headers={"Authorization": "Bearer synth-same-origin"},
        )
        new_req = handler.redirect_request(
            req, io.BytesIO(b""), 302, "Found", {}, "https://93.184.216.34/new"
        )
        self.assertEqual(new_req.get_header("Authorization"), "Bearer synth-same-origin")

    def test_malformed_redirect_url_fails_closed(self):
        handler = self._make_handler(block_downgrade=True)
        req = urllib.request.Request(
            "https://93.184.216.34/old",
            headers={"Authorization": "Bearer synth-token"},
        )
        with self.assertRaises(web_api.BlockedAddress):
            handler.redirect_request(
                req, io.BytesIO(b""), 302, "Found", {}, "https://[bad-url/path"
            )

    def test_unredirected_credential_header_stripped_on_cross_origin(self):
        handler = self._make_handler(
            block_downgrade=False, reject_cross_origin_credentials=False
        )
        req = urllib.request.Request("http://93.184.216.34/start")
        req.add_unredirected_header("Authorization", "Bearer synth-unred")
        new_req = handler.redirect_request(
            req, io.BytesIO(b""), 302, "Found", {}, "http://93.184.216.35/other"
        )
        self.assertNotIn("authorization", {k.lower() for k in new_req.headers})
        self.assertNotIn(
            "authorization", {k.lower() for k in new_req.unredirected_hdrs}
        )

    def test_allowed_hosts_blocks_unintended_destination(self):
        req = urllib.request.Request(
            "https://93.184.216.34/v1",
            headers={"Authorization": "Bearer synth-tok"},
        )
        with self.assertRaises(web_api.BlockedAddress):
            web_api.open_checked(
                req, allow_private=False, allowed_hosts=("api.github.com",)
            )

    def test_sanitize_http_error_redacts_secrets_and_auth_headers(self):
        raw = (
            "HTTP 401 Authorization: Bearer synth-super-secret "
            "PRIVATE-TOKEN=synth-gl-secret raw=synth-raw-tok"
        )
        clean = web_api.sanitize_http_error(raw, "synth-raw-tok")
        for leaked in ("synth-super-secret", "synth-gl-secret", "synth-raw-tok"):
            self.assertNotIn(leaked, clean)
        self.assertIn("[REDACTED]", clean)


class LoopbackRedirectEndToEndTests(unittest.TestCase):
    def test_redirect_loop_terminates_and_same_origin_local_ha_works(self):
        hits = []

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                hits.append((self.path, self.headers.get("Authorization")))
                if self.path == "/loop":
                    self.send_response(302)
                    self.send_header("Location", "/loop")
                    self.end_headers()
                    return
                if self.path == "/start":
                    self.send_response(302)
                    self.send_header("Location", "/ok")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": True}).encode("utf-8"))

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{srv.server_port}"
            # Same-origin local Home Assistant redirect succeeds with Bearer kept.
            res = home._request("GET", "/start", base, "synth-ha-local")
            self.assertEqual(res, {"ok": True})
            self.assertEqual(hits[-1], ("/ok", "Bearer synth-ha-local"))

            # Redirect loop terminates safely (bounded max_redirections/repeats).
            with self.assertRaises(home.HomeAssistantError):
                home._request("GET", "/loop", base, "synth-ha-local")
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)


class AllSevenCallersUseCheckedOpenerTests(unittest.TestCase):
    def _fake_resp(self, payload: dict):
        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps(payload).encode("utf-8")

        return _Resp()

    def test_github_uses_open_checked_and_redacts_errors(self):
        with (
            mock.patch.object(github_agent, "_token", return_value="synth-gh-tok"),
            mock.patch.object(github_agent, "_host", return_value="https://api.github.com"),
            mock.patch("assistant.web_api.open_checked", return_value=self._fake_resp({"ok": True})) as m,
        ):
            self.assertEqual(github_agent._request("GET", "user"), {"ok": True})
            self.assertFalse(m.call_args.kwargs["allow_private"])
            self.assertTrue(m.call_args.kwargs["reject_cross_origin_credentials"])
            self.assertTrue(m.call_args.kwargs["block_downgrade"])

        with (
            mock.patch.object(github_agent, "_token", return_value="synth-gh-tok"),
            mock.patch.object(github_agent, "_host", return_value="https://api.github.com"),
            mock.patch("assistant.web_api.open_checked", side_effect=RuntimeError("bad synth-gh-tok")),
        ):
            with self.assertRaises(github_agent.GitHubError) as ctx:
                github_agent._request("GET", "user")
            self.assertNotIn("synth-gh-tok", str(ctx.exception))

    def test_gitlab_uses_open_checked_and_redacts_errors(self):
        with (
            mock.patch.object(gitlab_agent, "_token", return_value="synth-gl-tok"),
            mock.patch.object(gitlab_agent, "_host", return_value="https://gitlab.example.com"),
            mock.patch("assistant.web_api.open_checked", return_value=self._fake_resp({"id": 1})) as m,
        ):
            self.assertEqual(gitlab_agent._request("GET", "projects"), {"id": 1})
            self.assertTrue(m.call_args.kwargs["allow_private"])
            self.assertTrue(m.call_args.kwargs["reject_cross_origin_credentials"])

        with (
            mock.patch.object(gitlab_agent, "_token", return_value="synth-gl-tok"),
            mock.patch.object(gitlab_agent, "_host", return_value="https://gitlab.example.com"),
            mock.patch("assistant.web_api.open_checked", side_effect=RuntimeError("err synth-gl-tok")),
        ):
            with self.assertRaises(gitlab_agent.GitLabError) as ctx:
                gitlab_agent._request("GET", "projects")
            self.assertNotIn("synth-gl-tok", str(ctx.exception))

    def test_home_and_remote_use_open_checked(self):
        with mock.patch("assistant.web_api.open_checked", return_value=self._fake_resp({"state": "on"})) as m:
            self.assertEqual(home._request("GET", "/api/states", "http://192.168.1.5:8123", "synth-ha"), {"state": "on"})
            self.assertTrue(m.call_args.kwargs["allow_private"])
            self.assertTrue(m.call_args.kwargs["reject_cross_origin_credentials"])

        client = remote.RemoteControlPlane(host="http://100.64.0.10:8765", token="synth-remote")
        with mock.patch("assistant.web_api.open_checked", return_value=self._fake_resp({"ok": True})) as m:
            self.assertEqual(client._call("GET", "/api/status"), {"ok": True})
            self.assertTrue(m.call_args.kwargs["allow_private"])
            self.assertTrue(m.call_args.kwargs["reject_cross_origin_credentials"])

    def test_sms_twilio_whatsapp_and_agent_auth_use_open_checked(self):
        twilio_cfg = {"enabled": True, "sid": "AC0001", "token": "synth-tw-tok", "from": "+15550000001"}
        with (
            mock.patch.object(sms_twilio, "_config", return_value=twilio_cfg),
            mock.patch("assistant.web_api.open_checked", return_value=self._fake_resp({"sid": "SM1"})) as m,
        ):
            self.assertTrue(sms_twilio.send("+15550000002", "hi"))
            self.assertEqual(m.call_args.kwargs["allowed_hosts"], ("api.twilio.com",))
            self.assertFalse(m.call_args.kwargs["allow_private"])

        wa_cfg = {"enabled": True, "token": "synth-wa-tok", "phone_id": "12345", "verify": "", "version": "v20.0"}
        with (
            mock.patch.object(whatsapp, "_config", return_value=wa_cfg),
            mock.patch("assistant.web_api.open_checked", return_value=self._fake_resp({"messages": [{"id": "m1"}]})) as m,
        ):
            self.assertTrue(whatsapp.send("+15550000002", "hi"))
            self.assertEqual(m.call_args.kwargs["allowed_hosts"], ("graph.facebook.com",))
            self.assertFalse(m.call_args.kwargs["allow_private"])

        with mock.patch("assistant.web_api.open_checked", return_value=self._fake_resp({"value": "v"})) as m:
            self.assertEqual(agent_auth._post_json("https://broker.example.com/redeem", {"grant_secret": "synth"}), {"value": "v"})
            self.assertFalse(m.call_args.kwargs["allow_private"])
            self.assertTrue(m.call_args.kwargs["reject_cross_origin_credentials"])


if __name__ == "__main__":
    unittest.main()
