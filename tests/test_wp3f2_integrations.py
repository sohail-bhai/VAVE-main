"""WP-3F.2 regression suite: Developer, Smart-Home, Generic REST, Weather (T-054), and CLIs.

100% isolated: real loopback ThreadingHTTPServer fixtures, synthetic tokens,
cancellation tokens, mocked subprocesses, zero external network or live devices.
"""
from __future__ import annotations

import datetime
import io
import json
import subprocess
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from assistant import github_agent, gitlab_agent, home, remote, system_tasks, web_api
from assistant.call_context import Cancelled, cancellation_scope
from assistant.integrations import antigravity, openclaw, opencode


class _StopToken:
    def __init__(self, cancelled: bool = True):
        self._cancelled = cancelled

    def check(self):
        if self._cancelled:
            raise Cancelled("stopped by user")


class CentralHttpHardeningTests(unittest.TestCase):
    """3F.2-01 & 3F.2-03: bounded reads, TLS context, cancellation, redirects, redaction."""

    def test_read_bounded_rejects_oversized_response(self):
        small = io.BytesIO(b"hello")
        self.assertEqual(web_api.read_bounded(small, max_bytes=10), b"hello")
        big = io.BytesIO(b"x" * 64)
        with self.assertRaises(web_api.WebApiError):
            web_api.read_bounded(big, max_bytes=32)

    def test_open_checked_respects_cancellation_and_uses_verified_tls(self):
        req = urllib.request.Request("https://93.184.216.34/api")
        with cancellation_scope(_StopToken(True)):
            with self.assertRaises(Cancelled):
                web_api.open_checked(req, allow_private=False)

        captured = {}
        orig_build = urllib.request.build_opener

        def _spy_build(*handlers):
            for h in handlers:
                if isinstance(h, urllib.request.HTTPSHandler):
                    captured["ctx"] = h._context
            return orig_build(*handlers)

        with mock.patch("urllib.request.build_opener", side_effect=_spy_build), \
                mock.patch("urllib.request.OpenerDirector.open", return_value=io.BytesIO(b"{}")):
            web_api.open_checked(req, allow_private=False)
        self.assertIn("ctx", captured)
        self.assertTrue(captured["ctx"].check_hostname)
        self.assertEqual(captured["ctx"].verify_mode, 2)  # ssl.CERT_REQUIRED

    def test_loopback_redirect_policy_and_error_sanitization(self):
        seen = []

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                seen.append((self.path, self.headers.get("Authorization")))
                if self.path == "/same":
                    self.send_response(302)
                    self.send_header("Location", "/ok")
                    self.end_headers()
                    return
                if self.path == "/loop":
                    self.send_response(302)
                    self.send_header("Location", "/loop")
                    self.end_headers()
                    return
                if self.path == "/big":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"A" * (web_api.MAX_RESPONSE_BYTES + 100))
                    return
                if self.path == "/401":
                    self.send_response(401)
                    self.end_headers()
                    self.wfile.write(b'{"message":"bad Authorization: Bearer synth-leak-999"}')
                    return
                if self.path == "/429":
                    self.send_response(429)
                    self.end_headers()
                    self.wfile.write(b'{"message":"rate limited"}')
                    return
                if self.path == "/badjson":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"{not-json")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true,"items":[1,2]}')

        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{port}"
            req = urllib.request.Request(
                f"{base}/same",
                headers={"Authorization": "Bearer synth-same-tok"},
            )
            with web_api.open_checked(
                req, allow_private=True, allowed_hosts=("127.0.0.1",), max_redirections=3
            ) as resp:
                self.assertEqual(json.loads(web_api.read_bounded(resp)), {"ok": True, "items": [1, 2]})
            self.assertEqual(seen[-1], ("/ok", "Bearer synth-same-tok"))

            # Bounded redirect loop terminates cleanly.
            with self.assertRaises(urllib.error.HTTPError) as ctx_loop:
                web_api.open_checked(
                    urllib.request.Request(f"{base}/loop"),
                    allow_private=True, allowed_hosts=("127.0.0.1",), max_redirections=3,
                )
            self.assertEqual(ctx_loop.exception.code, 302)
            ctx_loop.exception.close()

            # Oversized body rejected cleanly.
            with web_api.open_checked(
                urllib.request.Request(f"{base}/big"),
                allow_private=True, allowed_hosts=("127.0.0.1",),
            ) as resp_big:
                with self.assertRaises(web_api.WebApiError):
                    web_api.read_bounded(resp_big)

            # Integration wrappers against real loopback server:
            # Home Assistant read, 401 sanitized, 429, bad JSON, cancellation.
            ha = home.HomeAssistantClient(base_url=base, token="synth-ha-secret")
            with self.assertRaises(home.HomeAssistantError) as ctx_401:
                ha._call("GET", "401")
            self.assertNotIn("synth-leak-999", str(ctx_401.exception))
            self.assertIn("[REDACTED]", str(ctx_401.exception))

            with self.assertRaises(home.HomeAssistantError) as ctx_429:
                ha._call("GET", "429")
            self.assertIn("429", str(ctx_429.exception))

            with cancellation_scope(_StopToken(True)):
                with self.assertRaises(Cancelled):
                    ha._call("GET", "ok")

            # RemoteControlPlane sanitizes HTTP error message.
            rc = remote.RemoteControlPlane(host=base, token="synth-remote-tok")
            with self.assertRaises(remote.RemoteError) as ctx_rc:
                rc._call("GET", "/401")
            self.assertEqual(ctx_rc.exception.status, 401)
            self.assertNotIn("synth-remote-tok", str(ctx_rc.exception))
        finally:
            server.shutdown()
            server.server_close()

    def test_mutating_timeout_never_retries_and_reports_uncertain(self):
        with mock.patch.object(github_agent, "_token", return_value="synth-gh"), \
                mock.patch("assistant.web_api.open_checked", side_effect=TimeoutError("write timed out")) as oc:
            with self.assertRaises(github_agent.GitHubError) as ctx_gh:
                github_agent._request("POST", "repos/a/b/issues", payload={"title": "x"})
        self.assertEqual(oc.call_count, 1)
        self.assertIn("uncertain", str(ctx_gh.exception).lower())

        with mock.patch.object(gitlab_agent, "_token", return_value="synth-gl"), \
                mock.patch("assistant.web_api.open_checked", side_effect=TimeoutError("write timed out")) as oc_gl:
            with self.assertRaises(gitlab_agent.GitLabError) as ctx_gl:
                gitlab_agent._request("POST", "projects/a/issues", payload={"title": "x"})
        self.assertEqual(oc_gl.call_count, 1)
        self.assertIn("uncertain", str(ctx_gl.exception).lower())

        with mock.patch("assistant.web_api.open_checked", side_effect=TimeoutError("write timed out")) as oc_ha:
            with self.assertRaises(home.HomeAssistantError) as ctx_ha:
                home._request("POST", "api/services/light/turn_on", "http://127.0.0.1:8123", "synth-ha", payload={"entity_id": "light.a"})
        self.assertEqual(oc_ha.call_count, 1)
        self.assertIn("uncertain", str(ctx_ha.exception).lower())


