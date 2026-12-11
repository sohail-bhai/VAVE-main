"""Phase 3 TDD tests: remote input injection safety/mapping & Google revoked status propagation."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


class RemoteInputEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="vave-remote-input-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.guard = ApiSecurity(self.store, require_auth=False, trust_local=True)
        self.app = create_app(control=self.plane, security=self.guard)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.app.state.app_watcher.stop_all()
        self.store.close()
        import shutil
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_click_maps_normalized_ratios_to_screen_pixels(self):
        with mock.patch("assistant.api.routes_system._screen_dimensions", return_value=(1920, 1080)), \
             mock.patch("assistant.guard.dry_run_active", return_value=False), \
             mock.patch("assistant.tasks_windows.click_at", return_value="Clicked at (960, 540).") as click_mock:
            res = self.client.post(
                "/api/system/remote-input",
                json={"action": "click", "x_ratio": 0.5, "y_ratio": 0.5},
            )
        self.assertEqual(200, res.status_code, res.text)
        body = res.json()
        self.assertTrue(body["ok"])
        self.assertEqual(960, body["x"])
        self.assertEqual(540, body["y"])
        click_mock.assert_called_once_with(960, 540)

    def test_key_and_type_actions_delegate_safely(self):
        with mock.patch("assistant.guard.dry_run_active", return_value=False), \
             mock.patch("assistant.tasks_windows.press_key", return_value="Pressed ctrl+v.") as press_mock, \
             mock.patch("assistant.tasks_windows.type_text", return_value="Typed 5 characters.") as type_mock:
            res_key = self.client.post("/api/system/remote-input", json={"action": "key", "key": "Ctrl+V"})
            res_type = self.client.post("/api/system/remote-input", json={"action": "type", "text": "hello"})

        self.assertEqual(200, res_key.status_code)
        press_mock.assert_called_once_with("ctrl+v")
        self.assertEqual(200, res_type.status_code)
        type_mock.assert_called_once_with("hello")

    def test_remote_input_rejects_invalid_keys_stopped_host_and_disabled_setting(self):
        with mock.patch("assistant.guard.dry_run_active", return_value=False):
            bad_key = self.client.post("/api/system/remote-input", json={"action": "key", "key": "rm -rf /"})
            self.assertEqual(400, bad_key.status_code)

        self.plane.emergency_stop()
        stopped = self.client.post("/api/system/remote-input", json={"action": "key", "key": "enter"})
        self.assertEqual(409, stopped.status_code)
        self.plane.resume()

    def test_dry_run_simulates_remote_input_without_touching_desktop(self):
        with mock.patch("assistant.guard.dry_run_active", return_value=True), \
             mock.patch("assistant.api.routes_system._screen_dimensions", return_value=(1920, 1080)), \
             mock.patch("assistant.tasks_windows.click_at") as click_mock:
            res = self.client.post("/api/system/remote-input", json={"action": "click", "x_ratio": 0.25, "y_ratio": 0.5})
        self.assertEqual(200, res.status_code)
        self.assertTrue(res.json().get("dry_run"))
        click_mock.assert_not_called()

    def test_remote_screen_disabled_setting_blocks_remote_input(self):
        store = ControlStore(Path(self.tempdir) / "control2.db")
        plane = ControlPlane(store=store)
        guard = ApiSecurity(store, require_auth=False, trust_local=True)
        from assistant.api.routes_system import register_system_routes
        from fastapi import FastAPI
        sub_app = FastAPI()
        try:
            register_system_routes(
                sub_app,
                plane,
                get_setting_fn=lambda k, d=None: False if k == "remote_screen_enabled" else d,
            )
            sub_client = TestClient(sub_app)
            res = sub_client.post("/api/system/remote-input", json={"action": "key", "key": "enter"})
            self.assertEqual(403, res.status_code)
        finally:
            sub_app.state.app_watcher.stop_all()
            plane.close()


class GatewayRevokedGoogleStatusTests(unittest.TestCase):
    def test_gateway_get_status_forwards_revoked_and_reason(self):
        from assistant.workspace.gateway import WorkspaceGateway
        from assistant.workspace import auth

        gateway = WorkspaceGateway()
        fake_state = {
            "state": auth.NEEDS_AUTHORIZATION,
            "revoked": True,
            "reason": "invalid_grant",
            "detail": "Google access expired or was revoked. Reconnect Google to sign in again.",
        }
        with mock.patch.object(auth, "connection_state", return_value=fake_state):
            status = gateway.get_status()

        self.assertFalse(status["connected"])
        self.assertTrue(status.get("revoked"))
        self.assertEqual("invalid_grant", status.get("reason"))


if __name__ == "__main__":
    unittest.main()
