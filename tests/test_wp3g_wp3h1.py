"""Regression tests for WP-3G (API docs gating, GUI redaction) and WP-3H.1
(zero-mention LLM tools, phase3_audit --check, machine-readable gate JSON).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore
from assistant.self_evolution import CapabilityGap, approve_and_implement_gap_tool
from assistant.system_tasks import tell_date
from gui.redaction import REDACTED, redact

ROOT = Path(__file__).resolve().parent.parent


class ApiDocsExposureTests(unittest.TestCase):
    """DEF-17: API docs require loopback or auth, and can be disabled."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="vave-wp3g-docs-")
        self.store = ControlStore(Path(self._tmp.name) / "control.db")
        self.plane = ControlPlane(store=self.store)

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def _client(self, *, trust_local: bool, trusted_hosts: tuple[str, ...]):
        sec = ApiSecurity(
            self.store,
            require_auth=True,
            trust_local=trust_local,
            rate_limit_per_minute=10000,
            trusted_hosts=trusted_hosts,
        )
        return TestClient(create_app(control=self.plane, security=sec)), sec

    def test_non_loopback_unauthenticated_docs_rejected(self):
        client, _ = self._client(trust_local=False, trusted_hosts=())
        for path in ("/docs", "/redoc", "/openapi.json"):
            with self.subTest(path=path):
                resp = client.get(path)
                self.assertEqual(401, resp.status_code)

    def test_non_loopback_authenticated_docs_allowed(self):
        client, sec = self._client(trust_local=False, trusted_hosts=())
        issued = sec.issue_pairing_code()
        code = issued["code"] if isinstance(issued, dict) else issued[0] if isinstance(issued, tuple) else issued
        paired = client.post("/api/pair", json={"code": code, "name": "phone"})
        self.assertEqual(201, paired.status_code)
        token = paired.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        for path in ("/docs", "/redoc", "/openapi.json"):
            with self.subTest(path=path):
                resp = client.get(path, headers=headers)
                self.assertEqual(200, resp.status_code)

    def test_loopback_docs_allowed_by_default(self):
        client, _ = self._client(trust_local=True, trusted_hosts=("testclient",))
        for path in ("/docs", "/openapi.json"):
            with self.subTest(path=path):
                resp = client.get(path)
                self.assertEqual(200, resp.status_code)

    def test_docs_disabled_returns_404_even_on_loopback(self):
        with mock.patch("assistant.api.app.get_setting", side_effect=lambda k, d=None: False if k == "api_docs_enabled" else d):
            client, _ = self._client(trust_local=True, trusted_hosts=("testclient",))
            for path in ("/docs", "/redoc", "/openapi.json"):
                with self.subTest(path=path):
                    resp = client.get(path)
                    self.assertEqual(404, resp.status_code)


class GuiRedactionHardeningTests(unittest.TestCase):
    """G-21: GUI System Log uses central secret sanitation and fails closed."""

    def test_redacts_json_pin_spaced_password_and_pem(self):
        cases = [
            ('{"pin": 1234}', "1234"),
            ('{"password": "my secret phrase"}', "my secret phrase"),
            ("-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQE\n-----END PRIVATE KEY-----", "MIIEvQIBADANBgkqhkiG9w0BAQE"),
        ]
        for raw, secret in cases:
            with self.subTest(secret=secret):
                out = redact(raw)
                self.assertNotIn(secret, out)
                self.assertIn(REDACTED, out)

    def test_ordinary_log_line_preserved(self):
        msg = "Synced 3 reminders cleanly"
        self.assertEqual(msg, redact(msg))

    def test_fails_closed_when_sanitizer_raises(self):
        with mock.patch("assistant.secret_redaction.sanitize_text", side_effect=RuntimeError("boom")):
            self.assertEqual(REDACTED, redact('{"password": "never-leak-this"}'))