class WeatherReliabilityTests(unittest.TestCase):
    """3F.2-05 / T-054: deterministic weather validation, never invents data."""

    def test_valid_invalid_missing_malformed_stale_timeout_and_cancel(self):
        # Empty / invalid location never hits network.
        with mock.patch("requests.get") as rget:
            self.assertIn("valid city", system_tasks.get_weather("   ").lower())
            self.assertIn("valid city", system_tasks.get_weather("London; rm -rf /").lower())
            rget.assert_not_called()

        # Cancellation stops before request.
        with cancellation_scope(_StopToken(True)), mock.patch("requests.get") as rget:
            self.assertIn("cancelled", system_tasks.get_weather("London").lower())
            rget.assert_not_called()

        # Valid fresh response.
        good = mock.Mock(status_code=200)
        good.json.return_value = {
            "current_condition": [{"temp_C": "22", "FeelsLikeC": "21", "weatherDesc": [{"value": "Clear"}]}]
        }
        with mock.patch("requests.get", return_value=good):
            out = system_tasks.get_weather("New York")
        self.assertIn("Clear", out)
        self.assertIn("22°C", out)

        # HTTP 404 location not found.
        with mock.patch("requests.get", return_value=mock.Mock(status_code=404)):
            self.assertIn("could not find", system_tasks.get_weather("NoSuchTown").lower())

        # Malformed JSON.
        bad_json = mock.Mock(status_code=200)
        bad_json.json.side_effect = ValueError("bad json")
        with mock.patch("requests.get", return_value=bad_json):
            self.assertIn("malformed", system_tasks.get_weather("London").lower())

        # Incomplete payload.
        incomplete = mock.Mock(status_code=200)
        incomplete.json.return_value = {"current_condition": [{}]}
        with mock.patch("requests.get", return_value=incomplete):
            self.assertIn("incomplete", system_tasks.get_weather("London").lower())

        # Stale observation explicitly flagged.
        old_ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=12)).isoformat()
        stale = mock.Mock(status_code=200)
        stale.json.return_value = {
            "current_condition": [{
                "temp_C": "15", "FeelsLikeC": "14",
                "weatherDesc": [{"value": "Cloudy"}],
                "observed_at": old_ts,
            }]
        }
        with mock.patch("requests.get", return_value=stale):
            self.assertIn("stale", system_tasks.get_weather("London").lower())

        # Timeout.
        with mock.patch("requests.get", side_effect=TimeoutError("boom")):
            self.assertIn("timed out", system_tasks.get_weather("London").lower())


