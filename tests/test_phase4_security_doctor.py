"""Phase 4 TDD tests: single-use WS stream tickets, safety coverage floors,
unified DEGRADED doctor verdict, and Tailscale DERP/P2P diagnostics.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


class WebSocketTicketAuthTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="vave-ws-ticket-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.guard = ApiSecurity(self.store, require_auth=True, trust_local=False)
        self.app = create_app(control=self.plane, security=self.guard)
        self.client = TestClient(self.app)

        code = self.guard.issue_pairing_code()["code"]
        _, token = self.guard.pair(code, "Phone")
        self.headers = {"Authorization": f"Bearer {token}"}

    def tearDown(self):
        self.app.state.app_watcher.stop_all()
        self.store.close()
        import shutil
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_ws_events_and_notifications_accept_single_use_ticket_and_reject_reuse(self):
        for ws_path in ("/ws/events", "/ws/notifications", "/ws/activity"):
            with self.subTest(ws_path=ws_path):
                mint_res = self.client.post("/api/events/ticket", headers=self.headers)
                self.assertEqual(200, mint_res.status_code)
                ticket = mint_res.json()["ticket"]

                with self.client.websocket_connect(f"{ws_path}?ticket={ticket}") as ws:
                    self.assertIsNotNone(ws)

                # Reusing the same single-use ticket must be refused cleanly.
                with self.assertRaises(Exception):
                    with self.client.websocket_connect(f"{ws_path}?ticket={ticket}"):
                        pass

    def test_ws_rejects_bogus_ticket(self):
        with self.assertRaises(Exception):
            with self.client.websocket_connect("/ws/events?ticket=not-a-valid-ticket"):
                pass


class TailscaleDiagnosticsTests(unittest.TestCase):
    def test_probe_tailscale_reports_relay_only_and_direct_p2p_peers(self):
        from assistant.api import routes_system

        fake_status = {
            "BackendState": "Running",
            "Self": {
                "TailscaleIPs": ["100.120.89.103"],
                "DNSName": "pc.tail123.ts.net.",
            },
            "Peer": {
                "peer1": {"HostName": "OnePlus-12R", "Online": True, "Relay": "bom", "CurAddr": ""},
                "peer2": {"HostName": "Workstation", "Online": True, "Relay": "sin", "CurAddr": "1.2.3.4:41641"},
                "peer3": {"HostName": "OfflineBox", "Online": False, "Relay": "bom", "CurAddr": ""},
            },
        }
        proc = mock.Mock(returncode=0, stdout=json.dumps(fake_status))
        with mock.patch("assistant.api.routes_system._find_tailscale_exe", return_value="tailscale.exe"), \
             mock.patch("assistant.api.routes_system.subprocess.run", return_value=proc):
            info = routes_system._probe_tailscale()

        self.assertTrue(info["connected"])
        self.assertEqual("100.120.89.103", info["ip"])
        self.assertEqual(2, info["peers_online"])
        self.assertEqual(1, info["relay_only_peers"])
        self.assertEqual(["bom", "sin"], info["relays"])

    def test_doctor_check_tailscale_handles_absent_and_relayed_states(self):
        from assistant import doctor

        with mock.patch("assistant.api.routes_system._probe_tailscale", return_value={"installed": False, "connected": False, "ip": "", "dns_name": ""}):
            absent = doctor.check_tailscale()
        self.assertEqual(doctor.OK, absent["status"])
        self.assertIn("not installed", absent["detail"])

        with mock.patch("assistant.api.routes_system._probe_tailscale", return_value={
            "installed": True, "connected": True, "ip": "100.120.89.103",
            "peers_online": 1, "relay_only_peers": 1, "relays": ["bom"],
        }):
            relayed = doctor.check_tailscale()
        self.assertEqual(doctor.OK, relayed["status"])
        self.assertIn("DERP relay bom", relayed["detail"])


class CoverageAndDoctorVerdictTests(unittest.TestCase):
    def test_safety_core_modules_have_explicit_coverage_floors(self):
        from scripts.coverage_report import FLOORS

        for mod in (
            "assistant/control/policy.py",
            "assistant/guard.py",
            "assistant/notify_policy.py",
            "assistant/control/executor.py",
            "assistant/shell_guard.py",
            "assistant/api/auth.py",
        ):
            self.assertIn(mod, FLOORS)
            self.assertGreater(FLOORS[mod], 0.0)

    def test_doctor_format_report_includes_unified_verdict(self):
        from assistant import doctor

        txt = doctor.format_report([
            {"name": "A", "status": doctor.OK, "detail": "fine", "fix": ""},
            {"name": "B", "status": doctor.WARN, "detail": "degraded check", "fix": "fix it"},
        ])
        self.assertIn("DEGRADED", txt)


if __name__ == "__main__":
    unittest.main()