class ZeroMentionToolBehaviorTests(unittest.TestCase):
    """WP-3H.1-01: Behavior tests for the last two zero-mention LLM tools."""

    def test_tell_date_formats_and_speaks_today(self):
        with mock.patch("assistant.system_tasks.speak") as speak_mock:
            out = tell_date()
        self.assertTrue(out.startswith("Today's date is "))
        speak_mock.assert_called_once_with(out)

    def test_approve_and_implement_gap_missing_and_pending_refuse(self):
        from assistant.tool_registry import AVAILABLE_FUNCTIONS

        self.assertIs(AVAILABLE_FUNCTIONS["approve_and_implement_gap"], approve_and_implement_gap_tool)
        with mock.patch("assistant.self_evolution.get_capability_gap", return_value=None):
            missing = json.loads(approve_and_implement_gap_tool("gap-missing"))
        self.assertFalse(missing["ok"])
        self.assertIn("not found", missing["error"])

        pending_gap = CapabilityGap(
            id="gap-1",
            timestamp="2026-12-28T00:00:00",
            task_description="test task",
            missing_capability="sample_cap",
            reason="missing",
            proposed_solution="none",
            status="pending",
        )
        with mock.patch("assistant.self_evolution.get_capability_gap", return_value=pending_gap), \
             mock.patch("assistant.self_evolution.implement_capability") as impl_mock:
            refused = json.loads(approve_and_implement_gap_tool("gap-1"))
        self.assertFalse(refused["ok"])
        self.assertIn("explicit approval", refused["error"])
        impl_mock.assert_not_called()

    def test_approve_and_implement_gap_delegates_when_approved(self):
        approved_gap = CapabilityGap(
            id="gap-2",
            timestamp="2026-12-28T00:00:00",
            task_description="test task",
            missing_capability="sample_cap",
            reason="missing",
            proposed_solution="none",
            status="approved",
        )
        with mock.patch("assistant.self_evolution.get_capability_gap", return_value=approved_gap), \
             mock.patch("assistant.self_evolution.implement_capability", return_value={"ok": True, "gap_id": "gap-2"}) as impl_mock:
            result = json.loads(approve_and_implement_gap_tool("gap-2"))
        self.assertTrue(result["ok"])
        impl_mock.assert_called_once_with("gap-2")


class Phase3AuditAndJsonReportTests(unittest.TestCase):
    """WP-3H.1-03 & DEF-15: audit check and machine-readable gate JSON report."""

    def test_phase3_audit_check_passes(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "phase3_audit.py"), "--check"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(0, proc.returncode, msg=proc.stdout + "\n" + proc.stderr)

    def test_run_tests_json_report_records_skip_reasons(self):
        with tempfile.TemporaryDirectory(prefix="vave-json-report-") as td:
            report_file = Path(td) / "gate.json"
            fake_mod = Path(td) / "test_sample_skip.py"
            fake_mod.write_text(
                "import unittest\n"
                "class S(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertTrue(True)\n"
                "    @unittest.skip('synthetic reason')\n"
                "    def test_skip(self):\n"
                "        pass\n",
                encoding="utf-8",
            )
            env = dict(os.environ)
            env["PYTHONPATH"] = td + os.pathsep + env.get("PYTHONPATH", "")
            env["VAVE_DATA_DIR"] = str(Path(td) / "data")
            # Capture the synthetic run_tests output so it never pollutes the
            # parent runner's stdout summary parser, and isolate the run lock
            # so calling main() under run_tests.py can never self-deadlock.
            import contextlib
            import scripts.run_tests as rt

            env["VAVE_TEST_RUN_LOCK"] = str(Path(td) / "nested-run.lock")
            with mock.patch.object(rt, "modules", return_value=["test_sample_skip"]), \
                 mock.patch.object(rt, "record_run", return_value=[]), \
                 mock.patch.object(rt, "test_run_lock", return_value=contextlib.nullcontext()), \
                 mock.patch.object(rt, "run_suite", side_effect=lambda cmd, env=None: (
                     0,
                     [
                         "test_ok (test_sample_skip.S.test_ok) ... ok",
                         "test_skip (test_sample_skip.S.test_skip) ... skipped 'synthetic reason'",
                         "Ran 2 tests in 0.001s",
                         "OK (skipped=1)",
                     ],
                 )), \
                 mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch("sys.stdout"):
                code = rt.main(["--json-report", str(report_file)])
            self.assertEqual(0, code)
            data = json.loads(report_file.read_text(encoding="utf-8"))
            self.assertEqual(2, data["ran"])
            self.assertEqual(0, data["status"])
            self.assertEqual([], data["failed"])
            self.assertEqual(1, len(data["skipped"]))
            self.assertIn("synthetic reason", data["skipped"][0]["reason"])
            self.assertIn("isolation", data)
            self.assertTrue(data["config_unchanged"])


if __name__ == "__main__":
    unittest.main()