class CodingCliReliabilityTests(unittest.TestCase):
    """3F.2-06: OpenClaw, OpenCode, and Antigravity honest error/status classification."""

    def test_openclaw_statuses_and_redaction(self):
        with mock.patch.object(openclaw, "find_openclaw_cli", return_value=None):
            self.assertEqual(openclaw.run_openclaw("status")["status"], "not_installed")
        with cancellation_scope(_StopToken(True)):
            self.assertEqual(openclaw.run_openclaw("status")["status"], "cancelled")
        with mock.patch.object(openclaw, "find_openclaw_cli", return_value="openclaw.exe"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="", stderr="Unauthorized: api_key=sk-synthsecret123456")):
            r_auth = openclaw.run_openclaw("status")
        self.assertEqual(r_auth["status"], "needs_auth")
        self.assertNotIn("sk-synthsecret123456", r_auth["error"])
        with mock.patch.object(openclaw, "find_openclaw_cli", return_value="openclaw.exe"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=2, stdout="", stderr="unsupported version 0.1")):
            self.assertEqual(openclaw.run_openclaw("status")["status"], "unsupported")
        with mock.patch.object(openclaw, "find_openclaw_cli", return_value="openclaw.exe"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout="   ", stderr="")):
            self.assertEqual(openclaw.run_openclaw("status")["status"], "empty_output")
        with mock.patch.object(openclaw, "find_openclaw_cli", return_value="openclaw.exe"), \
                mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("openclaw", 5)):
            r_to = openclaw.run_openclaw("status", timeout=5)
        self.assertEqual(r_to["status"], "timeout")
        self.assertTrue(r_to["uncertain"])

    def test_opencode_statuses(self):
        with mock.patch.object(opencode, "find_opencode_cli", return_value=None):
            self.assertEqual(opencode.run_opencode("fix bug")["status"], "not_installed")
        with cancellation_scope(_StopToken(True)):
            self.assertEqual(opencode.run_opencode("fix bug")["status"], "cancelled")
        with mock.patch.object(opencode, "find_opencode_cli", return_value="opencode.exe"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="", stderr="not logged in")):
            self.assertEqual(opencode.run_opencode("fix bug")["status"], "needs_auth")
        with mock.patch.object(opencode, "find_opencode_cli", return_value="opencode.exe"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout="", stderr="")):
            self.assertEqual(opencode.run_opencode("fix bug")["status"], "empty_output")
        with mock.patch.object(opencode, "find_opencode_cli", return_value="opencode.exe"), \
                mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("opencode", 5)):
            r_to = opencode.run_opencode("fix bug", timeout=5)
        self.assertEqual(r_to["status"], "timeout")
        self.assertTrue(r_to["uncertain"])

    def test_antigravity_statuses(self):
        with mock.patch.object(antigravity, "get_agentapi_path", return_value=None):
            self.assertEqual(antigravity.run_antigravity_task("fix bug")["status"], "not_installed")
        with cancellation_scope(_StopToken(True)):
            self.assertEqual(antigravity.run_antigravity_task("fix bug")["status"], "cancelled")
        with mock.patch.object(antigravity, "get_agentapi_path", return_value="agentapi.exe"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="", stderr="unknown flag --foo")):
            self.assertEqual(antigravity.run_antigravity_task("fix bug")["status"], "unsupported")
        with mock.patch.object(antigravity, "get_agentapi_path", return_value="agentapi.exe"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout="", stderr="")):
            self.assertEqual(antigravity.run_antigravity_task("fix bug")["status"], "empty_output")
        with mock.patch.object(antigravity, "get_agentapi_path", return_value="agentapi.exe"), \
                mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("agentapi", 5)):
            r_to = antigravity.run_antigravity_task("fix bug", timeout=5)
        self.assertEqual(r_to["status"], "timeout")
        self.assertTrue(r_to["uncertain"])


if __name__ == "__main__":
    unittest.main()
